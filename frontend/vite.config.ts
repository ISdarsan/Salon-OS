import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    // One copy of React only: without this the bundler included a second copy through lucide-react and the page
    // rendered blank in a real browser ("Cannot read properties of null (reading 'useContext')").
    dedupe: ['react', 'react-dom', 'react-router', 'react-router-dom'],
  },
  server: { port: 5173 },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    // browser tests run with Playwright (npm run test:e2e), not Vitest
    exclude: ['e2e/**', 'e2e-live/**', 'e2e-dev/**', 'node_modules/**', 'dist/**', 'dist-e2e/**', 'dist-live/**'],
  },
})
