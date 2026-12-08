import React from 'react'
import { createRoot } from 'react-dom/client'
import './ui/theme.css'

const page = /^\/admin\/?$/.test(location.pathname)
  ? import('./admin/Admin.jsx')
  : import('./PublicApp.jsx')

page.then(({ default: App }) => createRoot(document.getElementById('root')).render(<App />))
