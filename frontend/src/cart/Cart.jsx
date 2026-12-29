import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Checkout } from './Checkout.jsx'
import { OrderStatus, useOrder } from './Order.jsx'
import { orderCopy } from './orderCopy.js'
import { checkoutCopy } from './checkoutTranslations.js'
import { Button, Modal, Select } from '../ui/components.jsx'
import { adjustLine, lineKey, maxQuantity, offerIndex, readLines, storageKey, summarize } from './state.js'

export function useCart() {
  const [catalog, setCatalog] = useState({ enabled: false, items: [] })
  const [lines, setLines] = useState(() => {
    try { return readLines(localStorage.getItem(storageKey)) } catch { return [] }
  })
  const offers = useMemo(() => offerIndex(catalog.items), [catalog.items])

  useEffect(() => {
    let lastRequest
    let timer
    async function refresh() {
      if (document.hidden) return
      lastRequest?.abort()
      clearTimeout(timer)
      const controller = new AbortController()
      lastRequest = controller
      try {
        const response = await fetch('/api/cart/catalog/', { cache: 'no-store', signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]) })
        if (!response.ok) throw new Error('Unable to read cart catalog')
        const data = await response.json()
        if (!Array.isArray(data.items)) throw new Error('Invalid cart catalog')
        if (!controller.signal.aborted) setCatalog({ enabled: data.enabled === true, checkoutEnabled: data.checkout_enabled === true, orderEnabled: data.order_enabled === true, items: data.items })
      } catch {
        if (!controller.signal.aborted) setCatalog((current) => ({ ...current, items: [] }))
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 20000)
      }
    }
    refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      lastRequest?.abort()
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [])

  const [acceptedCleanup, setAcceptedCleanup] = useState(false)
  useEffect(() => {
    if (!catalog.enabled && !acceptedCleanup) {
      // Keep disabled-mode storage intact unless an accepted order clears it.
      return
    }
    try { localStorage.setItem(storageKey, JSON.stringify(lines)) } catch { /* Storage may be blocked. */ }
  }, [catalog.enabled, acceptedCleanup, lines])

  const order = useOrder((purchased) => {
    setAcceptedCleanup(true)
    setLines((current) => current.flatMap((line) => {
      const item = purchased.find((entry) => entry.productId === line.productId && entry.variantKey === line.variantKey)
      if (!item) return [line]
      const quantity = line.quantity - item.quantity
      return quantity > 0 ? [{ ...line, quantity }] : []
    }))
  })

  return {
    order, orderEnabled: catalog.orderEnabled, enabled: catalog.enabled, checkoutEnabled: catalog.checkoutEnabled, lines, offers, ...summarize(lines, offers),
    adjust: (productId, variantKey, delta) =>
      setLines((previous) => adjustLine(previous, offers, productId, variantKey, delta)),
    remove: (key) => setLines((previous) => previous.filter((line) => lineKey(line.productId, line.variantKey) !== key)),
    clear: () => setLines([]),
  }
}

export function animateCartAdd(source, target = document.querySelector('.menu-cart-launcher button')) {
  if (!target || typeof target.animate !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const start = source.getBoundingClientRect()
  const end = target.getBoundingClientRect()
  const x = start.left + start.width / 2
  const y = start.top + start.height / 2
  const dx = end.left + end.width / 2 - x
  const dy = end.top + end.height / 2 - y
  const dot = document.createElement('span')
  dot.className = 'menu-cart-flight'
  dot.setAttribute('aria-hidden', 'true')
  dot.style.left = x + 'px'
  dot.style.top = y + 'px'
  const layer = source.closest('dialog') ?? document.body
  layer.append(dot)
  const flight = dot.animate([
    { transform: 'translate(-50%, -50%) scale(1)', opacity: 1 },
    { transform: `translate(calc(-50% + ${dx * .45}px), calc(-50% + ${dy * .45 - 30}px)) scale(.85)`, opacity: 1 },
    { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(.3)`, opacity: 0 },
  ], { duration: 460, easing: 'ease-out' })
  flight.onfinish = () => {
    dot.remove()
    target.animate([{ scale: '1' }, { scale: '1.07' }, { scale: '1' }], { duration: 220 })
  }
  flight.oncancel = () => dot.remove()
}

export function CartLauncher({ cart, copy, formatPrice, onOpen }) {
  return <div className="menu-cart-launcher" data-empty={cart.quantity === 0}>
    <Button aria-haspopup="dialog" onClick={onOpen}>
      <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
        <path d="M2 4h3l2.2 10h11.2l2.4-7H5.7" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="9" cy="19" r="1.3" /><circle cx="17" cy="19" r="1.3" />
      </svg>
      <span>{copy.cart}</span>
      <span className="menu-cart-count" aria-live="polite">{cart.quantity}</span>
      <strong className="menu-cart-total" aria-label={(cart.unavailable ? copy.partial : copy.total) + ' ' + formatPrice(cart.amount)}>
        {formatPrice(cart.amount)}
      </strong>
    </Button>
  </div>
}

export function CartProductAction({ productId, cart, copy, formatPrice, onOpenCart }) {
  const [selected, setSelected] = useState('')
  const [added, setAdded] = useState('')
  const noticeTimer = useRef(null)
  const actions = useRef(null)
  useEffect(() => () => clearTimeout(noticeTimer.current), [])
  const variants = [...cart.offers.values()].filter((offer) => offer.product_id === productId)
  const choice = variants.length === 1 ? variants[0].variant_key : selected
  const key = lineKey(productId, choice)
  const offer = cart.offers.get(key)
  const quantity = cart.lines.find((line) => lineKey(line.productId, line.variantKey) === key)?.quantity ?? 0

  return (
    <div className="menu-cart-action">
      {variants.length > 1 && <Select aria-label={copy.variant} value={offer ? choice : ''} onChange={(event) => {
        setSelected(event.target.value)
        setAdded('')
      }}>
        <option value="">{copy.choose}</option>
        {variants.map(({ variant_key, variant_label, unit_price }) => (
          <option value={variant_key} key={variant_key}>{variant_label ?? copy[variant_key] ?? variant_key} · {formatPrice(unit_price)}</option>
        ))}
      </Select>}
      <div className="menu-cart-action-buttons" ref={actions}>
        <Button disabled={!offer || quantity >= maxQuantity} onClick={(event) => {
          cart.adjust(productId, choice, 1)
          animateCartAdd(event.currentTarget, actions.current?.lastElementChild)
          setAdded(key)
          clearTimeout(noticeTimer.current)
          noticeTimer.current = setTimeout(() => setAdded(''), 1800)
        }}>{copy.add}</Button>
        <Button variant="secondary" aria-haspopup="dialog" onClick={onOpenCart}>{copy.openCart} · {cart.quantity}</Button>
      </div>
      <span role="status">{variants.length === 0 ? copy.unavailable : added === key ? copy.added : ''}</span>
    </div>
  )
}

export function CartDialog({ cart, products, lang, copy, closeLabel, formatPrice, onClose }) {
  const dialog = useRef(null)
  const [checkoutOpen, setCheckoutOpen] = useState(false)
  const checkingOut = checkoutOpen && cart.checkoutEnabled && !cart.order.attempt
  const checkoutTitle = checkoutCopy[lang].open
  return (
    <Modal dialogRef={dialog} className="menu-cart-dialog" aria-labelledby="cart-dialog-title" onClose={onClose} dismissOnBackdrop>
      <header className="menu-cart-heading">
        <h2 id="cart-dialog-title">{cart.order.attempt ? orderCopy[lang].number : checkingOut ? checkoutTitle : copy.cart + " · " + cart.quantity}</h2>
        <Button variant="icon" aria-label={closeLabel} onClick={() => dialog.current.close()}>×</Button>
      </header>
      {cart.order.attempt ? <OrderStatus order={cart.order} lang={lang} formatPrice={formatPrice} cartCopy={copy} />
        : checkingOut ? <Checkout cart={cart} products={products} lang={lang} cartCopy={copy}
        formatPrice={formatPrice} onBack={() => { cart.order.clearNotice(); setCheckoutOpen(false) }} /> : !cart.lines.length ? <p>{copy.empty}</p> : <>
        <ul className="menu-cart-lines">
          {cart.lines.map((line) => {
            const key = lineKey(line.productId, line.variantKey)
            const offer = cart.offers.get(key)
            const name = products.get(line.productId)?.name[lang] ?? '#' + line.productId
            const change = (delta) => cart.adjust(line.productId, line.variantKey, delta)
            return (
              <li key={key} className="menu-cart-line">
                <div>
                  <strong>{name}</strong>
                  {line.variantKey !== 'default' && <small>{offer?.variant_label ?? copy[line.variantKey] ?? line.variantKey}</small>}
                  <span>{offer ? formatPrice(offer.unit_price) : copy.unavailable}</span>
                </div>
                <div className="menu-cart-stepper">
                  <Button variant="icon" aria-label={copy.decrease + ' · ' + name} onClick={() => change(-1)}>−</Button>
                  <output aria-live="polite">{line.quantity}</output>
                  <Button variant="icon" aria-label={copy.increase + ' · ' + name}
                    disabled={!offer || line.quantity >= maxQuantity} onClick={() => change(1)}>+</Button>
                  <Button variant="secondary" aria-label={copy.remove + ' · ' + name} onClick={() => cart.remove(key)}>{copy.remove}</Button>
                </div>
              </li>
            )
          })}
        </ul>
        <footer className="menu-cart-heading menu-cart-footer">
          <Button variant="secondary" onClick={cart.clear}>{copy.clear}</Button>
          <p aria-live="polite">{cart.unavailable ? copy.partial : copy.total} <strong>{formatPrice(cart.amount)}</strong></p>
          {cart.checkoutEnabled && <Button disabled={cart.unavailable} onClick={() => { cart.order.clearNotice(); setCheckoutOpen(true) }}>{checkoutTitle}</Button>}
        </footer>
      </>}
    </Modal>
  )
}
