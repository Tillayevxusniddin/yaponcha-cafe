import React, { useState } from 'react'
import { Button, Modal, Select, Status } from '../ui/components'
import { adminRequest } from './client'

import { useAdminCopy } from './i18n.jsx'

function RecordActions({ edit, remove }) {
  const { t } = useAdminCopy()
  return (
    <div className="work-row-actions">
      {edit && <Button variant="secondary" onClick={edit}>{t.edit}</Button>}
      {remove && <Button variant="secondary" className="work-remove" onClick={remove}>{t.remove}</Button>}
    </div>
  )
}

export function GalleryCatalog({ photos, access, edit, remove }) {
  const { t, name, numbers } = useAdminCopy()
  if (!photos.length) return <p className="ui-card work-empty">{t.galleryEmpty}</p>
  return (
    <div className="work-gallery-grid">
      {photos.map((photo) => (
        <article className="ui-card work-gallery-card" key={photo.id}>
          <img src={photo.cover} alt="" loading="lazy" />
          <div><h2>{name(photo)}</h2><p>{t.order} · {numbers.format(photo.position)}</p>
            <RecordActions edit={access.change ? () => edit(photo) : null} remove={access.delete ? () => remove(photo) : null} />
          </div>
        </article>
      ))}
    </div>
  )
}

export function HoursCatalog({ items, access, edit, remove }) {
  const { t, hourName } = useAdminCopy()
  const week = items.filter((item) => item.weekday !== null).sort((a, b) => a.weekday - b.weekday)
  const exceptions = items.filter((item) => item.date).sort((a, b) => a.date.localeCompare(b.date))
  return (
    <div className="work-hour-sections">
      {[
        [t.weeklyHours, week, t.weeklyEmpty],
        [t.specialDays, exceptions, t.specialEmpty],
      ].map(([title, rows, empty]) => (
        <section className="ui-card work-hours-card" key={title}>
          <h2>{title}</h2>
          {rows.length ? <ul>{rows.map((item) => (
            <li key={item.id}>
              <strong>{hourName(item)}</strong>
              <Status tone={item.is_closed ? 'closed' : 'active'}>{item.is_closed ? t.dayClosed : item.opens_at + '–' + item.closes_at}</Status>
              <RecordActions edit={access.change ? () => edit(item) : null} remove={access.delete ? () => remove(item) : null} />
            </li>
          ))}</ul> : <p>{empty}</p>}
        </section>
      ))}
    </div>
  )
}

export function HoursEditor({ record, items, csrf, close, saved }) {
  const { t, weekdays, errorText } = useAdminCopy()
  const [type, setType] = useState(record?.weekday != null ? 'weekly' : 'exception')
  const [day, setDay] = useState(record?.weekday ?? '')
  const [date, setDate] = useState(record?.date ?? '')
  const [isClosed, setClosed] = useState(record?.is_closed ?? false)
  const [opens, setOpens] = useState(record?.opens_at ?? '09:00')
  const [closes, setCloses] = useState(record?.closes_at ?? '23:00')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const usedDays = new Set(items.filter((item) => item.id !== record?.id).map((item) => item.weekday))

  async function submit(event) {
    event.preventDefault()
    setError('')
    if (!isClosed && closes <= opens) {
      setError('invalidHours')
      return
    }
    setBusy(true)
    try {
      saved(await adminRequest(record ? 'hours/' + record.id + '/' : 'hours/', {
        method: record ? 'PATCH' : 'POST', csrf,
        body: {
          weekday: type === 'weekly' ? Number(day) : null,
          date: type === 'exception' ? date : null,
          is_closed: isClosed, opens_at: isClosed ? null : opens, closes_at: isClosed ? null : closes,
        },
      }))
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <Modal className="work-dialog" aria-labelledby="hours-editor-title" onClose={close} onCancel={(event) => {
      if (busy) event.preventDefault()
    }}>
      <form onSubmit={submit}>
        <div className="work-dialog-head">
          <h2 id="hours-editor-title">{record ? t.editHours : t.hoursAdd}</h2>
          <Button variant="icon" onClick={close} aria-label={t.close} disabled={busy}>×</Button>
        </div>
        <fieldset className="work-dialog-body" disabled={busy}>
          <label>{t.scheduleType}<Select value={type} onChange={(event) => setType(event.target.value)}>
            <option value="exception">{t.specialDay}</option>
            <option value="weekly" disabled={weekdays.every((_, index) => usedDays.has(index))}>{t.weeklyHours}</option>
          </Select></label>
          {type === 'weekly' ? (
            <label>{t.weekday}<Select required value={day} onChange={(event) => setDay(event.target.value)}>
              <option value="">{t.choose}</option>
              {weekdays.map((name, index) => <option key={name} value={index} disabled={usedDays.has(index)}>{name}</option>)}
            </Select></label>
          ) : <label>{t.date}<input required type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>}
          <label>{t.status}<Select value={isClosed ? 'closed' : 'open'} onChange={(event) => setClosed(event.target.value === 'closed')}>
            <option value="open">{t.opened}</option><option value="closed">{t.dayClosed}</option>
          </Select></label>
          {!isClosed && <div className="work-fields">
            <label>{t.opens}<input required type="time" value={opens} onChange={(event) => setOpens(event.target.value)} /></label>
            <label>{t.closes}<input required type="time" value={closes} onChange={(event) => setCloses(event.target.value)} /></label>
          </div>}
          {error && <p className="work-error" role="alert">{errorText(error)}</p>}
        </fieldset>
        <div className="work-dialog-actions">
          <Button variant="secondary" disabled={busy} onClick={close}>{t.cancel}</Button>
          <Button type="submit" disabled={busy}>{busy ? t.saving : t.save}</Button>
        </div>
      </form>
    </Modal>
  )
}
