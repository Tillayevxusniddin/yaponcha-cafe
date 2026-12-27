import React, { useState } from 'react'
import { Copy } from './i18n.jsx'
import { Brand, Button, Status } from './ui/components.jsx'
import haru from '../../images/haru.svg'
import matcha from '../../images/matcha.webp'
import midori from '../../images/midori.svg'
import nodate from '../../images/nodate.webp'
import omusubi from '../../images/omusubi.webp'
import parfait from '../../images/yaponcha.webp'
import cityMap from '../../images/visit-map.svg'

const mapLink = 'https://yandex.uz/maps/org/yaponcha_anime_cafe/185333215431/?ll=69.244604%2C41.314524&z=17'
const instagramLink = 'https://www.instagram.com/yaponcha_animecafe'

export function Heading({ title, description }) {
  return (
    <div className="head">
      <h2><Copy text={title} /></h2>
      {description && <p><Copy text={description} /></p>}
    </div>
  )
}

function seededUnit(seed) {
  const value = Math.sin(seed * 12.9898) * 43758.5453
  return value - Math.floor(value)
}

const petals = Array.from({ length: 20 }, (_, index) => {
  const seed = index * 7.917 + 41
  const duration = 15 + seededUnit(seed + 1) * 20
  return {
    '--petal-left': seededUnit(seed) * 100 + '%',
    '--petal-duration': duration + 's',
    '--petal-delay': -duration * (0.14 + seededUnit(seed + 2) * 0.7) + 's',
    '--petal-size': 10 + seededUnit(seed + 3) * 20 + 'px',
  }
})

function SakuraPetals() {
  return (
    <div className="hero-sakura" aria-hidden="true">
      {petals.map((petal) => <span key={petal['--petal-left']} style={petal} />)}
    </div>
  )
}

export function Hero({ t, hours }) {
  return (
    <section className="hero" aria-labelledby="hero-title">
      <SakuraPetals />
      <div className="wrap hero-grid">
        <div className="hero-copy">
          <div className="hero-greet">
            <img width="76" height="76" alt="" src={midori} />
            <p className="hero-greet-bubble"><strong>Irasshaimase!</strong> <span lang="ja">いらっしゃいませ！</span></p>
          </div>
          <h1 id="hero-title">Yaponcha <span>Anime Cafe</span></h1>
          <p className="hero-kana" lang="ja">日本から来たアニメカフェ</p>
          <p className="hero-description"><Copy text={t.heroText} /></p>
          <div className="hero-actions">
            <Button href="#menu">{t.seeMenu}</Button>
            <Button href="#visit" variant="secondary">{t.navVisit}</Button>
          </div>
        </div>
        <div className="hero-photos">
          <figure className="hero-photo hero-matcha">
            <img src={matcha} width="700" height="594" alt="" fetchPriority="high" />
            <figcaption>Matcha <span lang="ja">抹茶</span></figcaption>
          </figure>
          <figure className="hero-photo">
            <img src={omusubi} width="600" height="900" alt="" />
            <figcaption>Omusubi <span lang="ja">おむすび</span></figcaption>
          </figure>
          <figure className="hero-photo">
            <img src={parfait} width="600" height="900" alt="" />
            <figcaption>Parfait <span lang="ja">パフェ</span></figcaption>
          </figure>
        </div>
      </div>
      <div className="wrap">
        <div className="hero-meta">
          <a href="#visit"><Copy text={t.addressShort} /></a>
          {hours && <><span>{hours.label}</span>
          <Status tone={hours.open ? 'active' : 'closed'}>{hours.open ? t.open : t.closed}</Status></>}
        </div>
      </div>
    </section>
  )
}

export function Culture({ t, onMatcha }) {
  return (
    <>
      <section id="matcha" className="site-section culture">
        <div className="wrap">
          <div className="culture-grid">
            <article className="ui-card matcha-story">
              <img src={matcha} alt="" loading="lazy" />
              <div className="story-copy">
                <h2><Copy text={t.matchaTitle} /></h2>
                <p><Copy text={t.matchaText} /></p>
                <Button href="#menu" variant="secondary" onClick={onMatcha}>{t.pricesButton}</Button>
              </div>
            </article>
            <article className="ui-card nodate-story">
              <img src={nodate} alt="" loading="lazy" />
              <div className="story-copy">
                <h3><Copy text={t.nodateTitle} /></h3>
                <p><Copy text={t.nodateText} /></p>
              </div>
            </article>
          </div>
        </div>
      </section>
      <section id="heroes" className="site-section">
        <div className="wrap">
          <Heading title={t.heroesTitle} description={t.heroesSub} />
          <div className="character-grid">
            {[
              ['Midori', 'ミドリ', midori, t.midoriText, 'Ocha dōzo!', 'お茶をどうぞ！'],
              ['Haru', 'ハル', haru, t.haruText, 'Ii kaori!', 'いい香り！'],
            ].map(([name, kana, image, text, quote, japanese]) => (
              <article className="ui-card character" key={name}>
                <div className="character-portrait"><img src={image} alt="" width="150" height="150" loading="lazy" /></div>
                <div><h3>{name} <span className="jp" lang="ja">{kana}</span></h3>
                  <p>{text}</p><blockquote>{quote} <small lang="ja">{japanese}</small></blockquote>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>
    </>
  )
}

export function CafeFacts({ t }) {
  return (
    <section id="set" className="site-section">
      <div className="wrap facts-grid">
        <article className="ui-card deal">
          <strong>+10 000 <small>{t.currency}</small></strong>
          <p>{t.drinkSetText}</p>
          <ul>{['Coca-Cola', 'Coca-Cola Zero', 'Fanta', 'Sprite'].map((name) => <li key={name}>{name}</li>)}</ul>
        </article>
        <div className="fact-list ui-card">
          {[1, 2, 3].map((index) => (
            <article key={index}><h3><Copy text={t['fact' + index + 'Title']} /></h3><p>{t['fact' + index + 'Text']}</p></article>
          ))}
        </div>
      </div>
    </section>
  )
}

function Gallery({ t, photos, lang }) {
  const [paused, setPaused] = useState(false)
  // Half of the loop must be wider than the screen, so a short gallery repeats up to eight cards.
  const loop = photos?.length
    ? Array.from({ length: Math.ceil(8 / photos.length) }, () => photos).flat()
    : []
  return (
    <section id="gallery" className="site-section" hidden={!loop.length}>
      <div className="wrap gal-head">
        <Heading title={t.galleryTitle} description={t.gallerySub} />
        <Button className="gal-control" variant="icon" aria-label={paused ? t.resume : t.pause} onClick={() => setPaused(!paused)}>
          {paused ? '▶' : 'Ⅱ'}
        </Button>
      </div>
      <div className="gal" data-paused={paused}>
        <div className="gal-track" style={{ '--gal-count': loop.length }}>
          {[0, 1].map((copy) => (
            <div className="gal-group" key={copy} aria-hidden={copy === 1}>
              {loop.map(({ id, cover, caption }, index) => (
                <figure key={index + '-' + id} aria-hidden={index >= photos.length || undefined}>
                  <img src={cover} loading="lazy" decoding="async" alt="" />
                  <figcaption>
                    {caption[lang]}
                    {lang !== 'ja' && <span lang="ja">{caption.ja}</span>}
                  </figcaption>
                </figure>
              ))}
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

function CityMap({ t }) {
  return (
    <div className="visit-map">
      <div className="visit-map-art" aria-hidden="true">
        <svg viewBox="-1100 -560 2200 1120">
          <use href={cityMap + '#map'} />
          <path className="visit-route" d="M-78 227l1 28-20 0-1 21-10 0 2-43 31-53 12-35 2-44 15 4 15 0 44-44L0 0" />
        </svg>
      </div>
      <span className="visit-metro"><b aria-hidden="true">M</b>{t.metroNote}</span>
      <a className="visit-pin" href={mapLink} target="_blank" rel="noopener" aria-label={'Yaponcha Anime Cafe — ' + t.openMap}>
        <svg viewBox="0 0 48 60" width="58" height="72" aria-hidden="true">
          <path className="visit-pin-body" d="M24 1a23 23 0 0 1 23 23c0 15-16 23-23 35C17 47 1 39 1 24A23 23 0 0 1 24 1Z" />
          <path className="visit-pin-cup" d="M13 20h19v8a8 8 0 0 1-8 8h-3a8 8 0 0 1-8-8Zm19 2h2a4 4 0 0 1 0 8h-2M19 11v4m7-4v4" />
        </svg>
        <strong>Yaponcha Anime Cafe</strong>
      </a>
      <a className="visit-map-credit" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap</a>
    </div>
  )
}

export function Visit({ t, hours, gallery, lang }) {
  return (
    <>
      <Gallery t={t} photos={gallery} lang={lang} />

      <section id="visit" className="site-section visit">
        <CityMap t={t} />
        <div className="wrap">
          <div className="visit-info">
            <Heading title={t.visitTitle} description={t.visitSub} />
            <dl>
              <div className="visit-address"><dt>{t.addressLabel}</dt><dd>{t.addressFull}</dd></div>
              {hours && <div><dt>{t.hoursLabel}</dt><dd>{hours.label} <Status tone={hours.open ? 'active' : 'closed'}>{hours.open ? t.open : t.closed}</Status>
                {hours.exception && <small>{t.specialHours}</small>}
                <details className="weekly-hours">
                  <summary>{t.weeklyHours}</summary>
                  <ul>{t.weekdays.split('|').map((day, index) => <li key={day}><span>{day}</span><span>{hours.weekly[index]}</span></li>)}</ul>
                </details>
              </dd></div>}
              <div><dt>{t.phoneLabel}</dt><dd><a href="tel:+998501520359">+998 50 152 03 59</a></dd></div>
              <div><dt>{t.instagramLabel}</dt><dd><a href={instagramLink} target="_blank" rel="noopener">@yaponcha_animecafe</a></dd></div>
            </dl>
            <div className="map-links">
              <Button href={mapLink} target="_blank" rel="noopener">{t.openMap}</Button>
              <Button href="https://www.google.com/maps/search/?api=1&query=41.314524,69.244604" target="_blank" rel="noopener" variant="secondary">{t.openGoogleMap}</Button>
              <Button href="https://taxi.yandex.uz/uz/order?gfrom=41.314524,69.244604" target="_blank" rel="noopener" variant="secondary">{t.callTaxi}</Button>
            </div>
          </div>
        </div>
      </section>
    </>
  )
}

export function Footer({ t, hours }) {
  return (
    <footer className="site-footer">
      <div className="wrap">
        <Brand href="#top" />
        <div><span>{t.addressFull}</span>{hours && <span>{hours.label}</span>}</div>
        <div><a href="tel:+998501520359">+998 50 152 03 59</a><a href={instagramLink} target="_blank" rel="noopener">@yaponcha_animecafe</a></div>
      </div>
    </footer>
  )
}
