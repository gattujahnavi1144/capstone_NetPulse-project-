import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const backendTarget = process.env.NETPULSE_API_TARGET || 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/auth': {
        target: backendTarget,
        changeOrigin: true,
      },
      // Forward analytics requests to FastAPI instead of Vite's SPA fallback.
      '/analytics': {
        target: backendTarget,
        changeOrigin: true,
      },
      '/devices': {
        target: backendTarget,
        changeOrigin: true,
      },
    },
  },
})
