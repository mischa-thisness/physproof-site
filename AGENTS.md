# PhysProof Monograph & Exhibition (`physproof-site`) — Workspace Context

Read `README.md`, `llms.txt`, and `mcp/README.md` for architecture, routes, data shards, and MCP control details.

## Quick Orientation
- **Live Production Site:** `https://physproof.thisness.us` (100% static Cloudflare Pages CDN, zero runtime DB/KV/Workers)
- **Public Repo (MIT):** `https://github.com/mischa-thisness/physproof-site`
- **Sibling Pure Lean 4 Library:** `https://github.com/mischa-thisness/PhysProof`
- **Stack:** Astro 5 (`output: 'static'`), Tailwind CSS v4 (`@tailwindcss/vite`), MDX + `remark-math` + `rehype-katex`, React 19 interactive islands, self-hosted variable fonts, and pre-bundled 2D Proof Atlas & 3D Argon WebGL2/WASM visualizers.
- **Content Collections (`src/content.config.ts`):**
  - `src/content/papers/*.mdx` — 8 Flagship Papers (`order`, `number`, `title`, `subtitle`, `abstract`, `sessions`, `legacySlug`, `epistemicVerdict`, `verdictLabel`, `anchorModules[]`, `debtSummary{}`, `tags[]`, optional `shelfTopic` / `shelfTag` for the home-page shelf card).
  - `src/content/journal/*.mdx` — 10 Era Journal Chapters (`order`, `numeral`, `title`, `sessions`, `sessionStart`, `sessionEnd`, `epigraph`, `summary`, `keyMilestone`, optional `anchorFile`, optional `eraSlug` naming the `timeline-1062.json` era the chapter covers). The home shelf and era grid, header search, the `/live` era link and the chronicle era filter are all derived from this frontmatter, so a new paper or chapter needs no list edits elsewhere.
- **Pre-Sharded Static Corpus (`public/data/` & `public/api/`):**
  - `public/data/ledger.json` — Authoritative Honest Ledger metrics (1,367 modules, 79,627 declarations, 99.22% pure, 650 done, 8 open sorrys, 32 permanent admissions, 376 benchmarks).
  - `public/data/modules-index.json`, `public/data/lean-path-shards.json`, and 32 CDN shards `public/data/lean-chunks/chunk-00.json`..`chunk-31.json` (served transparently to `/atlas` and `/argon` via `public/vendor/static-api-shim.js`).
  - `public/data/timeline-1062.json` — 987 substantive session logs + 1,062-session growth curve & milestones powering `/live` and `/journal`.
  - `public/data/papers-archive.json` — 30 legacy manuscript manifests powering `/papers/archive`.
  - `public/data/provenance.json` — corpus commit, extractor version and input SHA-256s written by `scripts/extract-early.py` (`--check` regenerates and diffs without writing).
- **AI-Native MCP Control (`mcp/physproof_site_mcp.py`, `skills/physproof-site/SKILL.md`):**
  - Zero-dependency Python 3.9+ stdlib server supporting Stdio MCP, Streamable HTTP MCP (`--http --port 18436` -> `/mcp`), REST API v1 (`/api/v1/*`), OpenAPI 3.1 (`/openapi.json`), Agent Manifest (`/.well-known/agent.json`), and Live SSE (`/api/v1/events`).
  - 10 intent-shaped read & write tools (`site_status`, `site_ledger`, `site_search_corpus`, `site_read_lean_module`, `site_list_content`, `site_read_content`, `site_write_paper`, `site_write_journal_chapter`, `site_validate_content`, `site_build`), 4 resources, 3 prompts.

## Engineering Guardrails
- **Never break production deploy:** Keep `.github/workflows/ci.yml` (its `deploy` job publishes only the `dist/` that the `verify` job built and checked; keep `needs: verify` and the push-to-main guard), `public/_headers`, `public/api/*`, `public/data/*`, `public/atlas/`, `public/argon/`, and `npm run build` working cleanly.
- **Portable paths only:** `scripts/extract-early.py` and `scripts/build-visualizers.mjs` resolve paths via `PHYSPROOF_EARLY_DIR`, `PHYSPROOF_SITE_DIR`, and optional `PHYSPROOF_KV_BACKUP_DIR` with clean relative fallbacks. Never commit personal home paths, hostnames, emails, or tokens.
- **Verify every change:** Run `npm run test:py` (MCP unit tests in `mcp/tests` plus the self-test; `npm run mcp:test` runs the self-test alone), `npm test` (vitest), `npm run check` (astro check) and `npm run build` before finishing; `npm run verify` runs the whole CI gate.
