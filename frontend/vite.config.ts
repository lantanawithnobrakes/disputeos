import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

/** Production only: the dev server needs inline scripts and a socket for reloading. */
const contentSecurityPolicy = (): Plugin => ({
  name: 'disputeos-csp',
  apply: 'build',
  transformIndexHtml: () => [
    {
      tag: 'meta',
      attrs: {
        'http-equiv': 'Content-Security-Policy',
        content:
          "default-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; object-src 'none'",
      },
      injectTo: 'head-prepend',
    },
  ],
});

export default defineConfig({
  // Relative asset paths, so the same build works under any GitHub Pages path.
  base: './',
  plugins: [react(), contentSecurityPolicy()],
  build: { sourcemap: false, modulePreload: { polyfill: false } },
});
