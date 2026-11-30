import { useEffect, useState } from 'react'
import { API_BASE } from '../api'
import { useLive } from '../live'

// The hosted backend can sleep when nobody uses it. Tell the visitor what is happening.
export default function ConnectionBanner() {
  const { connected, everConnected } = useLive()
  const [waited, setWaited] = useState(0)

  useEffect(() => {
    if (connected) { setWaited(0); return }
    const id = window.setInterval(() => setWaited(w => w + 1), 1000)
    return () => window.clearInterval(id)
  }, [connected])

  if (connected) return null
  if (!API_BASE) {
    return <div className="conn-banner">VITE_API_URL is not set. Add the backend address in Vercel and redeploy.</div>
  }
  return (
    <div className="conn-banner">
      {everConnected
        ? 'Connection to the MachineWhisperer backend was lost. Reconnecting…'
        : `Connecting to the MachineWhisperer backend${waited > 4 ? ` (${waited} s). A sleeping server can take up to a minute to wake up.` : '…'}`}
      <span className="conn-url">{API_BASE}</span>
    </div>
  )
}
