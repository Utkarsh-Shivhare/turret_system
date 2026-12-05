import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
// The HUD .tsx lives one folder up (utkarsh/), which has no node_modules.
// Point its imports at the copies installed in this app folder so there is only one React.
const nm = (p) => path.resolve(here, 'node_modules', p);

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: [
      { find: /^react$/, replacement: nm('react/index.js') },
      { find: /^react\/jsx-runtime$/, replacement: nm('react/jsx-runtime.js') },
      { find: /^react\/jsx-dev-runtime$/, replacement: nm('react/jsx-dev-runtime.js') },
      { find: /^react-dom$/, replacement: nm('react-dom/index.js') },
      { find: /^react-dom\/client$/, replacement: nm('react-dom/client.js') },
      { find: /^lucide-react$/, replacement: nm('lucide-react/dist/esm/lucide-react.js') }
    ],
    dedupe: ['react', 'react-dom']
  },
  server: {
    host: true,
    port: 5173,
    fs: { allow: ['../..'] },
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/stream': { target: 'http://127.0.0.1:8000', timeout: 0, proxyTimeout: 0 }
    }
  }
});
