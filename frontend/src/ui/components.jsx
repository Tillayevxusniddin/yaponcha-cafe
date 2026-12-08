import React, { useLayoutEffect, useRef } from 'react'

export function Brand({ href = '/', className = '' }) {
  return (
    <a href={href} className={'ui-brand ' + className}>
      <img src={import.meta.env.BASE_URL + 'images/yaponcha_logo.svg'} alt="Yaponcha Anime Cafe" width="894" height="719" />
    </a>
  )
}

export function Button({ href, variant = 'primary', className = '', children, ...props }) {
  const style = ['ui-button', 'ui-button--' + variant, className].filter(Boolean).join(' ')
  return href
    ? <a className={style} href={href} {...props}>{children}</a>
    : <button className={style} type="button" {...props}>{children}</button>
}

export function Select({ children, className = '', icon, ...props }) {
  return (
    <span className={'ui-select ' + className}>
      {icon && <span className="ui-select-icon" aria-hidden="true">{icon}</span>}
      <select className="ui-select-control" {...props}>{children}</select>
    </span>
  )
}

export function Status({ tone = 'draft', children, className = '' }) {
  return <span className={'ui-status ui-status--' + tone + ' ' + className}>{children}</span>
}

let scrollLocks = 0
let scrollPosition = { x: 0, y: 0 }

function lockDocument() {
  const root = document.documentElement
  let released = false
  if (scrollLocks === 0) {
    scrollPosition = { x: window.scrollX, y: window.scrollY }
    root.style.setProperty('--ui-scroll-offset', -scrollPosition.y + 'px')
    root.classList.add('ui-scroll-locked')
  }
  scrollLocks += 1
  return () => {
    if (released) return
    released = true
    scrollLocks -= 1
    if (scrollLocks === 0) {
      root.classList.remove('ui-scroll-locked')
      root.style.removeProperty('--ui-scroll-offset')
      window.scrollTo({ left: scrollPosition.x, top: scrollPosition.y, behavior: 'instant' })
    }
  }
}

export function Modal({ children, dialogRef, className = '', onClose, onCancel, dismissOnBackdrop = false, ...props }) {
  const localRef = useRef(null)
  const releaseScroll = useRef(null)
  const ref = dialogRef ?? localRef
  useLayoutEffect(() => {
    const dialog = ref.current
    releaseScroll.current = lockDocument()
    if (!dialog.open) dialog.showModal()
    return () => {
      if (dialog.open) dialog.close()
      releaseScroll.current?.()
    }
  }, [ref])

  return (
    <dialog ref={ref} className={'ui-modal ' + className} onClose={(event) => {
      releaseScroll.current?.()
      onClose?.(event)
    }} onCancel={onCancel} {...props}
      onClick={dismissOnBackdrop ? (event) => {
        if (event.currentTarget === event.target) ref.current.close()
      } : undefined}
    >
      {children}
    </dialog>
  )
}
