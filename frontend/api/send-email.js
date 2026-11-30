// Vercel function that sends one email for the MachineWhisperer backend through Gmail.
// Render's free plan blocks outgoing SMTP, so the backend posts each email here over HTTPS.
//
// Vercel environment variables (server only, never prefixed with VITE_):
//   SMTP_USER            Gmail address that sends the alerts
//   SMTP_PASSWORD        Gmail app password
//   EMAIL_RELAY_SECRET   shared secret, the same value as on the backend
import { timingSafeEqual } from 'node:crypto'
import nodemailer from 'nodemailer'

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/
let transport

function authorized(header) {
  const secret = process.env.EMAIL_RELAY_SECRET || ''
  const token = String(header || '').replace(/^Bearer\s+/i, '')
  const a = Buffer.from(token)
  const b = Buffer.from(secret)
  return secret.length >= 16 && a.length === b.length && timingSafeEqual(a, b)
}

function mailer() {
  transport ??= nodemailer.createTransport({
    host: 'smtp.gmail.com',
    port: 465,
    secure: true,
    auth: { user: process.env.SMTP_USER, pass: (process.env.SMTP_PASSWORD || '').replace(/\s+/g, '') },
  })
  return transport
}

export default async function handler(req, res) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'POST only' })
  if (!authorized(req.headers?.authorization)) return res.status(401).json({ error: 'unauthorized' })
  if (!process.env.SMTP_USER || !process.env.SMTP_PASSWORD) {
    return res.status(503).json({ error: 'SMTP_USER and SMTP_PASSWORD are not set on Vercel' })
  }

  const { to, subject, text } = req.body || {}
  if (typeof to !== 'string' || to.length > 200 || !EMAIL_RE.test(to)) {
    return res.status(422).json({ error: 'invalid recipient' })
  }
  if (typeof subject !== 'string' || !subject.trim() || subject.length > 300) {
    return res.status(422).json({ error: 'invalid subject' })
  }
  if (typeof text !== 'string' || !text.trim() || text.length > 20000) {
    return res.status(422).json({ error: 'invalid text' })
  }

  try {
    const info = await mailer().sendMail({
      from: `MachineWhisperer <${process.env.SMTP_USER}>`,
      to,
      subject: subject.replace(/[\r\n]+/g, ' '),
      text,
    })
    return res.status(200).json({ ok: true, id: info.messageId })
  } catch (e) {
    return res.status(502).json({ error: String(e?.message || e).slice(0, 200) })
  }
}
