import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff, Send, Volume2, VolumeX } from 'lucide-react'
import ReactMarkdown from 'react-markdown'
import { postJSON } from '../api'

const LANGS = [{ id: 'en', label: 'English', speech: 'en-IN' }, { id: 'hi', label: 'हिन्दी', speech: 'hi-IN' },
  { id: 'kn', label: 'ಕನ್ನಡ', speech: 'kn-IN' }]

const SUGGESTIONS = ['What is wrong with the machine?', 'Is it safe to run until Saturday?',
  'How much useful life is left?', 'What should the technician check first?']

type Msg = { sender: 'user' | 'agent'; text: string; source?: string }
const noEmoji = (s: string) => (s || '').replace(/[\p{Extended_Pictographic}\u{FE0F}\u{200D}]/gu, '').replace(/ {2,}/g, ' ')

export default function ChatPanel() {
  const [role, setRole] = useState<'owner' | 'technician'>('owner')
  const [lang, setLang] = useState('en')
  const [msgs, setMsgs] = useState<Msg[]>([{ sender: 'agent', text:
    'Hello! I am **MachineWhisperer**, the assistant for this compressor. I answer from the live sensor data, the trained model and the maintenance cases.\n\nAsk by voice or text. Start a message with **note:** to save something you noticed on the machine.' }])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [listening, setListening] = useState(false)
  const [speak, setSpeak] = useState(true)
  const recRef = useRef<any>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
  const speechLang = LANGS.find(l => l.id === lang)!.speech

  useEffect(() => { boxRef.current?.scrollTo({ top: boxRef.current.scrollHeight }) }, [msgs, loading])
  useEffect(() => () => { window.speechSynthesis?.cancel(); recRef.current?.stop() }, [])

  const say = (text: string) => {
    if (!speak || !('speechSynthesis' in window)) return
    const u = new SpeechSynthesisUtterance(text.replace(/[*#_`]/g, ''))
    u.lang = speechLang
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(u)
  }

  const send = async (text: string) => {
    if (!text.trim() || loading) return
    setMsgs(m => [...m, { sender: 'user', text }])
    setInput(''); setLoading(true)
    try {
      const r = await postJSON('/api/chat', { message: text.slice(0, 1000), role, lang })
      const reply = noEmoji(r.reply)
      setMsgs(m => [...m, { sender: 'agent', text: reply, source: r.source }])
      say(reply)
    } catch (e: any) {
      setMsgs(m => [...m, { sender: 'agent', text: e.message?.includes('Too many') ? e.message : 'I cannot reach the MachineWhisperer backend right now.' }])
    } finally { setLoading(false) }
  }

  const toggleMic = () => {
    if (!SR) { setMsgs(m => [...m, { sender: 'agent', text: 'Voice input needs Chrome or Edge.' }]); return }
    if (listening) { recRef.current?.stop(); return }
    const rec = new SR()
    rec.lang = speechLang
    rec.interimResults = false
    rec.onresult = (e: any) => send(e.results[0][0].transcript)
    rec.onend = () => setListening(false)
    rec.onerror = () => setListening(false)
    recRef.current = rec
    setListening(true)
    rec.start()
  }

  return (
    <div className="chat">
      <div className="chat-bar">
        {(['owner', 'technician'] as const).map(r => (
          <button key={r} onClick={() => setRole(r)} className={role === r ? 'pill pill-on' : 'pill'}>
            {r === 'owner' ? 'Owner' : 'Technician'}
          </button>
        ))}
        <select value={lang} onChange={e => setLang(e.target.value)} className="pill" style={{ marginLeft: 'auto' }}>
          {LANGS.map(l => <option key={l.id} value={l.id}>{l.label}</option>)}
        </select>
        <button onClick={() => { setSpeak(!speak); window.speechSynthesis?.cancel() }} className="pill" title="Read replies aloud">
          {speak ? <Volume2 size={14} /> : <VolumeX size={14} />}
        </button>
      </div>
      <div className="chat-messages" ref={boxRef}>
        {msgs.map((m, i) => (
          <div key={i} className={m.sender === 'user' ? 'user-bubble' : 'ai-bubble'}>
            {m.sender === 'user' ? m.text : <ReactMarkdown>{m.text}</ReactMarkdown>}
            {m.source === 'template' && <div className="bubble-note">offline answer (language model not reachable)</div>}
          </div>
        ))}
        {loading && <div className="ai-bubble thinking">Thinking…</div>}
        {msgs.length === 1 && (
          <div className="suggestions">
            {SUGGESTIONS.map(s => <button key={s} className="pill" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
      </div>
      <form onSubmit={e => { e.preventDefault(); send(input) }} className="chat-input-bar">
        <button type="button" onClick={toggleMic} className={`chat-send-btn ${listening ? 'listening' : 'mic'}`} title="Speak">
          {listening ? <MicOff size={16} /> : <Mic size={16} />}
        </button>
        <input value={input} onChange={e => setInput(e.target.value)} className="input" maxLength={1000}
          placeholder={listening ? 'Listening…' : 'Ask about the machine…'} />
        <button type="submit" disabled={loading || !input.trim()} className="chat-send-btn"><Send size={16} /></button>
      </form>
    </div>
  )
}
