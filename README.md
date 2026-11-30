# MachineWhisperer

**Edge AI predictive maintenance for the machines small factories already own.**

![MachineWhisperer in action](docs/demo.gif)

*A 10 second look at MachineWhisperer working: the live digital twin, detection and the maintenance agents.
[Watch the video in full quality](docs/demo.mp4).*

MachineWhisperer turns an existing industrial air compressor into a smart machine. A clip-on sensor kit and a
Raspberry Pi read the machine every second. A trained LSTM model and ISO engineering limits run on the Pi itself,
so detection keeps working without internet. When a reading drifts, a team of LangGraph agents opens a maintenance
case: they diagnose the fault, try a safe fix and check that it worked, plan the repair, look up the spare part,
message the owner and the technician, and wait for the owner's approval before anything that stops production or
costs money.

Built for **BUILD 2036**, the hackathon of the 11th TiE Global Summit, Track 4: Manufacturing Renaissance
(predictive maintenance).

| | |
|---|---|
| **Live web app** | https://frontend-murex-eight-93.vercel.app |
| **Backend API** | https://machinewhisperer-w74b.onrender.com ([API docs](https://machinewhisperer-w74b.onrender.com/docs)) |

The backend runs on Render's free plan and sleeps when idle. The first visit can take up to a minute while it wakes
up; the web app shows a notice while it connects.

---

## Contents

- [The problem](#the-problem)
- [What the prototype does](#what-the-prototype-does)
- [Architecture](#architecture)
- [How it works](#how-it-works)
- [Repository layout](#repository-layout)
- [Tech stack](#tech-stack)
- [Deployment: Neon, Render and Vercel](#deployment-neon-render-and-vercel)
- [Configuration](#configuration)
- [Development](#development)
- [Raspberry Pi edge node](#raspberry-pi-edge-node)
- [API](#api)
- [Benchmarks](#benchmarks)
- [Safety rules](#safety-rules)
- [Limitations](#limitations)

---

## The problem

India has about 1.97 crore registered manufacturing MSMEs ([MSME Dashboard](https://dashboard.msme.gov.in/)).
Most of them run ageing machines with no condition monitoring and no maintenance team. Machines run until they
fail. The owner then looks for a free mechanic and a spare part at an emergency price while production stops,
orders are late and workers stand idle.

Plants that rely most on run-to-failure maintenance see 3.3 times more downtime than plants using predictive
maintenance ([NIST](https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=931612)). Industrial condition
monitoring exists, but it is sold to large plants, needs new controllers and sends all data to the cloud.

## What the prototype does

| Page | What it shows |
|---|---|
| **Simulation** | Animated digital twin of a 37 kW oil-injected screw compressor. Every reading comes from its physics model. Owner controls (start, stop, reset trip) and machine inputs (speed, pressure setpoint, supply voltage, vibration, fans, oil pump). |
| **Dashboard** | Alert level, machine health from the LSTM, remaining useful life as a calendar date, live trends and open cases. |
| **Maintenance cases** | Each alert becomes a case with the agents' timeline, the repair plan, the spare part and the owner's approval card. |
| **Assistant** | Voice and text assistant in English, Hindi and Kannada for the owner and the technician. Answers come from live data and the case history. |
| **Messages** | Every email and SMS the agents sent. |
| **Settings** | Technicians the agents may call, and a read-only view of how the system is configured. |

The digital twin stands in for a real compressor during the demo. The backend reads it through the same sensor
boundary a real sensor kit uses, so the AI never sees the twin's hidden fault state.

## Architecture

```mermaid
flowchart LR
  subgraph Floor["Shop floor"]
    M[Air compressor] --- S[Sensor kit<br/>vibration, PT100, pressure,<br/>energy meter, speed]
  end
  subgraph Edge["Raspberry Pi edge node"]
    A[Acquisition + vibration features] --> Q[Sensor self-check]
    Q --> D[14 ISO rules + LSTM health]
    D --> R[RUL: LSTM + ISO 281]
    D --> L[Local LED and buzzer]
    R --> B[(Offline buffer)]
  end
  subgraph Cloud["Cloud backend (FastAPI on Render)"]
    I[Edge ingest API] --> G[LangGraph agents]
    G --> N[Email / SMS outbox]
    C[Chat agent]
    T[Digital twin for the demo]
  end
  subgraph Web["Web app (React on Vercel)"]
    U[Six pages, live over WebSocket]
  end
  S --> A
  B -->|HTTPS JSON| I
  I -->|queued fan / pump commands| B
  Cloud <--> U
  Cloud --- P[(Neon PostgreSQL)]
  G --- Y[Groq LLM]
  G --- V[Tavily part search]
```

The detection and RUL code lives once, in `backend/app/edge/`. The cloud backend runs it on the digital twin
(`SENSOR_SOURCE=simulator`). The Raspberry Pi runs the same modules on real sensors and posts its results to the
cloud (`SENSOR_SOURCE=edge`).

## How it works

**1. Sensor boundary.** `app/edge/sanitize.py` passes on only fields a real sensor kit and compressor controller can
measure. Missing sensors stay `None` and are never replaced by invented values.

**2. Detection** (`app/edge/detection.py`), from the first reading, with no learning phase:
- data quality: missing, out-of-range or stuck sensors are reported as sensor problems, not machine faults
- 14 engineering rules: ISO 20816 vibration zones, kurtosis and envelope for bearings, oil, discharge and winding
  temperature, pressure, supply voltage and imbalance, motor current, overload relay heating, speed, filter
  pressure drop and loaded duty cycle
- the trained LSTM health score: warning below 60 %, action below 35 %
- fusion: a limit has to hold for a few readings to count, and the level only drops after 15 calm readings

**3. Remaining useful life** (`app/edge/lstm_rul.py`). A stacked LSTM (12 inputs, 100 and 50 hidden units) trained
on a fleet predictive-maintenance dataset gives the machine health. It is written in pure NumPy, so it runs on a
Raspberry Pi without PyTorch or TensorFlow. The physical life comes from the ISO 281 rating life of the airend's
drive-end bearing at the measured speed, load and oil temperature. RUL = remaining bearing life × health², shown in
running hours and as a calendar date from the factory's working hours.

**4. Agents** (`app/agents/`). A LangGraph state machine handles each case:

```
supervisor -> diagnosis -> safe fix allowed?
  yes -> self_fix -> verify (90 s) -> recovered: report and close
                                   -> no effect: roll back, try the next fix or plan the repair
  no  -> planner -> parts_search -> notifier -> owner_approval -> execute_decisions
      -> dispatch_technician -> await_technician -> await_repair -> close
```

Every wait (checking a fix, the owner's answer, the technician's reply, the repair) is a LangGraph interrupt, so a
case pauses and resumes exactly where it stopped. The LLM (Groq, GPT-OSS 120B) only writes explanations, repair
steps and replies. When it is not configured, every agent falls back to the built-in knowledge base.

## Repository layout

```
backend/
  app/
    main.py            FastAPI app, live loop, WebSocket, REST API
    config.py          settings from environment variables
    db.py              SQLAlchemy models in Neon PostgreSQL
    sensors.py         sensor source: simulator or Raspberry Pi edge node
    edge/              detection, LSTM RUL, sensor boundary (shared with the Pi)
    twin/              compressor physics engine and its API
    agents/            LangGraph graph, nodes and state
    cases.py           opens, pauses and resumes cases
    chat.py, llm.py    chat agent and Groq client
    knowledge.py       fault knowledge base and diagnosis rules
    notify.py, parts.py, technicians.py
  model/               trained LSTM and scaler
  benchmarks/          scripted detection benchmarks and results
frontend/
  api/send-email.js    Vercel function that sends email alerts through Gmail
  src/pages/           Simulation, Dashboard, Cases, Assistant, Messages, Settings
  src/components/      sidebar, charts, case card, chat panel
  src/live.tsx         one WebSocket shared by every page
hardware/
  edge_agent.py        Raspberry Pi agent: sense, detect, buffer, sync
  sensors/             drivers and vibration feature extraction
  outputs.py           relays and local alarm
  buffer.py            offline store-and-forward queue
render.yaml            Render blueprint for the backend
```

## Tech stack

| Layer | Technologies |
|---|---|
| Edge hardware | Raspberry Pi 5, ADXL345 accelerometer, PT100 probes with MAX31865, 4–20 mA pressure transmitter with ADS1115, 3-phase Modbus RTU energy meter, Hall or optical speed sensor, relay board |
| Edge software | Python 3.12, NumPy, scikit-learn, smbus2, spidev, pymodbus, gpiozero, SQLite offline buffer on the Pi, systemd |
| AI and ML | Stacked LSTM in pure NumPy, MinMax scaler, ISO 20816 and ISO 281 physics, rule fusion |
| Agents and LLM | LangGraph with human-in-the-loop interrupts, Groq API (`openai/gpt-oss-120b`), Web Speech API |
| Backend | FastAPI, Uvicorn, WebSocket, Pydantic, SQLAlchemy, httpx |
| Database | Neon serverless PostgreSQL |
| Frontend | React 18, TypeScript, Vite, React Router, Recharts, lucide-react |
| Deployment | Render (API), Vercel (web app), Neon (database) |
| Integrations | Tavily search for spare parts, Gmail through a Vercel function (Nodemailer), Twilio or Fast2SMS |

## Deployment: Neon, Render and Vercel

| Part | Service | Settings |
|---|---|---|
| Database | Neon PostgreSQL | Copy the connection string (`postgresql://...?sslmode=require`). Tables are created on the backend's first start, or with `python create_tables.py`. |
| Backend | Render Web Service | Root directory `backend`, build `pip install -r requirements.txt`, start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check `/health`, `PYTHON_VERSION=3.12.10`. `render.yaml` describes the same service as a Blueprint. |
| Web app | Vercel | Root directory `frontend` (Vite is detected), environment variable `VITE_API_URL` = the Render URL. `frontend/vercel.json` sends every route except `/api` to the single-page app. |
| Email | Vercel function | Render's free plan blocks outgoing SMTP, so `frontend/api/send-email.js` sends each alert through Gmail. Set `SMTP_USER`, `SMTP_PASSWORD` (a Gmail app password) and `EMAIL_RELAY_SECRET` on Vercel. |

`VITE_API_URL` is read when Vercel builds the app, so redeploy the frontend after changing it. `CORS_ORIGINS` on
Render must be the exact Vercel address, without a path or a trailing slash.

## Configuration

The backend reads its settings from environment variables in the Render dashboard. `DATABASE_URL` and
`CORS_ORIGINS` are required; everything else is optional. Without `GROQ_API_KEY` the agents and the assistant use
their built-in knowledge base.

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | required | Neon connection string. |
| `CORS_ORIGINS` | required | Comma-separated web app addresses, for example the Vercel URL. |
| `DASHBOARD_URL` | empty | Web app address put into emails and SMS. |
| `GROQ_API_KEY` | empty | Groq key for explanations, plans and chat. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Any Groq chat model, for example `openai/gpt-oss-20b`. |
| `SENSOR_SOURCE` | `simulator` | `simulator` runs the digital twin in the backend. `edge` accepts data from a Raspberry Pi. |
| `EDGE_DEVICE_TOKEN` | empty | Shared secret the Pi sends as `Authorization: Bearer <token>`. |
| `CORS_ORIGIN_REGEX` | empty | Optional pattern for extra origins, for example `https://.*\.vercel\.app` for preview builds. |
| `TIMEZONE` | `Asia/Kolkata` | Factory time zone for working hours and RUL dates. |
| `MACHINE_ID`, `MACHINE_NAME`, `MACHINE_LOCATION` | `AC-01`, `Industrial Air Compressor` | Machine identity. |
| `OWNER_NAME`, `OWNER_EMAIL`, `OWNER_PHONE`, `OWNER_LANGUAGE` | `Owner`, `en` | Who receives alerts and in which language (`en`, `hi`, `kn`). |
| `SELF_FIX_ALLOWED` | `booster_fan,aux_oil_pump,main_fan,lower_pressure,reduce_speed` | Actions the agent may take without asking. |
| `WORK_HOURS` | `09-19` | Factory working hours, used for repair windows and RUL dates. |
| `BEARING_HOURS_SINCE_REPLACEMENT` | `6000` | Hours on the drive-end bearing, for ISO 281 life. |
| `VERIFY_SECONDS` | `90` | How long a self-fix is watched before it is judged. |
| `TECHNICIAN_REPLY_TIMEOUT_MINUTES` | `30` | Wait before the next technician is asked. |
| `TAVILY_API_KEY` | empty | Spare part search on Indian seller sites. |
| `EMAIL_RELAY_URL` | empty | Address of the Vercel email function, for example `https://<your-app>.vercel.app/api/send-email`. |
| `EMAIL_RELAY_SECRET` | empty | Shared secret, the same value as `EMAIL_RELAY_SECRET` on Vercel. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | Gmail SMTP | Direct SMTP, used only where outgoing SMTP is allowed and no relay is set. |
| `SMS_PROVIDER` | `none` | `twilio` or `fast2sms`, with `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` or `FAST2SMS_API_KEY`. |

The web app needs one variable, `VITE_API_URL`, the address of the backend.

## Development

The same variables work in a `.env` file next to the code (`backend/.env`, `frontend/.env`), which is never
committed.

```bash
# backend (Python 3.12)
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Windows: .venv\Scripts\pip
.venv/bin/uvicorn app.main:app --reload

# web app (Node.js 20+)
cd frontend
npm install
npm run dev
```

On the Simulation page, change a machine input, for example raise the vibration or switch the main cooling fan off.
Within seconds the alert level changes, a case opens and the agents start working on it.

## Raspberry Pi edge node

The Pi runs `hardware/edge_agent.py`. Every second it reads the sensor kit, computes vibration features, runs the
same detection and LSTM code as the backend, drives the local alarm and writes the result to an offline buffer. A
second thread sends the buffer to `POST /api/edge/ingest` and applies the fan and oil pump commands the agents
queued. Readings taken while the internet is down are sent when it returns.

**Wiring (Raspberry Pi 5)**

| Sensor | Connection | Measures |
|---|---|---|
| ADXL345 accelerometer, magnetic mount on the airend drive-end bearing | I2C bus 1, address 0x53 | velocity RMS (ISO 20816), 1×, 2×, bearing and electrical bands, kurtosis, crest factor, envelope |
| 3 × PT100 probes on MAX31865 boards | SPI 0.0, 0.1, 1.0 | oil, discharge and motor winding temperature |
| DS18B20 | 1-Wire, GPIO 4 | ambient temperature |
| 4–20 mA pressure transmitter (0–16 bar) through a 165 Ω shunt | ADS1115 on I2C, address 0x48, channel 0 | discharge pressure |
| 3-phase energy meter (Eastron SDM630 register map) | Modbus RTU over a USB-RS485 adapter | phase voltages, currents, power |
| Hall or optical speed sensor on the coupling | GPIO 17 | speed |
| Relay board | GPIO 23 booster fan, GPIO 24 auxiliary oil pump | agent self-fix actions |
| LED and buzzer | GPIO 27, GPIO 22 | local alarm |

Connections to mains voltage and current must be made by a qualified electrician.

**Install**

```bash
sudo raspi-config               # enable I2C, SPI and 1-Wire
git clone https://github.com/23110572-hash/MachineWhisperer.git ~/MachineWhisperer
cd ~/MachineWhisperer/hardware
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
nano .env                       # CLOUD_URL, EDGE_DEVICE_TOKEN and pin numbers
.venv/bin/python edge_agent.py  # check the log, then install the service:
sudo cp machinewhisperer-edge.service /etc/systemd/system/
sudo systemctl enable --now machinewhisperer-edge
```

On the backend set `SENSOR_SOURCE=edge` and the same `EDGE_DEVICE_TOKEN`. The Simulation page then mirrors the real
compressor from the Pi's readings and its controls are switched off.

Main `hardware/.env` settings: `CLOUD_URL`, `EDGE_DEVICE_TOKEN`, `DEVICE_ID`, `I2C_BUS`, `ADXL345_ADDRESS`,
`VIB_AXIS`, `VIB_SAMPLE_HZ`, `RTD_OIL`, `RTD_DISCHARGE`, `RTD_WINDING`, `ADS1115_ADDRESS`, `SHUNT_OHM`,
`PRESSURE_CHANNEL`, `PRESSURE_RANGE_BAR`, `INLET_DP_CHANNEL`, `MODBUS_PORT`, `MODBUS_UNIT`, `REG_VOLTAGE_LL`,
`REG_CURRENT`, `REG_POWER_W`, `TACH_GPIO`, `PULSES_PER_REV`, `BOOSTER_FAN_GPIO`, `AUX_OIL_PUMP_GPIO`,
`MAIN_FAN_GPIO`, `ALARM_LED_GPIO`, `ALARM_BUZZER_GPIO`, `RUN_HOURS_AT_INSTALL`, `BEARING_HOURS_SINCE_REPLACEMENT`.
All defaults are in `hardware/config.py`.

To test the edge agent on any computer without sensors, let the digital twin play the machine:

```bash
python edge_agent.py --source twin
```

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| WS | `/ws` | One live packet per second: reading, detection, RUL, open cases, LLM status |
| GET | `/api/status` | Public configuration and link status |
| GET | `/api/trend` | Stored trend points |
| GET | `/api/cases`, `/api/cases/{id}` | Maintenance cases |
| POST | `/api/cases/{id}/approve` | Owner decisions |
| POST | `/api/cases/{id}/technician-reply` | Technician accepts or declines |
| POST | `/api/cases/{id}/repair-done` | Technician confirms the repair |
| POST | `/api/machine/{start,stop,reset}` | Owner controls (digital twin only) |
| POST | `/api/chat` | Assistant |
| GET, POST | `/api/notes` | Worker notes |
| GET | `/api/outbox` | Email and SMS log |
| GET, POST, PUT, DELETE | `/api/settings/technicians` | Technicians |
| POST | `/api/twin/actuators`, `/api/twin/environment` | Simulation page inputs |
| POST | `/api/edge/ingest` | Raspberry Pi readings (device token required) |

Interactive documentation is served at `/docs`.

## Benchmarks

`backend/benchmarks/run_benchmarks.py` runs scripted scenarios on the digital twin and records when MachineWhisperer
first warned compared with the compressor's own safety trip or the failure point. Results from
`benchmarks/results.json`:

| Scenario | First warning | Trip or failure | Warned earlier by | First rule |
|---|---|---|---|---|
| Healthy running, 2 h | none | none | – | 0 false alarms |
| Main cooling fan switched off | 3.9 min | 7.5 min (high discharge temperature trip) | 3.6 min | oil temperature |
| Drive speed set to 2600 rpm | 2 s | 3.7 min (motor overload trip) | 3.7 min | motor current |
| Bearing wear growing 0.1 per hour | 4.1 h | 10.0 h (bearing failed) | 5.9 h | kurtosis |
| Oil cooler fouled 80 % | 14.6 min | no trip | – | oil temperature |
| Inlet filter clogged 90 % | 2 s | no trip | – | filter pressure drop |
| Supply voltage drops to 340 V | 2 s | no trip | – | voltage deviation |

The edge pipeline (sensor boundary, LSTM and detection) takes about 27 ms per reading on a laptop CPU. Run it again
with `python benchmarks/run_benchmarks.py` from `backend/`.

## Safety rules

- Agents act only through the actions listed in `SELF_FIX_ALLOWED`, each with fixed limits.
- Starting, stopping and resetting the machine, buying parts and booking a technician always need the owner.
- The language model writes text only. It never chooses a machine command.
- Approvals are never taken from chat, so a misheard voice command cannot stop the machine or spend money.
- With a real compressor, start and stop stay on the machine's own control panel; the cloud can only switch the
  booster fan and the auxiliary oil pump through the Pi's relays.

## Limitations

- The LSTM was trained on a fleet dataset, not on this compressor. Its inputs are mapped onto the training scale
  from the compressor's rated values. Field data from real machines is needed to retrain and validate it.
- The benchmark lead times come from the digital twin, not from a plant.
- The LangGraph case memory is held in the backend process. A case left open by a restart is closed with a note.
- The hosted demo shares one digital twin between all visitors.

---

Team Yuktii · Krishna Agrawal
