import { orderCopy } from '../cart/orderCopy.js'
import React, { createContext, useContext } from 'react'
import { Select } from '../ui/components.jsx'
import { languages, translations as siteCopy } from '../i18n.jsx'
import translations from './translations.json'
import { orderSecurityCopy } from './orderSecurityCopy.js'
import iikoTranslations from './iikoTranslations.json'

export const AdminLanguage = createContext(null)

const locales = { uz: 'uz-UZ', ru: 'ru-RU', en: 'en-GB', ja: 'ja-JP' }
const formatters = Object.fromEntries(Object.entries(locales).map(([lang, locale]) => [
  lang, {
    numbers: new Intl.NumberFormat(locale),
    dates: new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' }),
    collator: new Intl.Collator(locale, { numeric: true }),
    weekdays: siteCopy[lang].weekdays.split('|'),
  },
]))

export function interpolate(template, values) {
  return template.replace(/\{(\w+)\}/g, (_, key) => values[key])
}

export function useAdminCopy() {
  const { lang, setLang } = useContext(AdminLanguage)
  const t = { ...siteCopy[lang], ...translations[lang], ...iikoTranslations[lang], orderSecurity: orderSecurityCopy[lang].orderSecurity, orderSecurityDesc: orderSecurityCopy[lang].orderSecurityDesc, orders: orderCopy[lang].admin, ordersDesc: orderCopy[lang].adminDesc }
  const { numbers, dates, collator, weekdays } = formatters[lang]
  return {
    lang, setLang, t, numbers, collator, weekdays,
    name: (entry) => entry['name_' + lang] || entry.name_uz || entry.iiko_name,
    hourName: (item) => item.weekday === null ? dates.format(new Date(item.date + 'T12:00:00Z')) : weekdays[item.weekday],
    errorText: (error) => typeof error === 'string' ? t[error] : t[error?.translationKey || 'requestFailed'],
  }
}

export function LanguageSelect() {
  const { lang, setLang, t } = useAdminCopy()
  return (
    <Select className="work-language" icon="文" aria-label={t.language} value={lang} onChange={(event) => setLang(event.target.value)}>
      {Object.entries(languages).map(([code, label]) => <option key={code} value={code} lang={code}>{label}</option>)}
    </Select>
  )
}
