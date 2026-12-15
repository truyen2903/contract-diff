import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const apiTarget = process.env.CONTRACTDIFF_API_TARGET ?? 'http://127.0.0.1:8000'

// The PDF Scan / OCR tab is on by default in dev and production builds. The app still probes the
// backend and hides the tab with a notice when OCR is unavailable there. Set
// VITE_OCR_FIRST_CLASS_ENABLED=0 to build without it. Vitest uses vitest.config.ts and keeps it off.
process.env.VITE_OCR_FIRST_CLASS_ENABLED ??= '1'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': apiTarget,
    },
  },
  preview: {
    proxy: {
      '/api': apiTarget,
    },
  },
})
