import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

const port = Number(process.env.DEVAUDIT_API_PORT || 8000)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error('Invalid DEVAUDIT_API_PORT')
const target = 'http://127.0.0.1:' + port
export default defineConfig({
  plugins: [
    react(),
    tailwind(),
    {
      // Vite injects its React refresh preamble inline in development.
      name: 'dev-refresh',
      apply: 'serve',
      transformIndexHtml(html) {
        return html.replace(/<meta\s+http-equiv="Content-Security-Policy"[^>]*>/, '')
      },
    },
  ],
  build: { outDir: 'dist' },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target,
        changeOrigin: true,
        configure(proxy) {
          // Forward only the exact dev origin as the backend's own origin.
          proxy.on('proxyReq', (outgoing, req) => {
            if (req.headers.origin === 'http://127.0.0.1:5173' && req.headers.host === '127.0.0.1:5173')
              outgoing.setHeader('Origin', target)
          })
        },
      },
    },
  },
})
