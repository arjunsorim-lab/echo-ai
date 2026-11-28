import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 3000,
    proxy: {
      '/uploads': {
        target: process.env.VITE_API_TARGET || 'http://127.0.0.1:8002',
        changeOrigin: true,
      },
      '/api': {
        target: process.env.VITE_API_TARGET || 'http://127.0.0.1:8002',
        changeOrigin: true,
      }
    }
  }
})
