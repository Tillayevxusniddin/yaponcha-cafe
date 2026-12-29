import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { accessCopy } from './accessCopy.js'
import { checkoutPayload } from './checkoutPayload.js'
import { orderCopy } from './orderCopy.js'
import { locate } from '../location.js'

export function OrderAccess({ cart, name, comment, prepareQuote, lang, onReviewAgain, onBusy }) {
  const copy = accessCopy[lang]
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const task = useRef(null)
  useEffect(() => () => task.current?.abort(), [])

  async function authorize() {
    if (task.current) return
    const controller = new AbortController()
    task.current = controller
    onBusy(true)
    setError('')
    cart.order.clearNotice()
    setStatus('locating')
    try {
      if (!navigator.geolocation || !globalThis.isSecureContext) {
        setError('denied')
        return
      }
      const permission = await navigator.permissions?.query({ name: 'geolocation' }).catch(() => null)
      if (controller.signal.aborted) return
      if (permission?.state === 'denied') {
        setError('denied')
        return
      }
      if (permission?.state !== 'granted') setStatus('permission')
      const reading = await locate()
      if (controller.signal.aborted) return
      setStatus('verifying')
      const quoteToken = await prepareQuote(controller.signal)
      if (!quoteToken || controller.signal.aborted) return
      const details = {
        ...checkoutPayload(cart.lines, name, comment, quoteToken), ...reading,
        ...(cart.order.afterOrderKey && { after_order_key: cart.order.afterOrderKey }),
      }
      const response = await fetch('/api/orders/authorize/', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(details),
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
        cache: 'no-store',
      })
      if (controller.signal.aborted) return
      if (response.status === 429) {
        setError('rate_limited')
        return
      }
      const data = await response.json()
      if (response.ok && typeof data.authorization_grant === 'string') {
        await cart.order.send(cart.lines, name, comment, quoteToken, data.authorization_grant)
      } else if (data.status === 'review_again') {
        onReviewAgain()
      } else {
        setError(Object.hasOwn(copy, data.status) ? data.status : 'unavailable')
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.code === 1 ? 'denied' : failure.code === 3 ? 'timeout' : 'unavailable')
    } finally {
      task.current = null
      if (!controller.signal.aborted) {
        setStatus('')
        onBusy(false)
      }
    }
  }

  return <div className="menu-checkout-access">
    {status && <p role="status">{copy[status]}</p>}
    {error && <p role="alert">{copy[error]}</p>}
    <Button onClick={authorize} disabled={!!status}>{orderCopy[lang].send}</Button>
  </div>
}
