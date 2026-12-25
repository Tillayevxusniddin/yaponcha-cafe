import Orders from './Orders.jsx'
import OrderSecurity from './OrderSecurity.jsx'
import React, { useEffect, useState } from 'react'
import { Brand, Button } from '../ui/components.jsx'
import cover from '../../../images/matcha.webp'
import { adminRequest, resources } from './client'
import { DeleteDialog, Editor } from './Editor'
import Catalog from './Catalog'
import IikoIntegration from './IikoIntegration'
import { GalleryCatalog, HoursCatalog, HoursEditor } from './CafeSettings'
import { WorkspaceLayout } from './WorkspaceLayout'
import { useTheme } from '../ui/useTheme.js'
import { AdminLanguage, LanguageSelect, useAdminCopy } from './i18n.jsx'
import './admin.css'

const empty = { products: [], categories: [], subcategories: [], gallery: [], hours: [] }

function PasswordEye({ hidden }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.65"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {hidden ? (
        <>
          <path d="M3 3l18 18M10.7 10.7a2 2 0 0 0 2.6 2.6M8.4 5.6A11 11 0 0 1 12 5c6 0 10 7 10 7a14 14 0 0 1-2.6 3.3M6 6.9A18 18 0 0 0 2 12s4 7 10 7a9.4 9.4 0 0 0 4.9-1.4" />
        </>
      ) : (
        <>
          <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z" />
          <circle cx="12" cy="12" r="2.7" />
        </>
      )}
    </svg>
  )
}

function Login({ csrf, onLogin }) {
  const { t, errorText } = useAdminCopy()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [showPassword, setShowPassword] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      onLogin(await adminRequest('login/', {
        method: 'POST', body: Object.fromEntries(values), csrf,
      }))
    } catch (failure) {
      setError(failure)
      setBusy(false)
    }
  }

  return (
    <main className="work-signin">
      <div className="work-signin-form">
        <div className="work-signin-top"><Brand /><LanguageSelect /></div>
        <div><h1>{t.loginTitle}</h1><p className="work-signin-intro">{t.loginIntro}</p></div>
        <form onSubmit={submit}>
          <label>{t.username}<input name="username" autoComplete="username" placeholder="admin@yaponcha.uz" required /></label>
          <div className="work-password">
            <label>{t.password}<input name="password" autoComplete="current-password" type={showPassword ? 'text' : 'password'} required /></label>
            <Button variant="icon" className="work-password-toggle" onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? t.hidePassword : t.showPassword} title={showPassword ? t.hidePassword : t.showPassword}>
              <PasswordEye hidden={showPassword} />
            </Button>
          </div>
          {error && <p role="alert" className="work-error">{errorText(error)}</p>}
          <Button type="submit" disabled={busy}>{busy ? t.signingIn : t.login}</Button>
        </form>
        <a href="/">{t.backToSite}</a>
      </div>
      <div className="work-signin-photo" aria-hidden="true"><img src={cover} alt="" /></div>
    </main>
  )
}

function Workspace({ session, onLogout, theme }) {
  const { t, errorText, hourName, name } = useAdminCopy()
  const { username, permissions, csrf } = session
  const available = Object.keys(resources).filter((key) => permissions[key]?.view)
  const [resource, setResource] = useState(available[0])
  const [data, setData] = useState(empty)
  const [ready, setReady] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [loadError, setLoadError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [notice, setNotice] = useState(null)
  const [editor, setEditor] = useState(null)
  const [deleting, setDeleting] = useState(null)
  const [updating, setUpdating] = useState(null)
  const [signingOut, setSigningOut] = useState(false)
  const entry = resources[resource]
  const access = permissions[resource] || {}

  useEffect(() => {
    const controller = new AbortController()
    setRefreshing(true)
    Promise.all(Object.keys(resources).filter((key) => !['iiko', 'orders', 'orderSecurity'].includes(key) && permissions[key]?.view).map(async (key) => [
      key, await adminRequest(key + '/', { signal: controller.signal }),
    ])).then((entries) => {
      if (controller.signal.aborted) return
      setData({ ...empty, ...Object.fromEntries(entries) })
      setReady(true)
      setLoadError('')
    }).catch((error) => {
      if (!controller.signal.aborted) setLoadError(error)
    }).finally(() => {
      if (!controller.signal.aborted) setRefreshing(false)
    })
    return () => controller.abort()
  }, [permissions, attempt])

  const needsCategory = resource === 'products' || resource === 'subcategories'
  const canEditRelations = !needsCategory || permissions.categories.view
  const canAdd = !['iiko', 'orders', 'orderSecurity'].includes(resource) && access.add && canEditRelations && (!needsCategory || data.categories.length > 0)
  const EditorComponent = resource === 'hours' ? HoursEditor : Editor

  function saveEdited(item) {
    store(resource, item)
    setEditor(null)
    setNotice({ key: 'saved' })
  }

  function switchResource(key) {
    setResource(key)
    setNotice(null)
  }

  function store(key, record) {
    setData((current) => ({
      ...current,
      [key]: [...current[key].filter((item) => item.id !== record.id), record]
        .sort((a, b) => a.position - b.position || a.id - b.id),
    }))
  }

  async function changeStatus(item) {
    setUpdating(item.id)
    setNotice(null)
    try {
      const next = item.status === 'public' ? 'draft' : 'public'
      const updated = await adminRequest('products/' + item.id + '/', {
        method: 'PATCH', csrf, body: { status: next },
      })
      store('products', updated)
      setNotice({ key: item.iiko_uuid ? 'saved' : next === 'public' ? 'publishedNotice' : 'hiddenNotice' })
    } catch (error) {
      setNotice({ error })
    } finally {
      setUpdating(null)
    }
  }

  async function remove() {
    await adminRequest(resource + '/' + deleting.id + '/', { method: 'DELETE', csrf })
    setData((current) => ({
      ...current,
      [resource]: current[resource].filter((item) => item.id !== deleting.id),
      ...(resource === 'categories' ? { subcategories: current.subcategories.filter((item) => item.category !== deleting.id) } : {}),
    }))
    setDeleting(null)
    setNotice({ key: 'deletedNotice' })
  }

  async function signOut() {
    setSigningOut(true)
    try {
      onLogout(await adminRequest('logout/', { method: 'POST', csrf }))
    } catch (error) {
      setNotice({ error })
      setSigningOut(false)
    }
  }

  return (
    <WorkspaceLayout available={available} resource={resource} username={username} signingOut={signingOut}
      switchResource={switchResource} signOut={signOut} theme={theme}>
      <div className="work-heading">
        <div>
          <h1>{entry ? t[resource] : t.workspace}</h1>
          {entry && <p>{t[resource + 'Desc']}</p>}
        </div>
        {ready && canAdd && <Button className="work-add" onClick={() => setEditor({})}><span aria-hidden="true">+</span> {t[resource + 'Add']}</Button>}
      </div>
      {notice && <p role={notice.error ? 'alert' : 'status'} className={notice.error ? 'work-error' : 'work-success'}>{notice.error ? errorText(notice.error) : t[notice.key]}</p>}
      {!['iiko', 'orders', 'orderSecurity'].includes(resource) && !ready && !loadError && <p role="status" className="work-empty work-panel">{t.loading}</p>}
      {!['iiko', 'orders', 'orderSecurity'].includes(resource) && loadError && (
        <div className="work-empty work-panel">
          <p role="alert">{errorText(loadError)}</p>
          <Button variant="secondary" onClick={() => { setLoadError(''); setAttempt(attempt + 1) }}>{t.retry}</Button>
        </div>
      )}
      {ready && !entry && <p className="work-empty work-panel">{t.noAccess}</p>}
      {ready && resource === 'gallery' && <GalleryCatalog photos={data.gallery} access={access} edit={(record) => setEditor({ record })} remove={setDeleting} />}
      {ready && resource === 'hours' && <HoursCatalog items={data.hours} access={access} edit={(record) => setEditor({ record })} remove={setDeleting} />}
      {ready && entry && !['iiko', 'orders', 'orderSecurity'].includes(resource) && resource !== 'gallery' && resource !== 'hours' && (
        <Catalog key={resource} resource={resource} data={data} permissions={permissions} access={access} legacyArchived={session.legacyArchived}
          refresh={() => setAttempt((value) => value + 1)} refreshing={refreshing || updating !== null}
          canEditRelations={canEditRelations} edit={(record) => setEditor({ record })}
          remove={setDeleting} changeStatus={changeStatus} updating={updating} />
      )}
      {resource === 'iiko' && <IikoIntegration access={access} csrf={csrf} onCatalogChanged={() => setAttempt((value) => value + 1)} />}
      {resource === 'orders' && <Orders access={access} csrf={csrf} />}
      {resource === 'orderSecurity' && <OrderSecurity access={access} csrf={csrf} />}
      {editor && <EditorComponent resource={resource} record={editor.record} data={data} items={data.hours} csrf={csrf} close={() => setEditor(null)} saved={saveEdited} />}
      {deleting && <DeleteDialog name={resource === 'hours' ? hourName(deleting) : name(deleting)} close={() => setDeleting(null)} remove={remove} />}
    </WorkspaceLayout>
  )
}

function AdminPage() {
  const { lang, t, errorText } = useAdminCopy()
  const theme = useTheme()
  const [session, setSession] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    adminRequest('session/', { signal: controller.signal }).then(setSession).catch((failure) => {
      if (!controller.signal.aborted) setError(failure)
    })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    document.documentElement.lang = lang
    document.title = t.workspace + ' | Yaponcha Anime Cafe'
  }, [lang, t.workspace])

  if (!session) return (
    <main className="work-loading">
      <div className="work-signin-top"><Brand /><LanguageSelect /></div>
      {error ? <><p role="alert">{errorText(error)}</p><Button onClick={() => location.reload()}>{t.retry}</Button></> : <p role="status">{t.loading}</p>}
    </main>
  )
  return session.username
    ? <Workspace session={session} onLogout={setSession} theme={theme} />
    : <Login csrf={session.csrf} onLogin={setSession} />
}

export default function Admin() {
  const [lang, setLang] = useState('uz')
  return (
    <AdminLanguage.Provider value={{ lang, setLang }}>
      <AdminPage />
    </AdminLanguage.Provider>
  )
}
