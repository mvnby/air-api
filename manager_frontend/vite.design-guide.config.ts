import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  base: './',
  // Publish only the guide and what it imports, not Manager's public folder or env.
  publicDir: false,
  envDir: false,
  plugins: [vue()],
  build: {
    outDir: 'dist-design-guide',
    rollupOptions: {
      input: fileURLToPath(new URL('./design-guide.html', import.meta.url)),
    },
  },
})
