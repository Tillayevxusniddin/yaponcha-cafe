import React from 'react'
import translations from './translations.json'

export const languages = {
  uz: 'Oʻzbek',
  ru: 'Русский',
  en: 'English',
  ja: '日本語',
}

export { translations }

// The prototype uses inline spans in a few headings and labels.
export function Copy({ text }) {
  if (!text) return null
  const parts = text.split(/(<span(?: class="jp")?>[^<]*<\/span>)/g)
  return parts.map((part, index) => {
    const span = part.match(/^<span( class="jp")?>([^<]*)<\/span>$/)
    return span ? <span key={index} className={span[1] ? 'jp' : undefined}>{span[2]}</span> : part
  })
}
