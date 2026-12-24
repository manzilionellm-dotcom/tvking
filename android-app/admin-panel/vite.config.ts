import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

// =========================================================
//  vite.config.ts — Admin panel build config
// =========================================================
//  Sortie : dist/ (consommee par Cloudflare Pages).
//  Alias @/ → src/ pour des imports propres dans le code.
//  Proxy dev : /api/* → Worker local (wrangler dev sur :8787)
//  pour pouvoir tester en local sans deploy.
// =========================================================

// Jeu d’essai autonome, sans API. Aucune entrée supplémentaire hors de la préversion CMS.
const cmsDemo = process.env.VERCEL_ENV === 'preview' &&
  process.env.VERCEL_GIT_COMMIT_REF === 'feature/atlas-cms8k-lecture-20261224';

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8787',
        changeOrigin: true,
      },
    },
  },
  build: {
    rollupOptions: cmsDemo ? {
      input: { app: path.resolve(__dirname, 'index.html'), demo: path.resolve(__dirname, 'assets/cms8k-exemple.html') },
    } : undefined,
    outDir: 'dist',
    sourcemap: false,
    target: 'es2022',
  },
});
