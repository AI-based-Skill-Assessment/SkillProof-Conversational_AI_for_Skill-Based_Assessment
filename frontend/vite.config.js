import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// SkillProof backend port. 8001, because 8000 is often taken by other local
// projects' containers. Override with SKILLPROOF_API_PORT if needed.
const API_PORT = process.env.SKILLPROOF_API_PORT || '8001'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    // Allow opening the dev server through an HTTPS tunnel (needed for camera
    // and microphone on phones; see README "Testing on a phone")
    allowedHosts: ['.trycloudflare.com', '.ngrok-free.app', '.ngrok.app', '.loca.lt'],
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${API_PORT}`,
        changeOrigin: true,
        ws: true,   // interview WebSocket goes through the same port as the page
      },
      '/ws': {
        target: `ws://127.0.0.1:${API_PORT}`,
        ws: true,
        changeOrigin: true,
      },
      '/server-info': {
        target: `http://127.0.0.1:${API_PORT}`,
        changeOrigin: true,
      },
      '/health': {
        target: `http://127.0.0.1:${API_PORT}`,
        changeOrigin: true,
      },
    }
  },
  resolve: {
    alias: {
      '@': '/src',
    }
  }
})
