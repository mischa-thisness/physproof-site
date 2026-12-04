// Unit and component tests (`npm test`). Component tests opt into a DOM with a
// `// @vitest-environment jsdom` comment at the top of the file.
import { defineConfig } from 'vitest/config';

export default defineConfig({
  esbuild: { jsx: 'automatic', jsxImportSource: 'react' },
  test: {
    include: ['tests/**/*.test.{ts,tsx}'],
    environment: 'node',
    restoreMocks: true,
  },
});
