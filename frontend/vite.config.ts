import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

const proxy = {
  '/planner': { target: 'http://127.0.0.1:8000' },
  '/api': { target: 'http://127.0.0.1:8000' },
  '/docs': { target: 'http://127.0.0.1:8000' },
  '/redoc': { target: 'http://127.0.0.1:8000' },
  '/openapi.json': { target: 'http://127.0.0.1:8000' },
  '/ws': { target: 'ws://127.0.0.1:8000', ws: true },
}

export default defineConfig({
  plugins: [react(), VitePWA({
    strategies: 'injectManifest',
    srcDir: 'src',
    filename: 'sw.ts',
    registerType: 'autoUpdate',
    injectRegister: false,
    includeAssets: ['icon.svg', 'icon-192.png', 'icon-512.png'],
    injectManifest: {
      globPatterns: ['**/*.{js,css,html,svg,png,woff,woff2,webmanifest}'],
      maximumFileSizeToCacheInBytes: 5 * 1024 * 1024,
    },
    manifest: {
      name: 'RouteShield NER Field Reporting',
      short_name: 'RouteShield',
      start_url: '/field-report',
      scope: '/',
      display: 'standalone',
      background_color: '#090D16',
      theme_color: '#090D16',
      icons: [
        { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
        { src: '/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any maskable' },
      ],
    },
  })],
  server: { host: '127.0.0.1', proxy },
  preview: { proxy },
})
