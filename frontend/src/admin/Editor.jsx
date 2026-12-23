import React, { useEffect, useState } from 'react'
import { Button, Select, Modal } from '../ui/components.jsx'
import { adminRequest } from './client'
import { languages } from '../i18n.jsx'
import { interpolate, useAdminCopy } from './i18n.jsx'

export function Editor({ resource, record, data, csrf, close, saved }) {
  const { lang, t, name: entryName, errorText, numbers } = useAdminCopy()
  const product = resource === 'products'
  const subcategory = resource === 'subcategories'
  const gallery = resource === 'gallery'
  const withCover = gallery || product
  const sourceManaged = Boolean(record?.iiko_uuid)
  const [fields, setFields] = useState(() => ({ position: 0, status: 'draft', ...record, cover: undefined }))
  const [language, setLanguage] = useState(lang)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!file) return
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  function assign(field, value) {
    setFields((current) => ({ ...current, [field]: value, ...(field === 'category' && product ? { subcategory: null } : {}) }))
  }

  function isTranslated(key) {
    return Boolean(fields['name_' + key]?.trim() && (!product || fields['description_' + key]?.trim()))
  }

  async function submit(event) {
    event.preventDefault()
    const missing = Object.keys(languages).find((key) => !isTranslated(key))
    const incompleteDraft = product && (sourceManaged || fields.iiko_managed) && fields.status === 'draft'
    if (missing && !incompleteDraft) {
      setLanguage(missing)
      setError({ fieldsLanguage: missing })
      return
    }
    const payload = { position: Number(fields.position) }
    for (const key of Object.keys(languages)) {
      const label = fields['name_' + key]?.trim()
      const description = fields['description_' + key]?.trim()
      if (label || (sourceManaged && incompleteDraft)) payload['name_' + key] = label || ''
      if (product && (description || (sourceManaged && incompleteDraft))) payload['description_' + key] = description || ''
    }
    if ((subcategory || product) && !sourceManaged) payload.category = Number(fields.category)
    let body = payload
    if (withCover) {
      body = new FormData()
      const values = product ? { ...payload, ...(!sourceManaged && { subcategory: fields.subcategory || '' }), ...(!fields.iiko_managed && { price: fields.price }), status: fields.status } : payload
      Object.entries(values).forEach(([key, value]) => body.set(key, value))
      if (file) body.set('cover', file)
    }
    setBusy(true)
    setError('')
    try {
      const item = await adminRequest(record ? resource + '/' + record.id + '/' : resource + '/', {
        method: record ? 'PATCH' : 'POST', body, csrf,
      })
      saved(item)
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  const name = 'name_' + language
  const description = 'description_' + language
  const cover = (file && preview) || record?.cover

  return (
    <Modal className="work-dialog" onClose={close} aria-labelledby="editor-title" onCancel={(event) => {
      if (busy) event.preventDefault()
    }}>
      <form onSubmit={submit}>
        <div className="work-dialog-head">
          <div>
            <h2 id="editor-title">{record ? t.edit : t[resource + 'Add']}</h2>
            {record && <p>{entryName(record)}</p>}
          </div>
          <Button variant="icon" className="work-icon" aria-label={t.close} onClick={close} disabled={busy}>×</Button>
        </div>
        <fieldset className="work-dialog-body" disabled={busy}>
          {error && <p className="work-error" role="alert">{error.fieldsLanguage ? interpolate(t.translationMissing, { language: languages[error.fieldsLanguage] }) : errorText(error)}</p>}
          <div className="work-form-section">
            <h3>{t.translations}</h3>
            <div className="work-languages" aria-label={t.translationLanguage}>
              {Object.entries(languages).map(([key, label]) => (
                <button type="button" key={key} aria-pressed={key === language} onClick={() => setLanguage(key)}>
                  {label}{isTranslated(key) && <span className="work-language-check" aria-label={t.translationDone}>✓</span>}
                </button>
              ))}
            </div>
            <label>{gallery ? t.caption : t.name}<input lang={language} value={fields[name] ?? ''} maxLength={160} onChange={(event) => assign(name, event.target.value)} /></label>
            {product && <label>{t.description}<textarea lang={language} rows={3} value={fields[description] ?? ''} onChange={(event) => assign(description, event.target.value)} /></label>}
          </div>
          <div className="work-form-section">
            <h3>{gallery ? t.photoSettings : t.menuSettings}</h3>
            <div className="work-fields">
              {(product || subcategory) && !sourceManaged && (
                <label>{t.category}<Select required value={fields.category ?? ''} onChange={(event) => assign('category', event.target.value)}>
                  <option value="">{t.choose}</option>
                  {data.categories.filter((item) => !item.iiko_uuid || item.id === record?.category)
                    .map((item) => <option key={item.id} value={item.id}>{entryName(item)}</option>)}
                </Select></label>
              )}
              {sourceManaged && <div className="work-source-info">
                <strong>{t.storefrontOriginalName}</strong>
                <span>{fields.iiko_name || '—'}</span>
                <small>{fields.iiko_uuid}</small>
              </div>}
              {product && (
                <>
                  {!sourceManaged && <label>{t.subcategory}<Select disabled={!fields.category} value={fields.subcategory ?? ''} onChange={(event) => assign('subcategory', event.target.value)}>
                    <option value="">{t.noSubcategory}</option>
                    {data.subcategories.filter((item) => item.category === Number(fields.category)).map((item) => (
                      <option key={item.id} value={item.id}>{entryName(item)}</option>
                    ))}
                  </Select></label>}
                  {sourceManaged ? (
                    <div className="work-source-info">
                      <strong>{t.iikoExternalPrice} · {t.storefrontVariants}</strong>
                      {!fields.iiko_available && <p>{t.iikoUnavailable}</p>}
                      <ul className="work-iiko-list">{fields.iiko_offers.map((offer) => (
                        <li key={offer.menu_item_size_id}>#{offer.article} · {offer.sku} · {offer.category}
                          {offer.size_name && ' · ' + offer.size_name} · {offer.price == null ? '—' : numbers.format(offer.price) + ' UZS'}
                          {offer.hidden && ' · ' + t.iikoExternalHidden}
                          {offer.modifier_groups?.length > 0 && ' · ' + t.iikoModifiers}</li>
                      ))}</ul>
                    </div>
                  ) : fields.iiko_managed
                    ? <p>{t.iikoPriceManaged}</p>
                    : <label>{t.price} ({t.currency})<input required type="number" min={0} step={1} value={fields.price ?? ''} onChange={(event) => assign('price', event.target.value)} /></label>}
                  <label>{sourceManaged ? t.storefrontVisibility : t.status}<Select value={fields.status} onChange={(event) => assign('status', event.target.value)}>
                    <option value="draft">{t.draft}</option><option value="public" disabled={sourceManaged && !fields.iiko_available}>{t[sourceManaged ? 'storefrontVisible' : 'public']}</option>
                  </Select></label>
                </>
              )}
              <label>{t.order}<input required type="number" min={0} step={1} value={fields.position} onChange={(event) => assign('position', event.target.value)} /></label>
            </div>
            {withCover && (
              <div className="work-upload">
                {cover ? <img src={cover} alt="" /> : <span aria-hidden="true">▧</span>}
                <label>
                  {gallery ? t.galleryPhoto : t.productPhoto}
                  <span className="work-file">
                    <span className="work-file-action">{record ? t.replacePhoto : t.choosePhoto}</span>
                    {file && <span className="work-file-name">{file.name}</span>}
                    <input type="file" accept="image/*" required={!record || (product && !sourceManaged && fields.status === 'public' && !record.cover)} onChange={(event) => setFile(event.target.files[0] || null)} />
                  </span>
                </label>
              </div>
            )}
          </div>
        </fieldset>
        <div className="work-dialog-actions">
          <Button variant="secondary" onClick={close} disabled={busy}>{t.cancel}</Button>
          <Button type="submit" disabled={busy}>{busy ? t.saving : t.save}</Button>
        </div>
      </form>
    </Modal>
  )
}

export function DeleteDialog({ name, close, remove }) {
  const { t, errorText } = useAdminCopy()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function confirm() {
    setBusy(true)
    try {
      await remove()
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <Modal className="work-dialog work-small" onClose={close} aria-labelledby="delete-title" onCancel={(event) => {
      if (busy) event.preventDefault()
    }}>
      <div className="work-dialog-head"><h2 id="delete-title">{t.remove}</h2></div>
      <div className="work-dialog-body">
        <p>{interpolate(t.confirmDelete, { name })}</p>
        {error && <p className="work-error" role="alert">{errorText(error)}</p>}
      </div>
      <div className="work-dialog-actions">
        <Button variant="secondary" onClick={close} disabled={busy}>{t.cancel}</Button>
        <Button variant="danger" onClick={confirm} disabled={busy}>{busy ? t.removing : t.remove}</Button>
      </div>
    </Modal>
  )
}
