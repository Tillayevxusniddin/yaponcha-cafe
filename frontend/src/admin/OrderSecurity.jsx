import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { adminRequest } from './client.js'
import { useAdminCopy } from './i18n.jsx'
import { locate } from '../location.js'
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
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [gpsMessage, setGpsMessage] = useState('')
  const [saved, setSaved] = useState(false)
  const saving = useRef(false)
  useEffect(() => {
    const controller = new AbortController()
    adminRequest('order-security/', { signal: controller.signal }).then(setConfig).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [])

  async function update(event) {
    event.preventDefault()
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setSaved(false)
    setError('')
    try {
      const body = {
        latitude: config.latitude === '' ? null : config.latitude,
        longitude: config.longitude === '' ? null : config.longitude,
        radius_m: Number(config.radius_m), max_accuracy_m: Number(config.max_accuracy_m),
        location_enabled: config.location_enabled,
      }
      setConfig(await adminRequest('order-security/', { method: 'PUT', body, csrf }))
      setSaved(true)
    } catch (failure) {
      setError(failure)
    } finally {
      saving.current = false
      setBusy(false)
    }
  }

  async function useCurrentPosition() {
    if (saving.current) return
    saving.current = true
    setBusy(true)
    setSaved(false)
    setError('')
    setGpsMessage('')
    try {
      const point = await locate()
      if (!Number.isFinite(point.accuracy) || point.accuracy <= 0 || point.accuracy > 10) {
        setGpsMessage(copy.positionInaccurate)
        return
      }
      setConfig((current) => ({
        ...current, latitude: point.latitude.toFixed(6), longitude: point.longitude.toFixed(6),
        radius_m: 20, max_accuracy_m: 10,
      }))
      setGpsMessage(copy.positionReady)
    } catch {
      setGpsMessage(copy.positionUnavailable)
    } finally {
      saving.current = false
      setBusy(false)
    }
  }

  function date(value) {
    return value ? new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Tashkent' }).format(new Date(value)) : '—'
  }

  if (!config) return <p className="work-panel" role={error ? 'alert' : 'status'}>{error ? errorText(error) : t.loading}</p>
  const labels = { latitude: copy.latitude, longitude: copy.longitude, radius_m: copy.radius, max_accuracy_m: copy.accuracy }
  return <div className="work-security">
    {error && <p className="work-error" role="alert">{errorText(error)}</p>}
    {saved && <p className="work-success" role="status">{t.saved}</p>}
    <form className="work-panel work-security-panel" onSubmit={update}>
      <h2>{copy.location}</h2>
      <p>{copy[config.location_configured ? 'active' : 'not_configured']}</p>
      <div className="work-security-fields">
        {Object.entries(fields).map(([field, attrs]) => <label key={field}>{labels[field]}
          <input type="number" {...attrs} value={config[field] ?? ''} disabled={busy || !access.change}
            onChange={(event) => setConfig({ ...config, [field]: event.target.value })} /></label>)}
      </div>
      {access.change && <Button type="button" variant="secondary" disabled={busy}
        onClick={() => setConfig({ ...config, latitude: '41.314524', longitude: '69.244603' })}>
        {copy.useMapPoint}
      </Button>}
      {access.change && <Button type="button" variant="secondary" disabled={busy} onClick={useCurrentPosition}>
        {copy.useCurrentPosition}
      </Button>}
      {gpsMessage && <p role="status">{gpsMessage}</p>}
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
