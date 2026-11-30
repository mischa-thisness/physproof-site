# PhysProof Monograph & Exhibition (`physproof-site` v2.0.0)

[![Release](https://img.shields.io/github/v/release/mischa-thisness/physproof-site?style=flat-square)](https://github.com/mischa-thisness/physproof-site/releases)
[![CI](https://github.com/mischa-thisness/physproof-site/actions/workflows/ci.yml/badge.svg)](https://github.com/mischa-thisness/physproof-site/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Platforms](https://img.shields.io/badge/Platforms-Web%20Static%20%7C%20Astro%205%20%7C%20Node%2020%2B%20%7C%20Python%203.9%2B-222222?style=flat-square)](#quick-start)
[![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP%20%26%20Stdio-6E56CF?style=flat-square)](#ai-agent--mcp-integration)
[![$0 Static CDN](https://img.shields.io/badge/Hosting-%240%20Static%20CDN-16A34A?style=flat-square)](#architecture--exhibition-surfaces)
[![Live Site](https://img.shields.io/badge/Live-physproof.thisness.us-C83E2B?style=flat-square)](https://physproof.thisness.us)

A **Swiss Architectural Monograph**, static research exhibition, and **AI-native MCP / REST / OpenAPI / SSE control plane** for the archived `PhysProof-early` Lean 4 corpus (`1,062` formal-verification sessions, `1,367` Lean 4 modules, `79,627` scanned declarations at `99.22%` purity, `650` closed targets, `376` empirical benchmarks, a `42,334`-node 2D Proof Atlas, and the 3D Argon WebGL2 cosmos) — live at **[https://physproof.thisness.us](https://physproof.thisness.us)**.

[Highlights](#highlights) · [AI Agent & MCP](#ai-agent--mcp-integration) · [Architecture](#architecture--exhibition-surfaces) · [Repository Layout](#repository-layout) · [Quick Start](#quick-start) · [Configuration](#configuration--data-pipelines) · [Security Model](#security-model) · [Documentation](#documentation)

Licensed under the [MIT License](LICENSE). Sibling pure Lean 4 library: **[mischa-thisness/PhysProof](https://github.com/mischa-thisness/PhysProof)**.

---

## Highlights

- **AI-Native Read & Write MCP Control (Zero Dependencies):**
  - **Universal Stdio & Streamable HTTP MCP (`mcp/physproof_site_mcp.py`):** Pure Python 3.9+ stdlib server (zero `pip` packages) supporting both stdio (`python3 mcp/physproof_site_mcp.py`) and Streamable HTTP (`http://127.0.0.1:18436/mcp`, protocol versions `2024-11-05`..`2026-01-26`).
  - **10 Intent-Shaped Tools + 4 Resources + 3 Prompts:** Inspect live site metrics and the Honest Ledger, search across all `1,367` Lean modules and `987` session logs, read full Lean 4 module sources directly from the 32 sharded chunks, author or update Flagship Papers and Era Journal chapters with strict Zod-matching frontmatter validation & `dry_run` preview, run full link/KaTeX/JSON-shard audits, and trigger `npm run build`.
  - **Local REST API v1 + OpenAPI 3.1 + Live SSE + Web `llms.txt`:** Exposes `/api/v1/*`, `/openapi.json`, `/.well-known/agent.json`, and `/api/v1/events` locally, plus publishes **[`https://physproof.thisness.us/llms.txt`](https://physproof.thisness.us/llms.txt)** and repo-root [llms.txt](llms.txt) + [skills/physproof-site/SKILL.md](skills/physproof-site/SKILL.md).
  - **Built-In Security Guardrails:** Loopback-only (`127.0.0.1`) default, browser `Origin:` CSRF/DNS-rebinding block (`403`), `Cache-Control: no-store`, optional constant-time Bearer token (`PHYSPROOF_SITE_MCP_TOKEN`), master kill switch (`PHYSPROOF_SITE_MCP_ENABLED=false`), and strict content-directory path sandboxing.

- **Curated Swiss Monograph & Honest-Count Exhibition (`https://physproof.thisness.us`):**
  - **8 Distilled Flagship Papers (`/papers/*`):** KaTeX-typeset longform editions covering *AWARENESS A1–A4*, *Constructive Yang–Mills & the 3×3 Vault*, *Proof Indigestion*, *Tegmark Vericoding*, *P vs NP*, *Language of Thought (PNAS 2026)*, *376 Empirical Benchmarks*, and *It from Bit* — each with an explicit Honest Debt Manifest, clickable Lean 4 source anchors, and 1-click BibTeX citation export.
  - **30 Legacy Manuscripts Archive (`/papers/archive`):** Complete audited manifest catalog of all historical `Papers/` directories.
  - **10 Era Journal Chapters + Searchable 987-Session Chronicle (`/journal/*`) & 1,062-Session Playback Scrubber (`/live`):** Synchronized growth curves, honest-audit resets, and milestone replay running purely on static JSON.
  - **Three Observatory Scales (`/explore`, `/atlas`, `/argon`):** Instant 1,367-module explorer with static Lean source drawer, GPU-accelerated 2D Proof Atlas (`42,334` nodes / `177,746` edges), and 3D Argon WebGL2 + WebAssembly cosmos — all served with zero runtime Workers, zero KV, and zero external CDNs.

---

## AI Agent & MCP Integration

Connect any MCP-compatible coding agent (**Claude Code, Claude Desktop, Antigravity, Cursor, Codex, VS Code, Windsurf, or OpenAI Agents**) directly to this repository to inspect the formal Lean 4 corpus, verify Honest-Count claims, author new MDX papers/chapters, and run static builds.

### 1-Step MCP Connection

**Option A — Stdio MCP (Recommended · Zero Dependencies, No Background Server):**
```json
{
  "mcpServers": {
    "physproof-site": {
      "command": "python3",
      "args": ["/path/to/physproof-site/mcp/physproof_site_mcp.py"]
    }
  }
}
```

**Option B — Streamable HTTP MCP (`--http --port 18436`):**
```bash
python3 mcp/physproof_site_mcp.py --http --port 18436
```
```json
{
  "mcpServers": {
    "physproof-site": {
      "url": "http://127.0.0.1:18436/mcp"
    }
  }
}
```
For **VS Code** (`.vscode/mcp.json`), use `"servers": { "physproof-site": { "type": "http", "url": "http://127.0.0.1:18436/mcp" } }`, or print any client config automatically:
```bash
python3 mcp/physproof_site_mcp.py --print-config [http|stdio|claude|cursor|antigravity|codex|vscode]
```

### MCP Tools, Resources & Prompts

| Tool | Read-Only | Capabilities |
|---|---|---|
| `site_status` | Yes | Site metadata, live URL, content & Lean shard counts, build status, MCP status |
| `site_ledger` | Yes | Authoritative Honest Ledger metrics, epistemic breakdown, benchmarks, landmarks & dead ends |
| `site_search_corpus` | Yes | Fast search across 1,367 Lean modules/symbols, 987 sessions, papers, journal, or full Lean source |
| `site_read_lean_module` | Yes | Fetch full or line-sliced Lean 4 source & import/audit metadata from `public/data/lean-chunks/*.json` |
| `site_list_content` | Yes | List all Flagship Papers, Era Journal chapters, 30 Archive manuscripts, and all Astro routes |
| `site_read_content` | Yes | Read parsed YAML frontmatter, MDX body, heading outline, and Lean anchor links |
| `site_write_paper` | No | Create or update a Flagship MDX paper (`src/content/papers/`) with schema validation, KaTeX check & `dry_run` |
| `site_write_journal_chapter` | No | Create or update an Era Journal MDX chapter (`src/content/journal/`) with schema validation & `dry_run` |
| `site_validate_content` | Yes | Validate all MDX frontmatter, internal & Lean links, line bounds, KaTeX math balance, and 32+ JSON shards |
| `site_build` | No | Execute `npm run build` (or `extract` / `visualizers` / `all`) with structured exit code & logs |

- **4 Live Resources (`resources/read`):** `physproof-site://status`, `physproof-site://ledger`, `physproof-site://papers`, `physproof-site://journal`.
- **3 Built-In Prompts (`prompts/get`):** `draft-flagship-paper`, `audit-monograph-honesty`, `explore-lean-corpus`.

### What Your AI Agent Can Do (Example Prompts)

- **Verify Honest-Count claims against static Lean 4 shards (Read):** *"Cross-check our Yang–Mills flagship paper's line citations against `PhysProof.Targets.YangMillsMassGap` and verify the exact epistemic breakdown in the Honest Ledger."* → calls `site_read_content`, `site_read_lean_module`, and `site_ledger(section="epistemic")`.
- **Search across 1,367 Lean modules & 987 session logs (Read):** *"Find every session log and Lean declaration mentioning Strong Subadditivity or proof indigestion across the archive."* → calls `site_search_corpus`.
- **Author or revise a Flagship Paper with schema preview (Write + Guardrail):** *"Draft an updated MDX paper with KaTeX equations and Honest Debt Manifest, preview it with `dry_run: true`, then write it once Zod frontmatter and math balance pass."* → calls `site_write_paper(dry_run=true)` → `site_write_paper(dry_run=false)` (strict slug & content-directory sandbox prevents escaping `src/content/papers/`).
- **Publish an Era Journal chapter (Write):** *"Add a new Era Journal dispatch summarizing sessions 1050–1062 and link the corresponding Lean source anchors."* → calls `site_write_journal_chapter`.
- **Audit every link, KaTeX block & shard, then build `dist/` (Read + Write):** *"Validate all 18 MDX files, internal links, line bounds, and 32 Lean JSON chunks, then run a clean production `npm run build`."* → calls `site_validate_content` followed by `site_build`.

### Local REST API v1, OpenAPI 3.1 & Real-Time SSE

When running `--http --port 18436`, every capability is also available over standard JSON HTTP:

- **Discovery & Live Stream:** `GET /.well-known/agent.json`, `GET /openapi.json`, `GET /api/v1/status`, `GET /api/v1/ledger`, `GET /api/v1/search`, `GET /api/v1/lean`, `GET /api/v1/content`, `GET /api/v1/content/<collection>/<slug>`, `GET /api/v1/validate`, `GET /api/v1/events` (`text/event-stream` SSE).
- **Write & Build (`POST`):** `/api/v1/papers`, `/api/v1/journal`, `/api/v1/build`, `/api/v1/tool/<tool_name>`.

```bash
# Inspect site status & Honest Ledger epistemic counts
curl -s http://127.0.0.1:18436/api/v1/status
curl -s "http://127.0.0.1:18436/api/v1/ledger?section=epistemic"

# Read Lean 4 source directly from static CDN shards
curl -s "http://127.0.0.1:18436/api/v1/lean?module=PhysProof.Targets.YangMillsMassGap&start_line=520&end_line=555"

# Validate all 18 MDX files + 32 Lean chunks + /api/* JSON shards
curl -s http://127.0.0.1:18436/api/v1/validate

# Subscribe to live write & build SSE events
curl -N http://127.0.0.1:18436/api/v1/events
```

See [mcp/README.md](mcp/README.md) for full schemas, Bearer auth, and self-test instructions (`python3 mcp/physproof_site_mcp.py --self-test`).

---

## Architecture & Exhibition Surfaces

`physproof-site` builds to **100% static files (`dist/`)** deployed on Cloudflare Pages Free (`$0/mo`) — zero KV, zero Durable Objects, zero runtime Workers:

| Route | Surface | Backing Data |
|---|---|---|
| `/` | Swiss Monograph Home & Honest Ledger | `public/data/ledger.json` |
| `/papers`, `/papers/<slug>` | 8 Distilled Flagship Editions (MDX + KaTeX + BibTeX) | `src/content/papers/*.mdx` |
| `/papers/archive` | 30 Archived Legacy Manuscript Manifests | `public/data/papers-archive.json` |
| `/journal`, `/journal/<slug>` | 10 Era Chapters + 987-Session Searchable Chronicle | `src/content/journal/*.mdx` + `timeline-1062.json` |
| `/live` | 1,062-Session Static Playback Scrubber | `public/data/timeline-1062.json` |
| `/explore` | 1,367-Module Explorer + Static Lean Source Drawer | `modules-index.json` + 32 `lean-chunks/chunk-XX.json` |
| `/atlas` | 2D Polar Proof Atlas (`42,334` nodes, `177,746` edges) | `public/vendor/atlas.js` + `/api/atlas/*` + `static-api-shim.js` |
| `/argon` | 3D Argon WebGL2 + WebAssembly Verification Cosmos | `public/vendor/argon.js` + `/api/state` + `static-api-shim.js` |
| `/llms.txt`, `/sitemap.xml` | Web AI Agent Discovery & Search Indexing | `public/llms.txt`, `src/pages/sitemap.xml.ts` |

---

## Repository Layout

```text
physproof-site/
├── src/
│   ├── content.config.ts           # Strict Zod schemas for papers & journal MDX collections
│   ├── content/papers/             # 8 distilled Flagship Papers (*.mdx)
│   ├── content/journal/            # 10 Era Journal chapters & prover dispatches (*.mdx)
│   ├── components/                 # React 19 islands (ExplorerApp, LiveReplayApp, CommandSearch, CitationBox)
│   ├── layouts/                    # MonographLayout.astro (OpenGraph, theme toggle, self-hosted fonts)
│   ├── lib/ledger.ts               # Typed loaders for ledger.json & papers-archive.json
│   ├── pages/                      # Static Astro routes + sitemap.xml.ts
│   └── styles/global.css           # Tailwind CSS v4 Swiss editorial typography & tokens
├── public/
│   ├── data/                       # ledger.json, modules-index.json, timeline-1062.json, 32 lean-chunks/*.json
│   ├── api/                        # Pre-built static /api/atlas/*, state, events, intelligence, unified-validation
│   ├── atlas/ & argon/             # Harmonized static HTML shells for 2D Atlas & 3D Argon
│   ├── vendor/                     # Bundled atlas.js, argon.js & zero-KV static-api-shim.js
│   ├── fonts/                      # Self-hosted Crimson Pro, Source Sans 3 & JetBrains Mono woff2
│   ├── llms.txt                    # Live web AI discovery index (https://physproof.thisness.us/llms.txt)
│   └── _headers                    # Cloudflare Pages Content-Type, immutable caching & security headers
├── mcp/
│   ├── physproof_site_mcp.py       # Zero-dependency Python 3.9+ stdlib Stdio/HTTP MCP + REST + OpenAPI + SSE
│   └── README.md                   # MCP setup, schemas, curl recipes & guardrails
├── skills/
│   └── physproof-site/SKILL.md     # Portable cross-agent skill definition
├── scripts/
│   ├── extract-early.py            # Optional read-only extractor (PhysProof-early -> public/)
│   └── build-visualizers.mjs       # Optional esbuild bundler for 2D Atlas & 3D Argon
├── .github/workflows/
│   ├── ci.yml                      # Automated build, MCP self-test & zero-PII path check
│   └── deploy.yml                  # Automated Cloudflare Pages production deploy
├── llms.txt                        # Repo-root AI discovery index
├── AGENTS.md                       # Coding-agent quick orientation
├── SECURITY.md                     # Threat model & vulnerability reporting
├── CONTRIBUTING.md                 # Editorial honesty standards & PR checklist
└── LICENSE                         # MIT License (Copyright (c) 2026 Mischa)
```

---

## Quick Start

### Prerequisites

- **Node.js 20+ / 22 LTS** (for Astro 5 static build and dev server)
- **Python 3.9+** (optional, zero `pip` packages — for the MCP server, self-test, and optional data re-extraction)

### Build & Run Locally

```bash
git clone https://github.com/mischa-thisness/physproof-site.git
cd physproof-site

# Install dependencies
npm ci

# Start local Astro dev server (http://localhost:4321)
npm run dev

# Run isolated MCP & content validation self-test (zero mutation)
python3 mcp/physproof_site_mcp.py --self-test

# Build full static exhibition -> dist/
npm run build

# Preview production build locally
npm run preview
```

---

## Configuration & Data Pipelines

All static data shards in `public/data/` and `public/api/` are pre-generated and checked in so `npm run build` works completely standalone with no external corpus required.

If you also hold a local checkout of the archived `PhysProof-early` corpus and want to regenerate shards or re-bundle the visualizers, configure paths via environment variables (portable relative defaults are used if unset):

| Environment Variable | Default | Purpose |
|---|---|---|
| `PHYSPROOF_SITE_DIR` | Repository root | Target `physproof-site` checkout for scripts and MCP server |
| `PHYSPROOF_EARLY_DIR` | `../PhysProof-early` | Read-only archived corpus directory for `extract-early.py` & `build-visualizers.mjs` |
| `PHYSPROOF_KV_BACKUP_DIR` | *(unset / optional)* | Optional directory containing archived `current-state.json` snapshot |
| `PHYSPROOF_SITE_MCP_TOKEN` | *(unset / loopback-only)* | Optional Bearer token required for remote HTTP MCP/REST clients |
| `PHYSPROOF_SITE_MCP_ENABLED` | `true` | Master kill switch (`false` returns `503 mcp_disabled`) |
| `PHYSPROOF_SITE_MCP_URL` | *(unset / direct local)* | Optional HTTP MCP URL to proxy to when running in stdio mode |

```bash
# Optional: re-extract static JSON & Lean chunks (strictly read-only on PhysProof-early)
PHYSPROOF_EARLY_DIR=../PhysProof-early python3 scripts/extract-early.py

# Optional: re-bundle 2D Proof Atlas & 3D Argon visualizers
PHYSPROOF_EARLY_DIR=../PhysProof-early node scripts/build-visualizers.mjs
```

---

## Security Model

- **100% Static Production Site:** `https://physproof.thisness.us` runs zero server-side code, zero cookies, and zero runtime databases, with `X-Content-Type-Options: nosniff` and `Referrer-Policy: strict-origin-when-cross-origin` enforced via `public/_headers`.
- **Loopback-Only Local MCP Server:** `mcp/physproof_site_mcp.py --http` binds strictly to `127.0.0.1:18436` by default and refuses non-loopback binds unless `PHYSPROOF_SITE_MCP_TOKEN` (or `--token`) is configured.
- **Browser CSRF / DNS-Rebinding Defense:** All HTTP MCP, REST, and SSE endpoints reject any request carrying a browser `Origin:` header (`403 browser_origin_forbidden`) and return `Cache-Control: no-store`.
- **Strict Content Sandbox & Constant-Time Auth:** Write tools validate slugs against `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved paths stay inside `src/content/papers/` or `src/content/journal/`. Token verification uses `hmac.compare_digest`, and secrets are automatically redacted from JSON payloads.

---

## Documentation

- [mcp/README.md](mcp/README.md) — MCP stdio & Streamable HTTP setup, 10 tools, 4 resources, 3 prompts, REST/SSE API, and guardrails.
- [llms.txt](llms.txt) & [public/llms.txt](public/llms.txt) — Machine-readable discovery indices for coding agents and web LLMs.
- [AGENTS.md](AGENTS.md) — Concise workspace reference for autonomous coding agents.
- [skills/physproof-site/SKILL.md](skills/physproof-site/SKILL.md) — Drop-in portable AI agent skill.
- [SECURITY.md](SECURITY.md) — Security policy, trust boundaries, and vulnerability reporting.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Honest-Count editorial standards and contribution checklist.
- [LICENSE](LICENSE) — MIT License.
