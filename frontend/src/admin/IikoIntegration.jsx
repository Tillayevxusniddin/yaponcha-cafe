import React, { useEffect, useState } from 'react'
import { Button, Modal, Select } from '../ui/components.jsx'
import { adminRequest } from './client'
import { useAdminCopy } from './i18n.jsx'

const statistics = [
  ['total_local', 'iikoTotalLocal'], ['total_iiko', 'iikoTotalRemote'], ['total_external', 'iikoTotalExternal'],
  ['approved', 'iikoApproved'], ['pending', 'iikoPending'],
  ['unmatched', 'iikoUnmatched'], ['price_mismatches', 'iikoPriceMismatches'],
]
const classifications = {
  exact: 'iikoExact', probable: 'iikoProbable', ambiguous: 'iikoAmbiguous',
  unmatched: 'iikoUnmatched', catalog_unavailable: 'iikoNoCatalog',
}
const reviewLabels = {
  mapping_changed: 'iikoMappingChanged', price_changed: 'iikoPriceChanged',
  catalog_changed: 'iikoCatalogChanged', missing: 'iikoMissing', revoked: 'iikoRevoked',
}
const statuses = {
  unmapped: 'iikoUnmapped', pending: 'iikoPending', confirmed: 'iikoApproved',
  missing: 'iikoExternalMissing', needs_review: 'iikoNeedsReview',
}
const availabilityLabels = {
  not_synced: 'iikoExternalNoSnapshot', listed: 'iikoListed', missing: 'iikoExternalMissing',
  hidden: 'iikoExternalHidden', zero_price: 'iikoZeroPrice', size_selection: 'iikoSizeSelection',
  modifier_review: 'iikoModifierReview', ambiguous: 'iikoAmbiguousOffer',
}
const confidenceLabels = { high: 'iikoHigh', medium: 'iikoMedium', low: 'iikoLow' }

function endpoint(path, organization, params = {}) {
  const query = new URLSearchParams(params)
  if (organization) query.set('organization', organization)
  return 'iiko/' + path + '/' + (query.size ? '?' + query : '')
}

function usePrice() {
  const { numbers } = useAdminCopy()
  const formatter = new Intl.NumberFormat(numbers.resolvedOptions().locale, { maximumFractionDigits: 4 })
  return (value) => value == null ? '—' : formatter.format(value) + ' UZS'
}

function CatalogLabel({ item }) {
  return <>{item.name}{item.article && <> · #{item.article}</>}{item.group_name && <> · {item.group_name}</>}</>
}

function ComparisonPrice({ product, item, offer = item?.external }) {
  const { t } = useAdminCopy()
  const price = usePrice()
  return (
    <dl className="work-iiko-prices">
      <div><dt>{t.iikoWebsitePrice}</dt><dd>{price(product.price)}</dd></div>
      <div><dt>{t.iikoBasePrice}</dt><dd>{price(offer?.base_price ?? item?.base_price)}</dd></div>
      <div><dt>{t.iikoExternalPrice}</dt><dd>{price(offer?.menu_price)}</dd></div>
      <div><dt>{t.iikoCommonPrice}</dt><dd>{offer?.price_conflict ? t.iikoPriceConflict : price(offer?.effective_price)}</dd></div>
      <div><dt>{t.iikoPriceDifference}</dt><dd>{price(offer?.price_difference ??
        (offer?.menu_price != null ? Number(offer.menu_price) - product.price : null))}</dd></div>
    </dl>
  )
}

function OfferDetails({ offer }) {
  const { t } = useAdminCopy()
  if (!offer) return null
  return <small>{offer.sku && <>SKU {offer.sku} · </>}{t[availabilityLabels[offer.availability]]}</small>
}

function sizeOptions(item) {
  if (!item) return []
  return item.external_default || item.external_sizes?.length ? item.external_sizes : item.sizes
}

function MappingEditor({ entry, record, organization, external, access, csrf, onClose, onSaved }) {
  const { t, name, errorText } = useAdminCopy()
  const [item, setItem] = useState(record?.catalog_item ? {
    ...record.catalog_item, external: record.external,
    external_sizes: record.external_sizes, external_default: record.external_default,
  } : null)
  const [variant, setVariant] = useState(record?.variant_key || 'default')
  const [size, setSize] = useState(record?.size_uuid || (record?.external_default ? '__default' : ''))
  const [source, setSource] = useState(external ? 'external-catalog' : 'catalog')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [catalog, setCatalog] = useState(null)
  const [catalogError, setCatalogError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (!access.catalog) return
    const abort = new AbortController()
    const timer = setTimeout(() => {
      setCatalogError(null)
      adminRequest(endpoint(source, organization, { q: query, page }), { signal: abort.signal })
        .then(setCatalog).catch((failure) => {
          if (!abort.signal.aborted) setCatalogError(failure)
        })
    }, 180)
    return () => { clearTimeout(timer); abort.abort() }
  }, [access.catalog, organization, page, query, source])

  function select(candidate) {
    setItem(candidate)
    const options = sizeOptions(candidate)
    setSize(candidate.external_default ? '__default' : options.length === 1 ? options[0].id : '')
  }

  async function submit(event) {
    event.preventDefault()
    if (!item) return
    setBusy(true)
    setError(null)
    const path = record ? 'mappings/' + record.id : 'mappings'
    try {
      await adminRequest(endpoint(path, organization), {
        method: record ? 'PATCH' : 'POST', csrf,
        body: { product: entry.product.id, product_uuid: item.product_uuid, variant_key: variant, size_uuid: size && size !== '__default' ? size : null },
      })
      onSaved()
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <Modal className="work-dialog" aria-labelledby="iiko-mapping-title" onClose={onClose}
      onCancel={(event) => { if (busy) event.preventDefault() }}>
      <form onSubmit={submit}>
        <div className="work-dialog-head">
          <div><h2 id="iiko-mapping-title">{record ? t.iikoEdit : t.iikoMap}</h2><p>{name(entry.product)}</p></div>
          <Button variant="icon" aria-label={t.close} onClick={onClose} disabled={busy}>×</Button>
        </div>
        <fieldset className="work-dialog-body" disabled={busy}>
          {entry.candidates.length > 0 && (
            <div className="work-iiko-choices">
              {entry.candidates.map((candidate) => (
                <Button key={candidate.product_uuid} variant="secondary" onClick={() => select(candidate)}>
                  <CatalogLabel item={candidate} />
                </Button>
              ))}
            </div>
          )}
          {access.catalog && (
            <>
              {external && <label>{t.iikoSource}
                <Select value={source} onChange={(event) => { setCatalog(null); setPage(1); setSource(event.target.value) }}>
                  <option value="external-catalog">{t.iikoExternalSource}</option>
                  <option value="catalog">{t.iikoNomenclature}</option>
                </Select>
              </label>}
              <label>{t.iikoCatalogSearch}<input type="search" value={query} onChange={(event) => {
                setQuery(event.target.value)
                setPage(1)
                setCatalog(null)
              }} /></label>
              {catalogError && <p role="alert" className="work-error">{errorText(catalogError)}</p>}
              {catalog && (
                <>
                  <label>{t.iikoCatalogItem}
                    <Select value={catalog.items.some((option) => option.product_uuid === item?.product_uuid) ? item.product_uuid : ''}
                      onChange={(event) => {
                        const candidate = catalog.items.find((option) => option.product_uuid === event.target.value)
                        if (candidate) select(candidate)
                      }}>
                      <option value="">{catalog.items.length ? t.iikoChoose : t.iikoNoResults}</option>
                      {catalog.items.map((candidate) => (
                        <option key={candidate.product_uuid} value={candidate.product_uuid}
                          disabled={!['DISH', 'GOODS'].includes(candidate.product_type)}>
                          {candidate.name} · #{candidate.article || '—'}{candidate.external?.sku ? ' · SKU ' + candidate.external.sku : ''}
                        </option>
                      ))}
                    </Select>
                  </label>
                  {catalog.total > 30 && (
                    <div className="work-iiko-choices">
                      <Button variant="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>{t.previous}</Button>
                      <Button variant="secondary" disabled={page * 30 >= catalog.total} onClick={() => setPage(page + 1)}>{t.next}</Button>
                    </div>
                  )}
                </>
              )}
            </>
          )}
          {item && <p><CatalogLabel item={item} /><br /><small>{item.product_uuid}</small><br /><OfferDetails offer={item.external} /></p>}
          <ComparisonPrice product={entry.product} item={item} />
          <label>{t.iikoVariant}
            <input value={variant} onChange={(event) => setVariant(event.target.value)} required maxLength="40"
              pattern="[a-z0-9]+(?:[\-_][a-z0-9]+)*" placeholder="default" />
          </label>
          {sizeOptions(item).length > 0 && (
            <label>{t.iikoSize}<Select required value={size} onChange={(event) => setSize(event.target.value)}>
              <option value="">{t.iikoChoose}</option>
              {item.external_default && <option value="__default">{t.iikoDefaultSize}</option>}
              {sizeOptions(item).map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </Select></label>
          )}
          {item?.requires_modifiers && <p>{t.iikoModifiers}</p>}
          {error && <p role="alert" className="work-error">{errorText(error)}</p>}
        </fieldset>
        <div className="work-dialog-actions">
          <Button variant="secondary" onClick={onClose} disabled={busy}>{t.cancel}</Button>
          <Button type="submit" disabled={busy || !item || (sizeOptions(item).length > 0 && !size)}>{busy ? t.loading : t.save}</Button>
        </div>
      </form>
    </Modal>
  )
}

function ProductComparison({ entry, access, busy, open, decide }) {
  const { t, name, lang } = useAdminCopy()
  const price = usePrice()
  const { product, mappings, candidates } = entry
  return (
    <article className="work-panel work-iiko-product">
      <div className="work-iiko-product-head">
        <div>
          <h2>{name(product)}</h2>
          <p>{name(product.subcategory || product.category)} · #{product.id}</p>
        </div>
        <div>
          <span className="work-iiko-tag">{t[classifications[entry.classification]]}</span>
          {entry.mapping_status && <span className="work-iiko-tag">{t[statuses[entry.mapping_status]]}</span>}
          {entry.variant_review && <span className="work-iiko-tag">{t.iikoVariantReview}</span>}
          {entry.missing_external && <span className="work-iiko-tag">{t.iikoExternalMissing}</span>}
          {entry.price_mismatch && <span className="work-iiko-tag">{t.iikoPriceMismatches}</span>}
        </div>
      </div>
      <p>{t.iikoWebsitePrice} <strong>{price(product.price)}</strong></p>
      {lang === 'uz' && entry.note_uz && <p className="work-iiko-note">{entry.note_uz}</p>}
      {candidates.length > 0 && (
        <ul className="work-iiko-list" aria-label={t.iikoCandidates}>
          {candidates.map((item) => (
            <li key={item.product_uuid}>
              <span><CatalogLabel item={item} /> <small>{t[confidenceLabels[item.confidence]]}</small><br /><OfferDetails offer={item.external} /></span>
              <ComparisonPrice product={product} item={item} />
            </li>
          ))}
        </ul>
      )}
      {mappings.length > 0 && (
        <ul className="work-iiko-list" aria-label={t.iikoMappings}>
          {mappings.map((mapping) => {
            const item = mapping.catalog_item
            const size = [...mapping.external_sizes, ...(item?.sizes || [])].find((option) => option.id === mapping.size_uuid)
            return (
              <li key={mapping.id}>
                <div>
                  <strong>{mapping.variant_key}</strong>{size && <> · {size.name}</>}
                  <br />{item ? <CatalogLabel item={item} /> : <small>{mapping.product_uuid}</small>}
                  <OfferDetails offer={mapping.external} />
                  <ComparisonPrice product={product} item={item} offer={mapping.external} />
                  <small>{product.iiko_uuid ? t.iikoAutoBound : t[statuses[mapping.mapping_status]]}
                    {(mapping.catalog_review_reason || mapping.review_reason) && ' · ' + t[reviewLabels[mapping.catalog_review_reason || mapping.review_reason]]}</small>
                </div>
                <div className="work-iiko-choices">
                  {access.change && !product.iiko_uuid && product.status !== 'archived' && <Button variant="secondary" disabled={busy} onClick={() => open(entry, mapping)}>{t.edit}</Button>}
                  {access.approve && !product.iiko_uuid && product.status !== 'archived' && mapping.external.can_confirm && mapping.mapping_status !== 'confirmed' && (
                    <Button variant="secondary" disabled={busy} onClick={() => decide(mapping, 'approve')}>{t.iikoApprove}</Button>
                  )}
                  {access.approve && !product.iiko_uuid && product.status !== 'archived' && mapping.is_approved && (
                    <Button variant="secondary" disabled={busy} onClick={() => decide(mapping, 'revoke')}>{t.iikoRevoke}</Button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
      {access.add && !product.iiko_uuid && product.status !== 'archived' && <Button variant="secondary" disabled={busy} onClick={() => open(entry)}>{t.iikoMap}</Button>}
    </article>
  )
}

function DraftImport({ categories, organization, csrf, onClose, onSaved }) {
  const { t, name, errorText } = useAdminCopy()
  const [data, setData] = useState(null)
  const [category, setCategory] = useState('')
  const [selected, setSelected] = useState({})
  const [query, setQuery] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const abort = new AbortController()
    adminRequest(endpoint('import-drafts', organization), { signal: abort.signal })
      .then(setData).catch((failure) => { if (!abort.signal.aborted) setError(failure) })
    return () => abort.abort()
  }, [organization])

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await adminRequest(endpoint('import-drafts', organization), {
        method: 'POST', csrf, body: {
          category: Number(category), external_snapshot_id: data.external_snapshot_id, offers: Object.values(selected),
        },
      })
      onSaved()
    } catch (failure) {
      setError(failure)
    } finally {
      setBusy(false)
    }
  }

  const items = data?.items.filter((item) => (item.name + ' ' + item.article).toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <Modal title={t.iikoImportDrafts} onClose={onClose}>
      <form onSubmit={submit} className="work-iiko-editor">
        <label>{t.category}<Select required value={category} onChange={(event) => setCategory(event.target.value)}>
          <option value="">—</option>
          {categories.map((item) => <option key={item.id} value={item.id}>{name(item)}</option>)}
        </Select></label>
        <input type="search" aria-label={t.iikoSearch} placeholder={t.iikoSearch} value={query}
          onChange={(event) => setQuery(event.target.value)} />
        {items?.length === 0 && <p>{t.iikoNoResults}</p>}
        <ul className="work-iiko-list">
          {items?.map(({ product_uuid, size_uuid, name: label, article, size_name }) => (
            <li key={product_uuid + ':' + size_uuid}><label>
              <input type="checkbox" checked={selected[product_uuid]?.size_uuid === size_uuid}
                onChange={(event) => setSelected((current) => {
                  const next = { ...current }
                  if (event.target.checked) next[product_uuid] = { product_uuid, size_uuid }
                  else delete next[product_uuid]
                  return next
                })} />
              {label} · #{article}{size_name && ' · ' + size_name}
            </label></li>
          ))}
        </ul>
        {error && <p role="alert">{errorText(error)}</p>}
        <Button type="submit" disabled={busy || !category || !Object.keys(selected).length}>{busy ? t.loading : t.save}</Button>
      </form>
    </Modal>
  )
}

export default function IikoIntegration({ access, csrf, categories, onImported }) {
  const { lang, t, errorText, numbers } = useAdminCopy()
  const [stats, setStats] = useState(null)
  const [entries, setEntries] = useState(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [revision, setRevision] = useState(0)
  const [editor, setEditor] = useState(null)
  const [importOpen, setImportOpen] = useState(false)
  const [bulk, setBulk] = useState({})
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const snapshot = stats?.snapshot
  const external = stats?.external_snapshot
  const org = snapshot?.organization_id || external?.organization_id

  useEffect(() => {
    const abort = new AbortController()
    adminRequest(endpoint('statistics'), { signal: abort.signal }).then(setStats).catch((failure) => {
      if (!abort.signal.aborted) setError(failure)
    })
    return () => abort.abort()
  }, [revision])

  useEffect(() => {
    const abort = new AbortController()
    const path = filter === 'price' && !query ? 'price-mismatches' : 'candidates'
    const timer = setTimeout(() => {
      adminRequest(endpoint(path, org, { q: query.trim() }), { signal: abort.signal })
        .then((data) => setEntries(Array.isArray(data) ? data : data.results)).catch((failure) => {
          if (!abort.signal.aborted) setError(failure)
        })
    }, 180)
    return () => { clearTimeout(timer); abort.abort() }
  }, [org, query, revision, filter])

  function refresh(message) {
    setNotice(message)
    setRevision((value) => value + 1)
  }

  async function mutate(path, body) {
    setBusy(true)
    setError(null)
    setNotice('')
    try {
      await adminRequest(endpoint(path, org), { method: 'POST', body, csrf })
      setBulk({})
      refresh('saved')
    } catch (failure) {
      setError(failure)
      if (failure.translationKey === 'iikoConflict') setRevision((value) => value + 1)
    } finally {
      setBusy(false)
    }
  }

  const visible = entries?.filter((entry) => {
    if (!filter) return true
    if (filter === 'price') return entry.price_mismatch
    if (filter === 'unmapped') return !entry.mappings.length
    if (filter === 'externalMissing') return entry.missing_external
    if (filter === 'confirmed') return entry.mappings.some((mapping) => mapping.mapping_status === 'confirmed')
    if (filter === 'pending') return entry.mappings.some((mapping) => mapping.mapping_status !== 'confirmed')
    return entry.classification === filter && (filter !== 'unmatched' || !entry.mappings.length)
  })
  const editAccess = snapshot || external ? access : { ...access, add: false }
  const formatSync = (value) => value ? new Intl.DateTimeFormat(lang, {
    dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Tashkent',
  }).format(new Date(value)) : '—'
  return (
    <section className="work-iiko" aria-label={t.iiko}>
      <div className="work-filters work-panel">
        <div>
          <p>{t.iikoLastSync} <strong>{formatSync(snapshot?.synchronized_at)}</strong></p>
          <p>{t.iikoExternalLastSync} <strong>{formatSync(external?.synchronized_at)}</strong>
            {stats && (!stats.catalog_fresh || !stats.external_fresh) && <span className="work-iiko-tag">{t.iikoStale}</span>}
            {external && (' · ' + external.name + ' #' + external.menu_id)}</p>
        </div>
        {access.sync && <div className="work-iiko-choices">
          <Button variant="secondary" disabled={busy} onClick={() => mutate('synchronize')}>{t.iikoSync}</Button>
          <Button disabled={busy} onClick={() => mutate('synchronize-external')}>{busy ? t.loading : t.iikoExternalSync}</Button>
        </div>}
      </div>
      {access.import_drafts && stats?.external_fresh && categories.length > 0 &&
        <Button variant="secondary" onClick={() => setImportOpen(true)}>{t.iikoImportDrafts}</Button>}
      {access.add && Object.keys(bulk).length > 0 &&
        <Button disabled={busy || !snapshot || !external} onClick={() => mutate('bulk-drafts', {
          snapshot_id: snapshot.id, external_snapshot_id: external.id, mappings: Object.values(bulk),
        })}>{t.iikoBulkDrafts} ({Object.keys(bulk).length})</Button>}
      {error && <p role="alert" className="work-error">{errorText(error)}</p>}
      {notice && <p role="status" className="work-success">{t[notice]}</p>}
      {stats && (
        <dl className="work-iiko-stats">
          {statistics.map(([key, label]) => <div className="work-panel" key={key}>
            <dt>{t[label]}</dt><dd>{numbers.format(stats[key])}</dd>
          </div>)}
        </dl>
      )}
      {stats && !snapshot && !external && <p className="work-empty work-panel">{t.iikoNoCatalog}</p>}
      <div className="work-filters work-panel">
        <input type="search" aria-label={t.iikoSearch} placeholder={t.iikoSearch} value={query}
          onChange={(event) => { setQuery(event.target.value); setEntries(null) }} />
        <Select aria-label={t.iikoFilter} value={filter} onChange={(event) => setFilter(event.target.value)}>
          <option value="">{t.iikoAll}</option>
          {['exact', 'probable', 'ambiguous', 'unmatched'].map((value) =>
            <option key={value} value={value}>{t[classifications[value]]}</option>)}
          <option value="confirmed">{t.iikoApproved}</option>
          <option value="pending">{t.iikoUnconfirmed}</option>
          <option value="price">{t.iikoPriceMismatches}</option>
          <option value="unmapped">{t.iikoUnmapped}</option>
          <option value="externalMissing">{t.iikoExternalMissing}</option>
        </Select>
      </div>
      {!visible && !error && <p role="status" className="work-empty work-panel">{t.loading}</p>}
      {visible?.length === 0 && <p className="work-empty work-panel">{t.iikoNoResults}</p>}
      {visible?.map((entry) => (
        <React.Fragment key={entry.product.id}>
        {access.add && stats?.catalog_fresh && stats?.external_fresh && entry.classification === 'exact'
          && !entry.product.iiko_uuid && entry.product.status !== 'archived' && !entry.variant_review && !entry.mappings.length && entry.candidates[0]?.external.availability === 'listed' &&
          <label><input type="checkbox" checked={Boolean(bulk[entry.product.id])}
            onChange={(event) => setBulk((current) => {
              const next = { ...current }
              if (event.target.checked) next[entry.product.id] = {
                product: entry.product.id, product_uuid: entry.candidates[0].product_uuid,
              }
              else delete next[entry.product.id]
              return next
            })} /> {t.iikoBulkDrafts} · {entry.product.name_uz}</label>}
        <ProductComparison entry={entry} access={editAccess} busy={busy}
          open={(selected, record) => setEditor({ entry: selected, record })}
          decide={(mapping, decision) => mutate('mappings/' + mapping.id + '/' + decision,
            decision === 'approve' ? { snapshot_id: snapshot?.id ?? null, external_snapshot_id: external?.id ?? null, updated_at: mapping.updated_at } : undefined)} />
        </React.Fragment>
      ))}
      {importOpen && <DraftImport categories={categories} organization={org} csrf={csrf}
        onClose={() => setImportOpen(false)} onSaved={() => { setImportOpen(false); refresh('saved'); onImported() }} />}
      {editor && <MappingEditor {...editor} organization={org} external={external} access={access} csrf={csrf}
        onClose={() => setEditor(null)} onSaved={() => { setEditor(null); refresh('saved') }} />}
    </section>
  )
}
