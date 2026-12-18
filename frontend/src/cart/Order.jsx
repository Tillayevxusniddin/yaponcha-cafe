import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { checkoutPayload } from './checkoutPayload.js'
import { orderCopy, orderMessage } from './orderCopy.js'

const accessErrors = ['authorization_required', 'pin_expired', 'order_security_unavailable']
const storageKey = 'yaponcha.order-attempt.v1'
const previousOrderKey = 'yaponcha.confirmed-order.v1'
const completed = (status) => status === 'failed' || status === 'confirmed'

function readAttempt() {
  try {
    const value = JSON.parse(sessionStorage.getItem(storageKey))
    return value && typeof value.key === 'string' && Array.isArray(value.lines) ? value : null
  } catch {
    return null
  }
}

function saveAttempt(value) {
  try {
    if (value) sessionStorage.setItem(storageKey, JSON.stringify(value))
    else sessionStorage.removeItem(storageKey)
  } catch { /* The current page keeps an in-memory copy. */ }
}

export function useOrder(removePurchased) {
  const [attempt, setAttempt] = useState(readAttempt)
  const [afterOrderKey, setAfterOrderKey] = useState(() => {
    try { return sessionStorage.getItem(previousOrderKey) } catch { return null }
  })
  const [result, setResult] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [notice, setNotice] = useState('')
  const busy = useRef(false)
  const settled = useRef(null)

  const finished = completed(result?.status)
  useEffect(() => {
    if (!attempt || submitting || finished) return
    let timer
    let active = true
    let controller
    let attempts = 0
    async function status() {
      attempts += 1
      controller = new AbortController()
      try {
        const response = await fetch('/api/orders/status/', {
          headers: { 'X-Order-Token': attempt.key },
          cache: 'no-store',
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
        })
        if (response.status === 404 && active) setResult((current) => current ?? { status: 'unknown' })
        if (response.ok && active) {
          const next = await response.json()
          if (!active) return
          setResult(next)
          if (completed(next.status)) return
        }
      } catch { /* An interrupted read must never send another order. */ }
      if (active && attempts < 24) timer = setTimeout(status, 5000)
      else if (active) setResult((current) => ({ ...current, status: 'unknown' }))
    }
    status()
    return () => { active = false; clearTimeout(timer); controller?.abort() }
  }, [attempt, submitting, finished])

  useEffect(() => {
    if (!attempt || attempt.settled || result?.status !== 'confirmed' || settled.current === attempt.key) return
    settled.current = attempt.key
    const next = { ...attempt, settled: true }
    saveAttempt(next)
    setAttempt(next)
    removePurchased(attempt.lines)
  }, [attempt, result, removePurchased])

  async function send(lines, name, comment, quoteToken, authorizationGrant) {
    if (busy.current || attempt) return
    if (!globalThis.crypto?.randomUUID) { setNotice('review'); return }
    busy.current = true
    setNotice('')
    setSubmitting(true)
    const next = { key: crypto.randomUUID(), lines }
    saveAttempt(next)
    setAttempt(next)
    try {
      const response = await fetch('/api/orders/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...checkoutPayload(lines, name, comment, quoteToken), idempotency_key: next.key, authorization_grant: authorizationGrant,
          ...(afterOrderKey && { after_order_key: afterOrderKey }) }),
        signal: AbortSignal.timeout(30000),
      })
      const data = response.status === 429 ? { status: 'rate_limited' } : await response.json()
      if (response.ok) {
        setResult(data)
      } else if ([400, 404, 413, 429].includes(response.status)
        || accessErrors.includes(data.status)
        || ['duplicate_cart', 'review_again', 'item_unavailable', 'catalog_unavailable', 'terminal_unavailable'].includes(data.status)) {
        saveAttempt(null)
        setAttempt(null)
        setNotice(accessErrors.includes(data.status) ? data.status : data.status === 'duplicate_cart' ? 'duplicate' : response.status === 429 ? 'rate' : 'review')
      } else {
        setResult({ status: 'unknown' })
        if (data.status === 'idempotency_conflict') setNotice('conflict')
      }
    } catch {
      setResult({ status: 'unknown' })
    } finally {
      busy.current = false
      setSubmitting(false)
    }
  }

  function dismiss() {
    if (!completed(result?.status)) return
    if (result.status === 'confirmed') {
      setAfterOrderKey(attempt.key)
      try { sessionStorage.setItem(previousOrderKey, attempt.key) } catch { /* Keep the in-memory key. */ }
    }
    saveAttempt(null)
    setAttempt(null)
    setResult(null)
    setNotice('')
  }

  return { attempt, result, submitting, notice, afterOrderKey, send, dismiss, clearNotice: () => setNotice('') }
}

export function OrderStatus({ order, lang, formatPrice, cartCopy }) {
  const t = orderCopy[lang]
  const { result } = order
  const status = result?.status ?? 'processing'
  const message = status === 'failed' && result?.reason === 'no_available_tables' ? 'tables'
    : status === 'failed' && result?.reason === 'review_again' ? 'review' : orderMessage(status)
  return <div className="menu-checkout">
    <p role="status">{t[message]}</p>
    {order.notice && <p role="alert">{t[order.notice]}</p>}
    {result?.number && <>
      <p>{t.number} <strong>{result.number}</strong></p>
      <ul className="menu-cart-lines">
        {result.items.map((line) => (
          <li className="menu-cart-line" key={line.product_id + ':' + line.variant_key}>
            <span>{line.name[lang]}{line.variant_key !== 'default' && (' · ' + (cartCopy[line.variant_key] ?? line.variant_key))}</span>
            <strong>{line.quantity} × {formatPrice(line.unit_price)}</strong>
          </li>
        ))}
      </ul>
      <p>{cartCopy.total} <strong>{formatPrice(result.total)}</strong></p>
      <p>{t.pay}</p>
    </>}
    {completed(status) && <Button variant="secondary" onClick={order.dismiss}>{status === 'confirmed' ? t.newOrder : t.retryCheckout}</Button>}
  </div>
}
