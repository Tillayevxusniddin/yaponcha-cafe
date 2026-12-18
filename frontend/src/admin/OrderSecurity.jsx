import React, { useEffect, useRef, useState } from 'react'
import { Button, Select } from '../ui/components.jsx'
import { adminRequest } from './client.js'
import { useAdminCopy } from './i18n.jsx'
import { orderSecurityCopy } from './orderSecurityCopy.js'

const fields = {
  latitude: { step: '0.000001', min: -90, max: 90 },
  longitude: { step: '0.000001', min: -180, max: 180 },
  radius_m: { step: 1, min: 1, max: 500, required: true },
  max_accuracy_m: { step: 1, min: 1, max: 200, required: true },
}

export default function OrderSecurity({ access, csrf }) {
  const { lang, t, errorText } = useAdminCopy()
  const copy = orderSecurityCopy[lang]
  const [config, setConfig] = useState(null)
  const [pin, setPin] = useState('')
  const [reveal, setReveal] = useState('')
  const [hours, setHours] = useState('24')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const saving = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    adminRequest('order-security/', { signal: controller.signal }).then(setConfig).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [])

  async function update(event, rotate) {
    event.preventDefault()
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setReveal('')
    setSaved(false)
    setError('')
    try {
      const body = rotate ? { hours: Number(hours), ...(pin && { pin }) } : {
        latitude: config.latitude === '' ? null : config.latitude,
        longitude: config.longitude === '' ? null : config.longitude,
        radius_m: Number(config.radius_m), max_accuracy_m: Number(config.max_accuracy_m),
        location_enabled: config.location_enabled,
      }
      const { new_pin: newPin, ...result } = await adminRequest(rotate ? 'order-security/pin/' : 'order-security/', {
        method: rotate ? 'POST' : 'PUT', body, csrf,
      })
      setConfig(result)
      setReveal(newPin || '')
      setSaved(true)
    } catch (failure) {
      setError(failure)
    } finally {
      saving.current = false
      setBusy(false)
      if (rotate) setPin('')
    }
  }

  function date(value) {
    return value ? new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Tashkent' }).format(new Date(value)) : '—'
  }

  if (!config) return <p className="work-panel" role={error ? 'alert' : 'status'}>{error ? errorText(error) : t.loading}</p>
  const labels = { latitude: copy.latitude, longitude: copy.longitude, radius_m: copy.radius, max_accuracy_m: copy.accuracy }
  return <div className="work-security">
    {error && <p className="work-error" role="alert">{error.translationKey === 'pinReused' ? copy.pinReused : errorText(error)}</p>}
    {saved && <p className="work-success" role="status">{t.saved}</p>}
    <form className="work-panel work-security-panel" onSubmit={(event) => update(event, true)}>
      <h2>{copy.pin}</h2>
      <p><strong>{copy[config.pin_status]}</strong> · {copy.created} {date(config.pin_created_at)} · {copy.expires} {date(config.pin_expires_at)}</p>
      {access.rotate && <div className="work-security-fields">
        <label>{copy.manual}<input type="password" inputMode="numeric" autoComplete="off"
          pattern="[0-9]{4}" maxLength={4} value={pin} onChange={(event) => setPin(event.target.value.replace(/[^0-9]/g, ''))} disabled={busy} /></label>
        <label>{copy.hours}<Select value={hours} onChange={(event) => setHours(event.target.value)} disabled={busy}>
          {[24, 48, 72].map((value) => <option key={value}>{value}</option>)}
        </Select></label>
        <Button type="submit" disabled={busy || (pin.length > 0 && pin.length !== 4)}>{copy.rotate}</Button>
      </div>}
      {reveal && <p role="status">{copy.reveal} <strong>{reveal}</strong> <Button variant="secondary" onClick={() => setReveal('')}>{copy.hide}</Button></p>}
    </form>
    <form className="work-panel work-security-panel" onSubmit={(event) => update(event, false)}>
      <h2>{copy.location}</h2>
      <p>{copy[config.location_configured ? 'active' : 'not_configured']}</p>
      <div className="work-security-fields">
        {Object.entries(fields).map(([field, attrs]) => <label key={field}>{labels[field]}
          <input type="number" {...attrs} value={config[field] ?? ''} disabled={busy || !access.change}
            onChange={(event) => setConfig({ ...config, [field]: event.target.value })} /></label>)}
      </div>
      <label><input type="checkbox" checked={config.location_enabled} disabled={busy || !access.change}
        onChange={(event) => setConfig({ ...config, location_enabled: event.target.checked })} /> {copy.enable}</label>
      {access.change && <Button type="submit" disabled={busy}>{t.save}</Button>}
    </form>
    <section className="work-panel work-security-panel">
      <h2>{copy.audit}</h2>
      {config.audit.length ? <ul>{config.audit.map((row, index) => <li key={row.created_at + index}>
        {date(row.created_at)} · {copy[row.event]} · {row.actor || '—'}
      </li>)}</ul> : <p>{copy.noHistory}</p>}
    </section>
  </div>
}
