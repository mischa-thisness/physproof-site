// ESLint flat config (`npm run lint`). Type checking is `npm run check`
// (astro check); this file covers correctness and React hook rules.
import { defineConfig } from 'eslint/config';
import js from '@eslint/js';
import tseslint from 'typescript-eslint';
import reactHooks from 'eslint-plugin-react-hooks';
import astro from 'eslint-plugin-astro';
import globals from 'globals';

export default defineConfig(
  {
    // Generated or vendored output: public/vendor/*.js and the visualizer
    // shells are esbuild bundles from PhysProof-early, public/data and
    // public/api come from scripts/extract-early.py.
    ignores: ['dist/', '.astro/', 'node_modules/', 'public/', '.extract-staging/', '.venv/'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  ...astro.configs['flat/recommended'],
  {
    files: ['src/**/*.{ts,tsx}'],
    plugins: { 'react-hooks': reactHooks },
    languageOptions: { globals: globals.browser },
    rules: {
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
    },
  },
  {
    files: ['scripts/**/*.{js,mjs}', 'astro.config.mjs', 'eslint.config.js', 'vitest.config.ts'],
    languageOptions: { globals: globals.node },
  },
  {
    // Client <script> blocks in .astro files (linted as virtual .ts files).
    // The `is:inline` ones ship verbatim, are written as ES5 and are pinned by
    // CSP hashes in public/_headers: restyling them would change the hashes
    // for no gain.
    files: ['**/*.astro/*.js', '**/*.astro/*.ts'],
    rules: { 'no-var': 'off', 'no-empty': ['error', { allowEmptyCatch: true }] },
  },
  {
    rules: {
      // `_`-prefixed names mark deliberately unused bindings.
      '@typescript-eslint/no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_' },
      ],
    },
  },
);
