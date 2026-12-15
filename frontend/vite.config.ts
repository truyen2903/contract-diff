import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const apiTarget = process.env.CONTRACTDIFF_API_TARGET ?? 'http://127.0.0.1:8000'

// OCR is not part of the shipped product: the PDF Scan / OCR tab stays hidden unless a build sets
// VITE_OCR_FIRST_CLASS_ENABLED=1 (and the backend runs with OCR_FIRST_CLASS_ENABLED=1).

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
