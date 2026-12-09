import { defineConfig, searchForWorkspaceRoot } from 'vite'
import { fileURLToPath } from 'node:url'

const backend = process.env.YAPONCHA_BACKEND_URL || 'http://127.0.0.1:8000'
const proxy = Object.fromEntries(
  ['/api', '/media', '/django-admin', '/static'].map((path) => [path, backend]),
)

function redirectAdmin({ middlewares }) {
  middlewares.use((request, response, next) => {
    const path = request.url.split('?')[0]
    if (path !== '/admin') return next()

    response.writeHead(308, { Location: '/admin/' + request.url.slice(path.length) })
    response.end()
  })
}

export default defineConfig({
  plugins: [{
    name: 'admin-directory',
    configureServer: redirectAdmin,
    configurePreviewServer: redirectAdmin,
  }],
  build: {
    rollupOptions: {
      input: {
        site: fileURLToPath(new URL('./index.html', import.meta.url)),
        admin: fileURLToPath(new URL('./admin/index.html', import.meta.url)),
      },
    },
  },
  server: {
    strictPort: true,
    proxy,
    fs: {
      allow: [searchForWorkspaceRoot(process.cwd()), fileURLToPath(new URL('../images/', import.meta.url))],
    },
  },
  preview: { proxy, port: 5173, strictPort: true },
})
