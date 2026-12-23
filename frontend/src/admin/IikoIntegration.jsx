import React, { useEffect, useState } from 'react'
import { Button, Modal, Status } from '../ui/components.jsx'
import { adminRequest } from './client'
import { useAdminCopy } from './i18n.jsx'

const metrics = [
  ['imported_products', 'storefrontImported'], ['categories', 'categories'],
  ['variants', 'storefrontVariants'], ['listed_products', 'storefrontListed'],
  ['unavailable_products', 'iikoUnavailable'], ['prepared_public', 'storefrontPrepared'],
]
const syncLabels = {
  started: 'storefrontSyncStarted', success: 'storefrontSyncSuccess',
  failed: 'iikoSyncFailed', rate_limited: 'storefrontSyncRateLimited',
}

export default function IikoIntegration({ access, csrf, onCatalogChanged }) {
  const { lang, t, numbers, errorText } = useAdminCopy()
  const [state, setState] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const formatter = new Intl.DateTimeFormat(lang, {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Tashkent',
  })
  const date = (value) => value ? formatter.format(new Date(value)) : '—'

  useEffect(() => {
    const abort = new AbortController()
    adminRequest('iiko/storefront/', { signal: abort.signal }).then(setState).catch((failure) => {
      if (!abort.signal.aborted) setError(failure)
    })
    return () => abort.abort()
  }, [attempt])

  async function changeCatalog(publish) {
    setBusy(true)
    setError(null)
    try {
      const result = await adminRequest(publish ? 'iiko/publish-storefront/' : 'iiko/sync-storefront/', {
        method: 'POST', csrf,
        body: publish ? { confirm: 'publish', expected_products: state.external_products } : {},
      })
      setState(result)
      setConfirm(false)
      if (publish) {
        window.location.reload()
        return
      }
      onCatalogChanged()
    } catch (failure) {
      setError(publish && failure.translationKey === 'iikoConflict' ? 'storefrontSwitchBlocked' : failure)
      setAttempt((value) => value + 1)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="work-iiko" aria-label={t.iiko}>
      {error && !confirm && <p role="alert" className="work-error">{errorText(error)}</p>}
      {!state && (error
        ? <Button variant="secondary" onClick={() => { setError(null); setAttempt(attempt + 1) }}>{t.retry}</Button>
        : <p role="status">{t.loading}</p>)}
      {state && <>
        <div className="work-panel work-filters">
          <div>
            <p><strong>{t.storefrontExternal}</strong>{state.external_snapshot && ' · ' +
              state.external_snapshot.name + ' #' + state.external_snapshot.menu_id}</p>
            <p>{t.iikoExternalLastSync} · {date(state.external_snapshot?.synchronized_at)}</p>
            <p>{t.storefrontNomenclatureSync} · {date(state.snapshot?.synchronized_at)}</p>
            <p>{t.storefrontLastAttempt} · {date(state.last_attempt_at)} · {t[syncLabels[state.sync_result]] || '—'}</p>
            {state.retry_at && <p>{t.storefrontRetryAt} · {date(state.retry_at)}</p>}
            {(!state.catalog_fresh || !state.external_fresh) && <Status>{t.iikoStale}</Status>}
          </div>
          {access.sync && <Button disabled={busy} onClick={() => changeCatalog(false)}>{busy && !confirm ? t.loading : t.iikoSync}</Button>}
        </div>
        <dl className="work-iiko-stats">
          {metrics.map(([key, label]) => <div key={key} className="work-panel">
            <dt>{t[label]}</dt><dd>{numbers.format(state[key])}</dd>
          </div>)}
        </dl>
        <p className="work-iiko-note">{t.storefrontAvailabilityNote}</p>
        <div className="work-panel work-filters">
          <div>
            <p>{t.storefrontPublicSource} · <strong>{t[state.public_source === 'iiko' ? 'storefrontExternal' : 'storefrontLegacy']}</strong></p>
            {state.public_source === 'legacy' && <p>{t.storefrontSwitchHelp}</p>}
          </div>
          {state.can_publish && <Button variant="secondary" disabled={busy || !state.prepared_public
            || !state.catalog_fresh || !state.external_fresh} onClick={() => { setError(null); setConfirm(true) }}>
            {t.storefrontSwitch}
          </Button>}
        </div>
      </>}
      {confirm && <Modal className="work-dialog work-small" aria-labelledby="storefront-switch-title"
        onClose={() => setConfirm(false)} onCancel={(event) => { if (busy) event.preventDefault() }}>
        <div className="work-dialog-head"><h2 id="storefront-switch-title">{t.storefrontSwitch}</h2></div>
        <div className="work-dialog-body">
          <p>{t.storefrontSwitchConfirm}</p>
          {error && <p role="alert" className="work-error">{errorText(error)}</p>}
        </div>
        <div className="work-dialog-actions">
          <Button variant="secondary" autoFocus disabled={busy} onClick={() => setConfirm(false)}>{t.cancel}</Button>
          <Button disabled={busy} onClick={() => changeCatalog(true)}>{busy ? t.loading : t.storefrontSwitch}</Button>
        </div>
      </Modal>}
    </section>
  )
}
