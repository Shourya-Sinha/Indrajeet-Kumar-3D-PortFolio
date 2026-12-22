import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// The finished panel lands inside the Python package, which serves it. During development Vite passes API calls on.
export default defineConfig({
  plugins: [react()],
  build: { outDir: '../jarvis/web', emptyOutDir: true, target: 'es2022', assetsInlineLimit: 0, chunkSizeWarningLimit: 900 },
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8765', ws: true } } },
});
