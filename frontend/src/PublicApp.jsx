import React, { useEffect, useRef, useState } from 'react'
import { CafeFacts, Culture, Footer, Hero, Visit } from './CafeSections.jsx'
import Menu from './Menu.jsx'
import CafeMascots from './mascots/CafeMascots.jsx'
import { Copy, languages, translations } from './i18n.jsx'
import { Brand, Button, Modal, Select } from './ui/components.jsx'
import { useCafeData, useHours } from './cafeData.js'
import { useTheme } from './ui/useTheme.js'
import welcomeImage from '../../images/matcha.webp'
import './styles.css'

const sections = [
  ['menu', 'navMenu'], ['matcha', 'navMatcha'], ['heroes', 'navHeroes'],
  ['gacha', 'navGacha'], ['gallery', 'navGallery'], ['visit', 'navVisit'],
]

function Header({ lang, setLang, t, hasGallery }) {
  const [navOpen, setNavOpen] = useState(false)
  const [activeSection, setActiveSection] = useState(null)
  const { isDark, toggle } = useTheme()

  useEffect(() => {
    const sectionElements = sections.map(([id]) => document.getElementById(id))
    function updateSection() {
      const current = sectionElements.findLast((section) => !section.hidden && section.getBoundingClientRect().top <= 120)
      setActiveSection(current?.id ?? null)
    }
    updateSection()
    window.addEventListener('scroll', updateSection, { passive: true })
    return () => window.removeEventListener('scroll', updateSection)
  }, [])

  return (
    <header className="site-header">
      <div className="wrap">
        <Brand href="#top" />
        <nav id="primary-nav" className={navOpen ? 'is-open' : undefined} aria-label={t.navLabel}>
          {sections.filter(([id]) => id !== 'gallery' || hasGallery).map(([id, key]) => (
            <a
              key={id}
              href={'#' + id}
              aria-current={activeSection === id ? 'true' : undefined}
              onClick={() => setNavOpen(false)}
            >
              {t[key]}
            </a>
          ))}
        </nav>
        <div className="header-actions">
          <Select className="language-button" icon="文" value={lang} onChange={(event) => setLang(event.target.value)} aria-label={t.language}>
            {Object.entries(languages).map(([code, label]) => <option key={code} value={code} lang={code}>{label}</option>)}
          </Select>
          <Button variant="icon" className="theme-toggle" aria-label={t.theme} aria-pressed={isDark} onClick={toggle}>{isDark ? '☀' : '☾'}</Button>
          <Button className="menu-toggle" variant="secondary" aria-expanded={navOpen} aria-controls="primary-nav" onClick={() => setNavOpen(!navOpen)}>{t.navMenu}</Button>
        </div>
      </div>
    </header>
  )
}

function Welcome({ t }) {
  const dialog = useRef(null)
  const jumpToMenu = useRef(false)

  function seeMenu() {
    jumpToMenu.current = true
    dialog.current.close()
  }

  function closed() {
    if (!jumpToMenu.current) return
    jumpToMenu.current = false
    const menu = document.getElementById('menu')
    menu.focus({ preventScroll: true })
    menu.scrollIntoView()
  }

  return (
    <Modal dialogRef={dialog} className="welcome-dialog" aria-labelledby="welcome-title" aria-describedby="welcome-text" onClose={closed}>
      <div className="welcome-frame">
        <div className="welcome-photo"><img src={welcomeImage} alt="" /></div>
        <div className="welcome-inner">
          <h2 id="welcome-title">{t.welcomeTitle}</h2>
          <p id="welcome-text">{t.welcomeText}</p>
          <div className="welcome-actions">
            <Button onClick={seeMenu}>{t.seeMenu}</Button>
            <Button variant="secondary" onClick={() => dialog.current.close()}>{t.tour}</Button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

const capsuleColors = ['#e6247a', '#2d7a39', '#1f6fc9', '#f2b705', '#8a3ffc', '#ff7a1a']
const capsuleOffsets = [8, 52, 28, 66, 40, 12, 60, 30, 70, 48]

function Gacha({ t }) {
  const [turns, setTurns] = useState(0)
  const [spinning, setSpinning] = useState(false)

  useEffect(() => {
    if (!spinning) return
    const timer = window.setTimeout(() => setSpinning(false), 1100)
    return () => window.clearTimeout(timer)
  }, [spinning])

  return (
    <section id="gacha" className="site-section">
      <div className="wrap">
        <div className="ui-card gacha">
          <div className="gtxt">
            <h2><Copy text={t.gachaTitle} /></h2>
            <p>{t.gachaText}</p>
            <Button disabled={spinning} onClick={() => {
              setTurns((value) => value + 1)
              setSpinning(true)
            }}>{t.spin}</Button>
          </div>
          <div className={spinning ? 'gm go' : 'gm'} aria-hidden="true">
            <div className="dome">
              {capsuleOffsets.map((top, index) => (
                <i className="cap" key={top} style={{
                  '--c': capsuleColors[index % capsuleColors.length],
                  left: ((index % 4) * 24 + 5) + '%',
                  top: top + '%',
                  rotate: (index * 37) + 'deg',
                }} />
              ))}
            </div>
            <div className="gbody">
              <div className="knob" style={{ transform: 'rotate(' + (turns * 360) + 'deg)' }} />
              <div className="slot" />
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}

const tickerPhrases = ['Oishii! おいしい！', 'Itadakimasu! いただきます！', 'Ocha dōzo! お茶をどうぞ！', 'Ii kaori! いい香り！', 'Gacha-gacha! ガチャガチャ！']

function Ticker({ t }) {
  const [paused, setPaused] = useState(false)
  return (
    <div className="site-ticker" data-paused={paused}>
      <div className="site-ticker-window" aria-hidden="true">
        <div className="site-ticker-track">
          {[0, 1].map((copy) => <div key={copy} className="site-ticker-group">
            {tickerPhrases.map((phrase) => <span key={phrase}>{phrase}</span>)}
          </div>)}
        </div>
      </div>
      <Button className="site-ticker-control" variant="icon" aria-label={paused ? t.resume : t.pause} onClick={() => setPaused(!paused)}>
        {paused ? '▶' : 'Ⅱ'}
      </Button>
    </div>
  )
}

export default function App() {
  const [lang, setLang] = useState('uz')
  const [query, setQuery] = useState('')
  const data = useCafeData()
  const t = translations[lang]
  const hours = useHours(data?.hours, t)

  useEffect(() => {
    document.documentElement.lang = lang
  }, [lang])

  return (
    <>
      <a className="skip-link" href="#menu">{t.skipToMenu}</a>
      <Welcome t={t} />
      <Header lang={lang} setLang={setLang} t={t} hasGallery={Boolean(data?.gallery.length)} />
      <main id="top">
        <Hero t={t} hours={hours} />
        <Ticker t={t} />
        <Menu lang={lang} t={t} query={query} setQuery={setQuery} />
        <Culture t={t} onMatcha={() => setQuery('Matcha')} />
        <Gacha t={t} />
        <CafeFacts t={t} />
        <Visit t={t} hours={hours} gallery={data?.gallery} lang={lang} />
      </main>
      <Footer t={t} hours={hours} />
      <CafeMascots t={t} />
    </>
  )
}

