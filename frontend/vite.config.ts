import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { assertApiUrl } from './build/apiUrl.ts'

const src = path.resolve(import.meta.dirname, './src')

// `--mode e2e` replaces Clerk with an always-signed-in stub. No other mode does,
// and that build goes to its own folder, never to dist.
const authStub = {
  find: /^@\/auth\/provider$/,
  replacement: path.join(src, 'auth/provider.stub.tsx'),
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  assertApiUrl(mode, loadEnv(mode, process.cwd(), 'VITE_'))
  return {
    plugins: [react(), tailwindcss()],
    build: { outDir: mode === 'e2e' ? 'dist-e2e' : 'dist' },
    resolve: {
      // The first match wins, so the stub goes before the "@" prefix.
      alias: [...(mode === 'e2e' ? [authStub] : []), { find: '@', replacement: src }],
    },
  }
})
