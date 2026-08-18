import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The UI talks to the local Python API. In dev we proxy so the browser sees a
// single origin; in the packaged app both are served from the same process.
export default defineConfig({
  plugins: [react()],
  root: 'frontend',
  build: { outDir: 'dist', emptyOutDir: true, chunkSizeWarningLimit: 1200 },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/v1': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
        // Server-sent events must not be buffered by the proxy.
        configure: (proxy) => {
          proxy.on('proxyRes', (proxyRes) => {
            if (proxyRes.headers['content-type']?.includes('event-stream')) {
              proxyRes.headers['cache-control'] = 'no-cache'
            }
          })
        },
      },
    },
  },
})
