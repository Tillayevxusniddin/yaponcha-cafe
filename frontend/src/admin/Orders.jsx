import React, { useEffect, useState } from 'react'
import { Button, Select } from '../ui/components.jsx'
import { orderCopy, orderMessage } from '../cart/orderCopy.js'
import { adminRequest } from './client'
import { useAdminCopy } from './i18n.jsx'

const statuses = ['pending', 'submitting', 'processing', 'confirmed', 'failed', 'unknown']

export default function Orders({ access, csrf }) {
  const { lang, t } = useAdminCopy()
  const copy = orderCopy[lang]
  const [rows, setRows] = useState([])
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [checking, setChecking] = useState(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => {
      setError(false)
      adminRequest('orders/?' + new URLSearchParams({ q: query, status }), { signal: controller.signal })
        .then(setRows).catch(() => { if (!controller.signal.aborted) setError(true) })
    }, 150)
    return () => { clearTimeout(timer); controller.abort() }
  }, [query, status, attempt])

  async function check(id) {
    setChecking(id)
    setError(false)
    try {
      await adminRequest('orders/' + id + '/reconcile/', { method: 'POST', body: {}, csrf })
      setAttempt((count) => count + 1)
    } catch { setError(true) }
    finally { setChecking(null) }
  }

  const date = (value) => value ? new Date(value).toLocaleString(lang, { timeZone: 'Asia/Tashkent' }) : '—'
  return <div className="work-iiko">
    <div className="work-filters work-panel">
      <input type="search" aria-label={copy.number} placeholder={copy.number} value={query} onChange={(e) => setQuery(e.target.value)} />
      <Select aria-label={copy.status} value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">{copy.all}</option>
        {statuses.map((value) => <option key={value} value={value}>{copy[orderMessage(value)]} ({value})</option>)}
      </Select>
    </div>
    {error && <p role="alert">{copy.unknown}</p>}
    {!rows.length && !error && <p>{t.iikoNoResults}</p>}
    {rows.map((order) => <article className="work-panel work-iiko-product" key={order.id}>
      <div className="work-iiko-product-head">
        <h2>#{order.number}</h2><strong>{order.total} {order.currency}</strong>
      </div>
      <p>{copy.creationStatus}: {copy[orderMessage(order.status)]} ({order.status})</p>
      <p>{copy.posStatus}: {copy.pos[order.pos_status] ?? copy.pos.unverified}
        {order.pos_status_checked_at && ' · ' + date(order.pos_status_checked_at)}</p>
      <p>{date(order.created_at)}</p>
      <ul>{order.items.map((item) => <li key={item.product_id + ':' + item.variant_key}>
        {item.name[lang]} · {item.variant_key} × {item.quantity}
      </li>)}</ul>
      <p>{copy.table}: {order.table_uuid || '—'}</p>
      {order.table_uuid && <p>{copy.reservation}: {order.reservation_blocks_table ? copy.reservationHeld : copy.reservationReleased}</p>}
      <p>{copy.correlation}: {order.correlation_id || '—'}</p>
      <p>{copy.error}: {order.error_code || '—'}</p>
      <p>{copy.checked}: {date(order.last_checked_at)}</p>
      {access.reconcile && ['unknown', 'confirmed'].includes(order.status) &&
        <Button variant="secondary" disabled={checking !== null} onClick={() => check(order.id)}>{copy.check}</Button>}
    </article>)}
  </div>
}
