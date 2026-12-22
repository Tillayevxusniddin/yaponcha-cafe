import React, { useEffect, useState } from 'react'
import { Button } from '../ui/components.jsx'
import { spriteScale } from './pixel-grid.js'
import './mascots.css'

const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)')

export default function CafeMascots({ t }) {
  const [enabled, setEnabled] = useState(() => !motionPreference.matches)
  const [minimized, setMinimized] = useState(() => document.hidden)

  useEffect(() => {
    function followPreference(event) {
      setEnabled(!event.matches)
    }

    function followTab() {
      setMinimized(document.hidden)
    }

    motionPreference.addEventListener('change', followPreference)
    document.addEventListener('visibilitychange', followTab)
    return () => {
      motionPreference.removeEventListener('change', followPreference)
      document.removeEventListener('visibilitychange', followTab)
    }
  }, [])

  useEffect(() => {
    if (!enabled || minimized) return

    let disposed = false
    let momo
    let sora
    let updateSora
    let footerObserver
    let inset = 0
    const bottomInset = () => inset
    function measureCart() {
      const cart = document.querySelector('.menu-cart-launcher')
      const next = cart ? Math.ceil(window.innerHeight - cart.getBoundingClientRect().top + 8) : 0
      if (next === inset) return false
      inset = next
      return true
    }
    Promise.all([
      import('./vendor/desksprite.js'),
      import('./vendor/webmeji.js'),
      import('./art.js'),
    ]).then(([{ default: DeskSprite }, { Creature }, { momoSkin, soraConfig }]) => {
      if (disposed) return
      measureCart()
      const footer = document.querySelector('.site-footer')
      footerObserver = new ResizeObserver(() => {
        if (measureCart()) window.dispatchEvent(new Event('resize'))
      })
      if (footer) footerObserver.observe(footer)
      momo = DeskSprite.start({ desk: false, skin: momoSkin, bottomInset })
      let currentScale
      updateSora = () => {
        const scale = spriteScale(window.innerWidth <= 720 ? 2.4 : 3.25)
        if (currentScale?.pixels === scale.pixels && currentScale?.ratio === scale.ratio) return
        sora?.destroy()
        sora = new Creature('cafe-sora', { ...soraConfig(scale), bottomInset })
        currentScale = scale
      }
      updateSora()
      window.addEventListener('resize', updateSora)
    }).catch(() => {
      momo?.destroy()
      sora?.destroy()
      if (!disposed) setEnabled(false)
    })

    return () => {
      disposed = true
      footerObserver?.disconnect()
      if (updateSora) window.removeEventListener('resize', updateSora)
      momo?.destroy()
      sora?.destroy()
    }
  }, [enabled, minimized])

  return (
    <Button variant="icon" className="mascot-toggle" aria-label={t.mascots}
      aria-pressed={enabled} title={enabled ? t.hideMascots : t.showMascots} onClick={() => setEnabled(!enabled)}>
      <svg viewBox="0 0 24 24" width="19" height="19" fill="currentColor" aria-hidden="true">
        <ellipse cx="4.5" cy="9" rx="2.2" ry="2.8" transform="rotate(-24 4.5 9)" />
        <ellipse cx="9.3" cy="5.9" rx="2.1" ry="2.75" transform="rotate(-12 9.3 5.9)" />
        <ellipse cx="14.7" cy="5.9" rx="2.1" ry="2.75" transform="rotate(12 14.7 5.9)" />
        <ellipse cx="19.5" cy="9" rx="2.2" ry="2.8" transform="rotate(24 19.5 9)" />
        <path d="M12 11c-2.2 0-3.4 1.7-4.8 3.2-1.2 1.3-2.2 2.5-1.8 4.1.3 1.4 1.7 2.4 3 2 1.2-.4 2.1-1 3.6-1s2.4.6 3.6 1c1.3.4 2.7-.6 3-2 .4-1.6-.6-2.8-1.8-4.1C15.4 12.7 14.2 11 12 11Z" />
      </svg>
    </Button>
  )
}
