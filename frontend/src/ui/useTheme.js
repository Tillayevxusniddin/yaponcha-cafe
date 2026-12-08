import { useEffect, useState } from 'react'

const media = window.matchMedia('(prefers-color-scheme: dark)')
const key = 'yaponcha-theme'

function initialTheme() {
  try {
    const stored = localStorage.getItem(key)
    if (stored === 'light' || stored === 'dark') return stored
  } catch {
    // Theme switching also works without browser storage.
  }
  return null
}

export function useTheme() {
  const [theme, setTheme] = useState(initialTheme)
  const [systemDark, setSystemDark] = useState(media.matches)
  const isDark = theme ? theme === 'dark' : systemDark

  useEffect(() => {
    const update = (event) => setSystemDark(event.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    document.documentElement.dataset.theme = isDark ? 'dark' : 'light'
  }, [isDark])

  function toggle() {
    const next = isDark ? 'light' : 'dark'
    setTheme(next)
    try {
      localStorage.setItem(key, next)
    } catch {
      // The current page keeps the selection in state.
    }
  }

  return { isDark, toggle }
}
