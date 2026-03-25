import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: '/static/react-dist/',
  build: {
    outDir: '../frontend/react-dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        entryFileNames: `assets/index.js`,
        chunkFileNames: `assets/[name].js`,
        assetFileNames: `assets/index.[ext]`
      }
    }
  },
  server: {
    port: 5173,
    cors: true,
    origin: 'http://localhost:5173',
    hmr: {
      overlay: false
    }
  },
})
