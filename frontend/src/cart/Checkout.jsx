import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { lineKey } from './state.js'
import { OrderAccess } from './OrderAccess.jsx'
import { accessCopy } from './accessCopy.js'
import { orderCopy } from './orderCopy.js'
import { checkoutCopy } from './checkoutTranslations.js'

import { checkoutPayload } from './checkoutPayload.js'

export function Checkout({ cart, products, lang, cartCopy, formatPrice, onBack }) {
  const t = checkoutCopy[lang]
  const [name, setName] = useState('')
  const [comment, setComment] = useState('')
  const [quote, setQuote] = useState(null)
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

  async function validate(event) {
    event.preventDefault()
    if (pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError('')
    cart.order.clearNotice()
    try {
      const response = await fetch('/api/checkout/validate/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(checkoutPayload(cart.lines, name, comment, quote?.quote_token)),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
      })
      const data = await response.json()
      if (controller.signal.aborted) return
      if (response.ok && ['review', 'review_again', 'validated'].includes(data.status)) setQuote(data)
      else {
        setQuote(null)
        setError(Object.hasOwn(t, data.status) ? data.status : 'failed')
      }
    } catch {
      if (!controller.signal.aborted) setError('failed')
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
        {error && <p role="alert">{t[error]}</p>}
        {quote?.status === 'review_again' && <p role="alert">{t.changed}</p>}
        {quote?.status === 'validated' && !cart.orderEnabled && <p role="status">{t.done}</p>}
        {cart.order.notice && <p role="alert">{orderCopy[lang][cart.order.notice] ?? accessCopy[lang][cart.order.notice]}</p>}
        <div className="menu-cart-heading">
          <Button variant="secondary" onClick={onBack}>{t.back}</Button>
          {quote?.status !== 'validated' && <Button type="submit" disabled={busy}>
            {busy ? t.loading : quote ? t.confirm : t.validate}
          </Button>}
        </div>
      </form>
      {quote?.status === 'validated' && cart.orderEnabled &&
        <OrderAccess cart={cart} name={name} comment={comment} quoteToken={quote.quote_token} lang={lang}
          onReviewAgain={() => { setQuote(null); setError('failed') }} />}
    </div>
  )
}
