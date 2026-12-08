import React from 'react'
import { Copy } from './i18n.jsx'
import { Brand, Button, Status } from './ui/components.jsx'
import haru from '../../images/haru.svg'
import matcha from '../../images/matcha.webp'
import midori from '../../images/midori.svg'
import nodate from '../../images/nodate.webp'
import omusubi from '../../images/omusubi.webp'
import parfait from '../../images/yaponcha.webp'

const mapLink = 'https://yandex.uz/maps/org/yaponcha_anime_cafe/185333215431/?ll=69.244604%2C41.314524&z=17'
const mapPreview = 'https://yandex.uz/map-widget/v1/?ll=69.244604%2C41.314524&z=17&ol=biz&oid=185333215431'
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

export function Visit({ t, hours, gallery, lang }) {
  return (
    <>
      <section id="gallery" className="site-section" hidden={!gallery?.length}>
        <div className="wrap">
          <Heading title={t.galleryTitle} description={t.gallerySub} />
          <div className="gal">
            {gallery?.map(({ id, cover, caption }) => (
              <figure key={id}>
                <div className="gallery-image"><img src={cover} loading="lazy" decoding="async" alt="" /></div>
                <figcaption>{caption[lang]}</figcaption>
              </figure>
            ))}
          </div>
        </div>
      </section>

      <section id="visit" className="site-section visit">
        <div className="wrap">
          <Heading title={t.visitTitle} description={t.visitSub} />
          <div className="visit-grid">
            <a className="visit-map ui-card" href={mapLink} target="_blank" rel="noopener" aria-label={t.openMap}>
              <iframe src={mapPreview} title={t.openMap} loading="lazy" tabIndex={-1} aria-hidden="true" />
              <span className="map-caption"><strong>{t.openMap}</strong><small>{t.metroNote}</small></span>
            </a>
            <div className="ui-card visit-info">
              <dl>
                <div><dt>{t.addressLabel}</dt><dd>{t.addressFull}</dd></div>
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
