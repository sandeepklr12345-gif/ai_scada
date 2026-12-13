import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  // The operator suite is small and needs no persistent transformed modules.
  test: { fsModuleCache: false },
})
