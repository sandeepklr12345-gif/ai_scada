import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // The one large chunk is the 3D scene (three.js and drei), loaded only when the Plant Overview shows 3D.
  // The limit sits just above it, so a second large chunk would still warn.
  build: { chunkSizeWarningLimit: 1100 },
  server: {
    proxy: {
      '/api': {
        target: process.env.AI_SCADA_API_URL ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
