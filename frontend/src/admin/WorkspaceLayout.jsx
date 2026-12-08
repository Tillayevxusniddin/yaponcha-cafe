import React from 'react'
import { Button, Brand } from '../ui/components.jsx'
import { resources } from './client'
import { LanguageSelect, useAdminCopy } from './i18n.jsx'

export function WorkspaceLayout({ available, resource, username, signingOut, switchResource, signOut, theme, children }) {
  const { t } = useAdminCopy()
  return (
    <div className="work-layout">
      <aside className="work-side">
        <Brand className="work-brand" />
        <nav aria-label={t.sections}>
          {available.map((key) => (
            <button key={key} type="button" aria-current={resource === key ? 'page' : undefined} onClick={() => switchResource(key)}>
              <span aria-hidden="true">{resources[key]}</span>{t[key]}
            </button>
          ))}
        </nav>
        <a href="/" className="work-site-link"><span aria-hidden="true">↗</span> {t.visitSite}</a>
      </aside>
      <main className="work-main">
        <header className="work-top">
          <span className="work-breadcrumb">{t.workspace} {resource && <><span aria-hidden="true">/</span> <strong>{t[resource]}</strong></>}</span>
          <div className="work-account">
            <span className="work-avatar" aria-hidden="true">{username[0].toUpperCase()}</span>
            <span className="work-username">{username}</span>
            <LanguageSelect />
            <Button variant="icon" className="work-theme" aria-label={t.theme} aria-pressed={theme.isDark} onClick={theme.toggle}>{theme.isDark ? '☀' : '☾'}</Button>
            <Button variant="secondary" disabled={signingOut} onClick={signOut}>{t.logout}</Button>
          </div>
        </header>
        <div className="work-content">{children}</div>
      </main>
    </div>
  )
}
