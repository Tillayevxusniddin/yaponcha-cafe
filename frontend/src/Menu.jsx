import React, { useEffect, useRef, useState } from 'react'
import { CartDialog, CartLauncher, CartProductAction, animateCartAdd, useCart } from './cart/Cart.jsx'
import { maxQuantity } from './cart/state.js'
import { cartCopy } from './cart/translations.js'
import { Heading } from './CafeSections.jsx'
import { Button, Modal } from './ui/components.jsx'

function useMenu() {
  const [attempt, setAttempt] = useState(0)
  const [state, setState] = useState({ status: 'loading', categories: [] })

  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/menu/', { signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error('Menu request failed')
        return response.json()
      })
      .then((categories) => setState({ status: 'ready', categories }))
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: 'error', categories: [] })
      })
    return () => controller.abort()
  }, [attempt])

  function retry() {
    setState({ status: 'loading', categories: [] })
    setAttempt((previous) => previous + 1)
  }

  return { ...state, retry }
}

function ProductCard({ product, lang, t, formatPrice, onOpen, cart, copy }) {
  const offers = cart.enabled ? [...cart.offers.values()].filter((offer) => offer.product_id === product.id) : []
  const single = offers.length === 1 ? offers[0] : null
  const quantity = single ? cart.lines.find((line) =>
    line.productId === product.id && line.variantKey === single.variant_key)?.quantity ?? 0 : 0
  return <div className="menu-card-entry">

    <button className="ui-card menu-card" type="button" onClick={() => onOpen(product)}>
      <span className="menu-card-visual"><img className="menu-card-image" src={product.cover} alt="" loading="lazy" /></span>
      <span className="menu-card-body">
        <span className="menu-card-title">{product.name[lang]}</span>
        <span className="menu-card-note">{product.description[lang]}</span>
        <span className="menu-card-footer">
          <span className="menu-card-price">{formatPrice(product.price)}</span>
          <span className="menu-card-action">{t.details}<span aria-hidden="true">+</span></span>
        </span>
      </span>
    </button>
    {single && <Button className="menu-card-add" aria-label={copy.add + ' · ' + product.name[lang]}
      disabled={quantity >= maxQuantity}
      onClick={(event) => {
        cart.adjust(product.id, single.variant_key, 1)
        animateCartAdd(event.currentTarget)
      }}>
      <span aria-hidden="true">+</span> {copy.add}
    </Button>}
  </div>
}

function ProductDetails({ product, close, openCart, lang, t, formatPrice, cart, copy }) {
  const dialog = useRef(null)
  if (!product) return null

  return (
    <Modal dialogRef={dialog} className="menu-dialog" aria-labelledby="menu-dialog-title" onClose={close} dismissOnBackdrop>
      <div className="menu-dialog-content">
        <div className="menu-dialog-visual"><img src={product.cover} alt="" /></div>
        <div className="menu-dialog-body">
          <Button variant="icon" className="menu-dialog-close" aria-label={t.close} onClick={() => dialog.current.close()}>×</Button>
          <h2 id="menu-dialog-title">{product.name[lang]}</h2>
          <p className="menu-dialog-description">{product.description[lang]}</p>
          <div className="menu-dialog-prices">
            <div className="menu-dialog-price"><b>{t.price}</b><strong>{formatPrice(product.price)}</strong></div>
          </div>
          {cart.enabled && <CartProductAction key={product.id} productId={product.id} cart={cart} copy={copy} formatPrice={formatPrice} onOpenCart={openCart} />}
        </div>
      </div>
    </Modal>
  )
}

function Shelf({ id, title, products, lang, t, formatPrice, onOpen, cart, copy }) {
  const track = useRef(null)
  const [edges, setEdges] = useState({ start: true, end: true })
  const [paused, setPaused] = useState(false)

  useEffect(() => {
    const element = track.current
    function updateEdges() {
      setEdges({ start: element.scrollLeft < 2, end: element.scrollWidth - element.clientWidth - element.scrollLeft < 2 })
    }
    const resize = new ResizeObserver(updateEdges)
    resize.observe(element)
    element.addEventListener('scroll', updateEdges, { passive: true })
    updateEdges()
    return () => {
      resize.disconnect()
      element.removeEventListener('scroll', updateEdges)
    }
  }, [products])

  useEffect(() => {
    if (paused || products.length < 2) return
    const element = track.current
    const autoplay = window.matchMedia('(max-width: 859px) and (prefers-reduced-motion: no-preference)')
    let visible = false
    const observer = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting }, { threshold: .55 })
    observer.observe(element)
    const timer = window.setInterval(() => {
      if (!autoplay.matches || !visible || element.contains(document.activeElement) || document.querySelector('.ui-modal[open]')) return
      const cards = [...element.children]
      const start = cards[0].offsetLeft
      const next = cards.find((card) => card.offsetLeft - start > element.scrollLeft + 8)
      const atEnd = element.scrollWidth - element.clientWidth - element.scrollLeft < 2
      element.scrollTo({ left: atEnd || !next ? 0 : next.offsetLeft - start, behavior: 'smooth' })
    }, 3600)
    return () => {
      window.clearInterval(timer)
      observer.disconnect()
    }
  }, [products, paused])

  function scroll(direction) {
    setPaused(true)
    const element = track.current
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    element.scrollBy({ left: direction * element.clientWidth * .97, behavior: reduceMotion ? 'instant' : 'smooth' })
  }

  return (
    <section id={id} className="menu-shelf" aria-label={title}>
      <div className="shelf-head">
        <h3>{title}</h3>
        {(!edges.start || !edges.end) && <div className="shelf-actions">
          <Button className="shelf-play" variant="secondary" aria-label={paused ? t.resume : t.pause} onClick={() => setPaused(!paused)}>{paused ? '▶' : 'Ⅱ'}</Button>
          <Button variant="secondary" disabled={edges.start} onClick={() => scroll(-1)}>{t.previous}</Button>
          <Button variant="secondary" disabled={edges.end} onClick={() => scroll(1)}>{t.next}</Button>
        </div>}
      </div>
      <div className="menu-track" ref={track} onPointerDown={() => setPaused(true)} onWheel={() => setPaused(true)}>
        {products.map((item) => <ProductCard key={item.id} product={item} lang={lang} t={t} formatPrice={formatPrice} onOpen={onOpen} cart={cart} copy={copy} />)}
      </div>
    </section>
  )
}

function normalizeSearch(text) {
  return text.normalize('NFKC').toLowerCase().replace(/[ʻʼ’‘'`]/g, '').trim()
}

function MenuSearch({ t, query, setQuery }) {
  const input = useRef(null)
  return (
    <div className="menu-search">
      <label htmlFor="menu-search">{t.menuSearch}</label>
      <div className="menu-search-field">
        <span aria-hidden="true" className="menu-search-icon" />
        <input id="menu-search" ref={input} type="search" enterKeyHint="search" value={query}
          placeholder={t.searchHint} onChange={(event) => setQuery(event.target.value)} />
        {query && <Button variant="icon" aria-label={t.clearSearch} onClick={() => {
          setQuery('')
          input.current.focus()
        }}>×</Button>}
      </div>
    </div>
  )
}

export default function Menu({ lang, t, query, setQuery }) {
  const { status, categories, retry } = useMenu()
  const [categoryId, setCategoryId] = useState(null)
  const [product, setProduct] = useState(null)
  const [cartOpen, setCartOpen] = useState(false)
  const cart = useCart()
  const copy = cartCopy[lang]
  const active = categories.find((category) => category.id === categoryId) ?? categories[0]
  const formatter = new Intl.NumberFormat({ uz: 'uz-UZ', ru: 'ru-RU', en: 'en-US', ja: 'ja-JP' }[lang])
  const formatPrice = (price) => price == null ? '—' : formatter.format(price) + ' ' + t.currency

  function openCart() {
    setProduct(null)
    setCartOpen(true)
  }

  function closeCart() {
    cart.order.clearNotice()
    setCartOpen(false)
  }

  function switchTab(event, index) {
    const finalIndex = categories.length - 1
    const movement = { ArrowLeft: index > 0 ? index - 1 : finalIndex, ArrowRight: index < finalIndex ? index + 1 : 0, Home: 0, End: finalIndex }
    const target = categories[movement[event.key]]
    if (!target) return
    event.preventDefault()
    setCategoryId(target.id)
    document.getElementById('tab-' + target.id)?.focus()
  }

  const subcategories = active?.subcategories.filter((group) => group.products.length > 0) ?? []
  const hasProducts = active && (active.products.length > 0 || subcategories.length > 0)

  const allProducts = categories.flatMap((category) =>
    [...category.products, ...category.subcategories.flatMap((group) => group.products)],
  )
  const search = normalizeSearch(query)
  const matches = search ? allProducts.filter((item) => Object.values(item.name).some((name) => normalizeSearch(name).includes(search))) : []

  return (
    <section id="menu" className="site-section site-menu" tabIndex={-1}>
      <div className="wrap">
        <Heading title={t.menuTitle} description={t.menuSub} />
        {status === 'loading' && <p className="ui-card menu-feedback" role="status">{t.loading}</p>}
        {status === 'error' && (
          <div className="ui-card menu-feedback">
            <p role="alert">{t.error}</p>
            <Button onClick={retry}>{t.retry}</Button>
          </div>
        )}
        {status === 'ready' && !active && <p>{t.empty}</p>}
        {active && <MenuSearch query={query} setQuery={setQuery} t={t} />}
        {active && search && (
          <section className="menu-results" aria-label={t.searchResults}>
            <h3 role="status">{t.searchResults} · {matches.length}</h3>
            {matches.length ? <div className="menu-results-list">
              {matches.map((item) => <ProductCard key={item.id} product={item} lang={lang} t={t} formatPrice={formatPrice} onOpen={setProduct} cart={cart} copy={copy} />)}
            </div> : <p className="ui-card menu-feedback">{t.noMatches}</p>}
          </section>
        )}
        {active && !search && (
          <>
            <div className="tabs" role="tablist" aria-label={t.tabsLabel}>
              {categories.map((category, index) => (
                <button
                  key={category.id}
                  id={'tab-' + category.id}
                  className="tab"
                  type="button"
                  role="tab"
                  aria-controls="menu-panel"
                  aria-selected={active.id === category.id}
                  tabIndex={active.id === category.id ? 0 : -1}
                  onClick={() => setCategoryId(category.id)}
                  onKeyDown={(event) => switchTab(event, index)}
                >
                  {category.name[lang]}
                </button>
              ))}
            </div>
            <div className="menu-groups" id="menu-panel" role="tabpanel" tabIndex={0} aria-labelledby={'tab-' + active.id}>
              {subcategories.length > 1 && <nav className="menu-groups-nav" aria-label={t.drinkGroups}>
                {subcategories.map((group) => <a key={group.id} href={'#menu-group-' + group.id}>{group.name[lang]}</a>)}
              </nav>}
              {!hasProducts && <p>{t.empty}</p>}
              {active.products.length > 0 && <Shelf key={'category-' + active.id} title={active.name[lang]} products={active.products} lang={lang} t={t} formatPrice={formatPrice} onOpen={setProduct} cart={cart} copy={copy} />}
              {subcategories.map((group) => (
                <Shelf key={'subcategory-' + group.id} id={'menu-group-' + group.id} title={group.name[lang]} products={group.products} lang={lang} t={t} formatPrice={formatPrice} onOpen={setProduct} cart={cart} copy={copy} />
              ))}
            </div>
          </>
        )}
      </div>
      {cart.enabled && <CartLauncher cart={cart} copy={copy} formatPrice={formatPrice} onOpen={openCart} />}
      {!cartOpen && <ProductDetails product={product} close={() => setProduct(null)} openCart={openCart} lang={lang} t={t} formatPrice={formatPrice} cart={cart} copy={copy} />}
      {(cart.enabled || cart.order.attempt) && cartOpen && <CartDialog cart={cart} products={new Map(allProducts.map((item) => [item.id, item]))}
        lang={lang} copy={copy} closeLabel={t.close} formatPrice={formatPrice} onClose={closeCart} />}
    </section>
  )
}
