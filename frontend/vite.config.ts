import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8100', ws: true } } },
  test: {
    environment: 'jsdom',
    setupFiles: './src/setup.ts',
    globals: true,
    include: ['src/**/*.test.{ts,tsx}'],
  },
  build: {
    rollupOptions: {
      output: { manualChunks: { charts: ['recharts'], tradingview: ['lightweight-charts'] } },
    },
  },
})
