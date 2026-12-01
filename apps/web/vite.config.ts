/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url';

import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Backend address used ONLY by the dev-server proxy (server side). The browser always calls
// relative /api URLs, so nothing in the bundle references a host (ARCHITECTURE §8, ADR-017).
const backend = process.env.DG_BACKEND_URL ?? 'http://127.0.0.1:8765';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  // Relative asset paths: the backend serves dist from the site root on 127.0.0.1:<port>.
  base: './',
  server: {
    // Dev only. DG_DEV_HOST=0.0.0.0 is needed solely for sandbox/remote preview; the shipped
    // product never runs the Vite server (the backend serves dist on 127.0.0.1).
    host: process.env.DG_DEV_HOST ?? '127.0.0.1',
    port: 5173,
    strictPort: true,
    allowedHosts: process.env.DG_DEV_HOST ? true : undefined,
    // changeOrigin: the backend's Host allowlist only accepts its own 127.0.0.1:<port>. The browser's
    // Origin (this dev server) must be allowed explicitly with DG_DEV_ORIGIN on the backend.
    proxy: {
      '/api': { target: backend, changeOrigin: true },
      '/auth': { target: backend, changeOrigin: true },
    },
  },
  build: {
    target: 'es2023',
    sourcemap: false,
    assetsInlineLimit: 0,
    chunkSizeWarningLimit: 1500,
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    restoreMocks: true,
  },
});
