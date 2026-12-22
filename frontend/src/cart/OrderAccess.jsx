import React, { useEffect, useRef, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { accessCopy } from './accessCopy.js'
import { checkoutPayload } from './checkoutPayload.js'
import { orderCopy } from './orderCopy.js'

function locate() {
  return new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(
      ({ coords, timestamp }) => resolve({
        latitude: coords.latitude, longitude: coords.longitude,
        accuracy: coords.accuracy, measured_at: timestamp,
      }),
      reject,
      { maximumAge: 0, enableHighAccuracy: true, timeout: 15000 },
    )
  })
}

export function OrderAccess({ cart, name, comment, quoteToken, lang, onReviewAgain }) {
  const copy = accessCopy[lang]
  const canMaskText = globalThis.CSS?.supports('-webkit-text-security', 'disc')
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [pin, setPin] = useState('')
  const [hasLocation, setHasLocation] = useState(false)
  const location = useRef(null)
  const task = useRef(null)
  useEffect(() => () => task.current?.abort(), [])

  async function verifyLocation() {
    if (task.current) return
    const controller = new AbortController()
    task.current = controller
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
      location.current = reading
      setHasLocation(true)
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.code === 1 ? 'denied' : failure.code === 3 ? 'timeout' : 'unavailable')
    } finally {
      if (!controller.signal.aborted) setStatus('')
      task.current = null
    }
  }

  async function authorize() {
    if (task.current || !location.current || !/^[0-9]{4}$/.test(pin)) return
    const controller = new AbortController()
    task.current = controller
    setStatus('verifying')
    setError('')
    cart.order.clearNotice()
    const details = { ...checkoutPayload(cart.lines, name, comment, quoteToken), ...location.current, pin,
      ...(cart.order.afterOrderKey && { after_order_key: cart.order.afterOrderKey }),
    }
    setPin('')
    setHasLocation(false)
    location.current = null
    try {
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
    } catch {
      if (!controller.signal.aborted) setError('unavailable')
    } finally {
      task.current = null
      if (!controller.signal.aborted) setStatus('')
    }
  }

  return <div className="menu-checkout-access">
    {status && <p role="status">{copy[status]}</p>}
    {error && <p role="alert">{copy[error]}</p>}
    {hasLocation ? <>
      <label>{copy.pin}<input className="menu-order-pin" type={canMaskText ? 'text' : 'password'}
        inputMode="numeric" autoComplete="off" spellCheck={false} autoCapitalize="none"
        data-1p-ignore data-lpignore="true"
        value={pin} maxLength={4} onChange={(event) => setPin(event.target.value.replace(/[^0-9]/g, ''))}
        onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); authorize() } }} /></label>
      <Button onClick={authorize} disabled={!!status || pin.length !== 4}>{orderCopy[lang].send}</Button>
    </> : <Button onClick={verifyLocation} disabled={!!status}>{orderCopy[lang].send}</Button>}
  </div>
}
