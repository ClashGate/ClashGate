import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  // Every component uses <script setup>: drop Vue's Options API support from the bundle.
  define: {
    __VUE_OPTIONS_API__: 'false',
    __VUE_PROD_DEVTOOLS__: 'false',
    __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false',
  },
  build: {
    outDir: path.resolve(import.meta.dirname, '../dist'),
    emptyOutDir: true,
    assetsDir: 'assets',
    cssCodeSplit: false,
    rolldownOptions: {
      output: {
        entryFileNames: 'assets/app.js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name][extname]',
        // Keep shared modules out of entry assets/app.js so async page chunks
        // never re-import "./app.js" (without ?v=<hash>) and double-mount Vue.
        codeSplitting: {
          groups: [
            {
              name: 'shared',
              priority: 20,
              minShareCount: 1,
              minSize: 0,
              includeDependenciesRecursively: false,
              test: (id) =>
                !id.endsWith('index.html') &&
                !/[\\/]src[\\/]main\.js$/.test(id) &&
                !/[\\/]src[\\/]pages[\\/](?!InboundsPage\.vue)/.test(id),
            },
          ],
        },
      },
    },
  },
})
