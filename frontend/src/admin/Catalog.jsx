import React, { useState } from 'react'
import { Button, Select, Status } from '../ui/components.jsx'
import { resources } from './client'
import { interpolate, useAdminCopy } from './i18n.jsx'

const pageSize = 10
const defaultSort = { key: 'position', direction: 1 }

function searchText(value) {
  return String(value ?? '').normalize('NFKC').replace(/[‘’ʻʼ`´]/g, "'").trim().toLowerCase()
}

export function Summary({ resource, data, permissions, status, setStatus, source }) {
  const { t, numbers } = useAdminCopy()
  const items = data[resource]
  const published = data.products.filter((item) => item.status === 'public').length
  const parentIds = new Set(items.map((item) => item.category))
  const metrics = {
    products: [
      [t.productTotal, items.length, 'all', '▤'],
      [t[source === 'iiko' ? 'storefrontVisible' : 'publicTotal'], published, 'public', '●'],
      [t.draft, items.filter((item) => item.status === 'draft').length, 'draft', '◷'],
      [t.archived, items.filter((item) => item.status === 'archived').length, 'archived', '–'],
    ],
    categories: [
      [t.categoryTotal, items.length, 'all', '◫'],
      ...(permissions.subcategories.view ? [[t.relatedSubcategories, data.subcategories.length, 'public', '☷']] : []),
      ...(permissions.products.view ? [[t.relatedProducts, data.products.length, 'draft', '▤']] : []),
    ],
    subcategories: [
      [t.subCategoryTotal, items.length, 'all', '☷'],
      ...(permissions.categories.view ? [[t.relatedCategories, parentIds.size, 'public', '◫']] : []),
      ...(permissions.products.view ? [[t.relatedProducts, data.products.filter((item) => item.subcategory).length, 'draft', '▤']] : []),
    ],
  }

  return (
    <div className="work-summary">
      {metrics[resource].map(([label, count, key, icon]) => {
        const interactive = resource === 'products'
        const Card = interactive ? 'button' : 'div'
        return (
          <Card
            key={key}
            className={'ui-card work-summary-card summary-' + key}
            {...(interactive ? { type: 'button', 'aria-pressed': status === key, onClick: () => setStatus(key) } : {})}
          >
            <span className="work-summary-icon" aria-hidden="true">{icon}</span>
            <span className="work-summary-copy"><span className="work-summary-title">{label}</span><strong>{numbers.format(count)}</strong></span>
          </Card>
        )
      })}
    </div>
  )
}

function Filters({ query, setQuery, category, setCategory, status, setStatus, categories, product, sort, selectSort, clear, canClear, source, setSource, refresh, refreshing }) {
  const { t, name } = useAdminCopy()
  return (
    <div className="work-filters">
      <label className="work-search"><span className="work-search-icon" aria-hidden="true" />
        <input type="search" placeholder={t.searchName} aria-label={t.searchName} value={query} onChange={(event) => setQuery(event.target.value)} />
      </label>
      <div className="work-filter-options">
        {setSource && <Select aria-label={t.storefrontSource} value={source} onChange={(event) => setSource(event.target.value)}>
          <option value="iiko">{t.storefrontExternal}</option>
          <option value="legacy">{t.storefrontLegacy}</option>
        </Select>}
        {categories && (
          <Select aria-label={t.filterCategory} value={category} onChange={(event) => setCategory(event.target.value)}>
            <option value="all">{t.allCategories}</option>
            {categories.map((item) => <option key={item.id} value={item.id}>{name(item)}</option>)}
          </Select>
        )}
        {product && (
          <Select aria-label={t.filterStatus} value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="all">{t.allStatuses}</option><option value="public">{t[source === 'iiko' ? 'storefrontVisible' : 'public']}</option><option value="draft">{t.draft}</option><option value="archived">{t.archived}</option>
          </Select>
        )}
        <Select className="work-mobile-sort" aria-label={t.sort} value={sort.key + ':' + sort.direction} onChange={(event) => selectSort(event.target.value)}>
          <option value="position:1">{t.sortPosition}</option>
          {!product && <option value="position:-1">{t.sortPositionReverse}</option>}
          <option value="name:1">{t.sortName}</option>
          <option value="name:-1">{t.sortNameReverse}</option>
          {product && <><option value="price:1">{t.sortPrice}</option><option value="price:-1">{t.sortPriceReverse}</option></>}
        </Select>
        {canClear && <Button variant="secondary" onClick={clear}>{t.clear}</Button>}
        <Button variant="secondary" onClick={refresh} disabled={refreshing}>{refreshing ? t.loading : t.refreshCatalog}</Button>
      </div>
    </div>
  )
}

function CatalogTable({ rows, resource, sort, onSort, data, access, canEditRelations, edit, changeStatus, remove, updating }) {
  const { lang, t, name, numbers } = useAdminCopy()
  const secondary = lang === 'uz' ? 'en' : 'uz'
  const product = resource === 'products'
  const categoryNames = new Map(data.categories.map((item) => [item.id, name(item)]))
  const subcategoryNames = new Map(data.subcategories.map((item) => [item.id, name(item)]))

  function sortable(label, key) {
    const active = sort.key === key
    return (
      <th scope="col" aria-sort={active ? (sort.direction === 1 ? 'ascending' : 'descending') : undefined}>
        <span className="work-mobile-column">{label}</span>
        <button className="work-sort" type="button" onClick={() => onSort(key)}>
          {label} <span aria-hidden="true">{active ? (sort.direction === 1 ? '↑' : '↓') : '↕'}</span>
        </button>
      </th>
    )
  }

  return (
    <table className="work-table" aria-label={t[resource]} role="table">
      <thead role="rowgroup"><tr role="row">
        {sortable(t.name, 'name')}
        {resource !== 'categories' && <th scope="col">{t.category}</th>}
        {product ? <>{sortable(rows[0].iiko_uuid ? t.iikoExternalPrice : t.price, 'price')}<th scope="col">{t.status}</th></> : sortable(t.order, 'position')}
        <th scope="col">{t.actions}</th>
      </tr></thead>
      <tbody role="rowgroup">
        {rows.map((item) => (
          <tr key={item.id} role="row">
            <td className="work-name-cell" role="cell">
              <span className="work-item">
                {product ? (item.cover ? <img src={item.cover} alt="" loading="lazy" /> : <span className="work-entry-icon" aria-hidden="true">{resources[resource]}</span>) : <span className="work-entry-icon" aria-hidden="true">{resources[resource]}</span>}
                <span><strong>{name(item)}</strong>
                  {item.iiko_name && item.iiko_name !== name(item) && <small>{item.iiko_name}</small>}
                  {!item.iiko_name && item['name_' + secondary] !== name(item) && <small lang={secondary}>{item['name_' + secondary]}</small>}
                </span>
              </span>
            </td>
            {resource !== 'categories' && <td role="cell" data-label={t.category}>
              <span>{categoryNames.get(item.category) || '—'}{subcategoryNames.has(item.subcategory) && <small>{subcategoryNames.get(item.subcategory)}</small>}</span>
            </td>}
            {product ? (
              <>
                <td className="work-price" role="cell" data-label={item.iiko_uuid ? t.iikoExternalPrice : t.price}>{item.iiko_uuid ? (
                  <span>{iikoPriceLabel(item, numbers, t.currency)}</span>
                ) : item.iiko_managed ? <small>{t.iiko}</small> : <span>{numbers.format(item.price)} <small>{t.currency}</small></span>}</td>
                <td role="cell" data-label={t.status}><Status className={'state-' + item.status} tone={item.status === 'public' ? 'active' : 'draft'}>{t[item.iiko_uuid && item.status === 'public' ? 'storefrontVisible' : item.status]}</Status>{item.iiko_uuid && !item.iiko_available && <small>{t.iikoUnavailable}</small>}</td>
              </>
            ) : <td role="cell" data-label={t.order}><span className="work-order">{numbers.format(item.position)}</span></td>}
            <td className="work-actions-cell" role="cell"><div className="work-row-actions">
              {access.change && (canEditRelations || item.iiko_uuid) && item.status !== 'archived' && <button type="button" className="work-text" onClick={() => edit(item)}>{t.edit}</button>}
              {product && access.change && item.status !== 'archived' && <button type="button" className="work-text" disabled={updating !== null || (item.iiko_uuid && !item.iiko_available && item.status !== 'public')} onClick={() => changeStatus(item)}>{updating === item.id ? t.saving : item.status === 'public' ? t.hide : t[item.iiko_uuid ? 'storefrontShow' : 'publish']}</button>}
              {access.delete && !item.iiko_managed && !item.iiko_uuid && !item.iiko_scope && item.status !== 'archived' && <button type="button" className="work-text work-remove" onClick={() => remove(item)}>{t.remove}</button>}
            </div></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function listedPrices(item) {
  return (item.iiko_offers || []).filter((offer) => !offer.hidden && offer.price != null).map((offer) => Number(offer.price))
}

function iikoPriceLabel(item, numbers, currency) {
  const prices = item.iiko_available ? listedPrices(item) : []
  if (!prices.length) return '—'
  const low = Math.min(...prices)
  const high = Math.max(...prices)
  return (low === high ? numbers.format(low) : numbers.format(low) + '–' + numbers.format(high)) + ' ' + currency
}

export default function Catalog({ resource, data, permissions, access, legacyArchived, canEditRelations, edit, changeStatus, remove, updating, refresh, refreshing }) {
  const { t, name, numbers, collator } = useAdminCopy()
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('all')
  const [status, setStatus] = useState('all')
  const [sort, setSort] = useState(defaultSort)
  const [page, setPage] = useState(1)
  const [source, setSource] = useState(() => legacyArchived || data[resource].some((item) => item.iiko_uuid) ? 'iiko' : 'legacy')
  const product = resource === 'products'
  const inSource = (item) => Boolean(item.iiko_uuid) === (source === 'iiko')
  const categories = data.categories.filter(inSource)
  const scoped = {
    products: data.products.filter(inSource),
    categories,
    subcategories: resource === 'subcategories' ? data.subcategories
      : data.subcategories.filter((item) => categories.some(({ id }) => id === item.category)),
  }
  const matcher = searchText(query)
  const selectedCategory = category === 'all' ? null : categories.find(({ id }) => id === Number(category))
  const activeCategory = selectedCategory ? category : 'all'
  const activeFilters = [
    matcher ? `${t.searchName} — ${query.trim()}` : '',
    selectedCategory ? `${t.category} — ${name(selectedCategory)}` : '',
    product && status !== 'all' ? `${t.status} — ${t[status === 'public' && source === 'iiko' ? 'storefrontVisible' : status]}` : '',
  ].filter(Boolean)
  const sortValue = (item) => sort.key === 'name' ? name(item)
    : sort.key === 'price' && item.iiko_uuid ? Math.min(...listedPrices(item), Number.MAX_SAFE_INTEGER) : item[sort.key]
  const rows = scoped[resource].filter((item) => (
    (!matcher || [item.name_uz, item.name_ru, item.name_en, item.name_ja, item.iiko_name, item.iiko_uuid]
      .some((value) => searchText(value).includes(matcher))
      || item.iiko_offers?.some((offer) => [offer.article, offer.sku].some((value) => searchText(value).includes(matcher))))
    && (!product || status === 'all' || item.status === status)
    && (resource === 'categories' || activeCategory === 'all' || item.category === Number(activeCategory))
  )).sort((left, right) => (
    ((sort.key === 'name' ? collator.compare(sortValue(left), sortValue(right)) : sortValue(left) - sortValue(right)) * sort.direction) || left.id - right.id
  ))
  const pages = Math.max(1, Math.ceil(rows.length / pageSize))
  const activePage = Math.min(page, pages)
  const start = (activePage - 1) * pageSize
  const end = Math.min(start + pageSize, rows.length)

  function updateStatus(value) {
    setStatus(value)
    setPage(1)
  }

  function onSort(key) {
    setSort(({ key: previous, direction }) => ({ key, direction: previous === key ? -direction : 1 }))
    setPage(1)
  }

  function clear() {
    setQuery('')
    setCategory('all')
    setSort(defaultSort)
    updateStatus('all')
  }

  return (
    <>
      <section aria-label={t.catalogTotals}>
        <p className="work-filter-caption">{t.catalogTotals}</p>
        <Summary resource={resource} data={scoped} permissions={permissions} status={status} setStatus={updateStatus} source={source} />
      </section>
      <div className="ui-card work-panel">
        <Filters
          query={query} setQuery={(value) => { setQuery(value); setPage(1) }}
          category={activeCategory} setCategory={(value) => { setCategory(value); setPage(1) }}
          status={status} setStatus={updateStatus} product={product} clear={clear}
          canClear={Boolean(query || category !== 'all' || status !== 'all' || sort.key !== defaultSort.key || sort.direction !== defaultSort.direction)}
          refresh={refresh} refreshing={refreshing}
          sort={sort} selectSort={(value) => {
            const [key, direction] = value.split(':')
            setSort({ key, direction: Number(direction) })
            setPage(1)
          }}
          source={source} setSource={legacyArchived || resource === 'subcategories' ? null : (value) => { setSource(value); clear() }}
          categories={resource !== 'categories' && permissions.categories.view ? categories : null}
        />
        <div className="work-filter-feedback" role="status">
          <strong>{interpolate(t.catalogResults, { total: numbers.format(rows.length) })}</strong>
          {activeFilters.length > 0 && <span>{activeFilters.join(' · ')}</span>}
        </div>
        {rows.length === 0 ? (
          <div className="work-empty">
            <span className="work-empty-icon" aria-hidden="true">{resources[resource]}</span>
            <p>{scoped[resource].length ? t.noMatching : t.noEntries}</p>
            {scoped[resource].length > 0 && <Button variant="secondary" onClick={clear}>{t.clearFilters}</Button>}
          </div>
        ) : (
          <>
            <CatalogTable rows={rows.slice(start, end)} resource={resource} sort={sort} onSort={onSort} data={data}
              access={access} canEditRelations={canEditRelations} edit={edit} remove={remove} changeStatus={changeStatus} updating={updating} />
            <div className="work-pagination">
              <span role="status">{interpolate(t.pageRange, { total: numbers.format(rows.length), start: numbers.format(start + 1), end: numbers.format(end) })}</span>
              {pages > 1 && <nav aria-label={t.tablePages}>
                <Button variant="secondary" disabled={activePage === 1} onClick={() => setPage(activePage - 1)}>{t.previous}</Button>
                <span>{numbers.format(activePage)} / {numbers.format(pages)}</span>
                <Button variant="secondary" disabled={activePage === pages} onClick={() => setPage(activePage + 1)}>{t.next}</Button>
              </nav>}
            </div>
          </>
        )}
      </div>
    </>
  )
}
