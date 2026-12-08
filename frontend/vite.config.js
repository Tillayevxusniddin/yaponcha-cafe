import { defineConfig, searchForWorkspaceRoot } from 'vite'
import { fileURLToPath } from 'node:url'

const backend = process.env.YAPONCHA_BACKEND_URL || 'http://127.0.0.1:8000'
const proxy = Object.fromEntries(
  ['/api', '/media', '/django-admin', '/static'].map((path) => [path, backend]),
)

export default defineConfig({
  server: {
    strictPort: true,
    proxy,
    fs: {
      allow: [searchForWorkspaceRoot(process.cwd()), fileURLToPath(new URL('../images/', import.meta.url))],
    },
  },
  preview: { proxy, port: 5173, strictPort: true },
})
