import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { lineKey } from './state.js'
import { OrderAccess } from './OrderAccess.jsx'
import { accessCopy } from './accessCopy.js'
import { orderCopy } from './orderCopy.js'
import { checkoutCopy } from './checkoutTranslations.js'
import { checkoutPayload, quotePricesMatch } from './checkoutPayload.js'

export function Checkout({ cart, products, lang, cartCopy, formatPrice, onBack }) {
  const t = checkoutCopy[lang]
  const [name, setName] = useState('')
  const [comment, setComment] = useState('')
  const [quote, setQuote] = useState(null)
  const [changed, setChanged] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(null)
  useEffect(() => () => pending.current?.abort(), [])
  const lines = quote?.items ?? cart.lines.map((line) => ({
    ...line, product_id: line.productId, variant_key: line.variantKey,
    name: products.get(line.productId)?.name,
    unit_price: cart.offers.get(lineKey(line.productId, line.variantKey))?.unit_price,
    variant_label: cart.offers.get(lineKey(line.productId, line.variantKey))?.variant_label,
  }))

  async function prepareQuote(signal) {
    setError('')
    setChanged(false)
    try {
      const response = await fetch('/api/checkout/validate/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(checkoutPayload(cart.lines, name, comment, quote?.quote_token)),
        signal: AbortSignal.any([signal, AbortSignal.timeout(12000)]),
      })
      const data = response.status === 429 ? { status: 'rate_limited' } : await response.json()
      if (signal.aborted) return
      if (!response.ok || typeof data.quote_token !== 'string') {
        setQuote(null)
        setError(data.status === 'rate_limited' || Object.hasOwn(t, data.status) ? data.status : 'failed')
        return
      }
      const needsReview = data.status === 'review_again' || !quotePricesMatch(lines, data.items)
      setQuote(data)
      setChanged(needsReview)
      if (!needsReview) return data.quote_token
    } catch {
      if (!signal.aborted) setError('failed')
    }
  }

  async function validate(event) {
    event.preventDefault()
    if (pending.current || cart.orderEnabled) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    try {
      await prepareQuote(controller.signal)
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return (
    <div className="menu-checkout">
      <form onSubmit={validate} autoComplete="off" className="menu-checkout">
        <p>{t.pay}</p>
        <ul className="menu-cart-lines">
          {lines.map((line) => (
            <li key={lineKey(line.product_id, line.variant_key)} className="menu-cart-line">
              <span>{line.name?.[lang] ?? '#' + line.product_id}
                {line.variant_key !== 'default' && (' · ' + (line.variant_label ?? cartCopy[line.variant_key] ?? line.variant_key))}
              </span>
              <strong>{line.quantity} × {line.unit_price == null ? '—' : formatPrice(line.unit_price)}</strong>
            </li>
          ))}
        </ul>
        <p>{cartCopy.total} <strong>{formatPrice(quote?.total ?? cart.amount)}</strong></p>
        <label>{t.name}<input value={name} onChange={(event) => setName(event.target.value)} maxLength={80} disabled={busy} /></label>
        <label>{t.comment}<textarea value={comment} onChange={(event) => setComment(event.target.value)} maxLength={400} disabled={busy} /></label>
        {error && <p role="alert">{error === 'rate_limited' ? accessCopy[lang].rate_limited : t[error]}</p>}
        {changed && <p role="alert">{t.changed}</p>}
        {quote?.status === 'validated' && !cart.orderEnabled && <p role="status">{t.done}</p>}
        {cart.order.notice && <p role="alert">{orderCopy[lang][cart.order.notice] ?? accessCopy[lang][cart.order.notice]}</p>}
        <div className="menu-cart-heading">
          <Button variant="secondary" onClick={onBack}>{t.back}</Button>
          {!cart.orderEnabled && quote?.status !== 'validated' && <Button type="submit" disabled={busy}>
            {busy ? t.loading : quote ? t.confirm : t.validate}
          </Button>}
        </div>
      </form>
      {cart.orderEnabled &&
        <OrderAccess cart={cart} name={name} comment={comment} prepareQuote={prepareQuote} lang={lang} onBusy={setBusy}
          onReviewAgain={() => { setQuote(null); setChanged(true) }} />}
    </div>
  )
}
