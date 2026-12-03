# MCP & AI Agent Integration (`physproof-site` v2.0.0)

`physproof-site` ships with a **zero-dependency, Python 3.9+ stdlib AI-native control plane** (`mcp/physproof_site_mcp.py`) that gives autonomous agents full read, search, Lean-source inspection, schema-validated MDX authoring, content auditing, and static-build execution over:

- **Universal Stdio MCP (Default):** `python3 mcp/physproof_site_mcp.py` (macOS / Windows / Linux, zero `pip` installs)
- **Streamable HTTP MCP:** `POST http://127.0.0.1:18436/mcp` (JSON-RPC 2.0, MCP protocol versions `2024-11-05` through `2026-01-26`)
- **Local REST API v1 + OpenAPI 3.1:** `GET http://127.0.0.1:18436/openapi.json` & `/api/v1/*`
- **Live Server-Sent Events (SSE):** `GET http://127.0.0.1:18436/api/v1/events`
- **Agent Discovery Manifest:** `GET http://127.0.0.1:18436/.well-known/agent.json`

---

## 1-Step Client Setup

### Option A — Stdio MCP (Recommended · Zero Running Daemon Needed)

Works out of the box with **Claude Desktop, Claude Code, Antigravity, Cursor, Codex, and Windsurf**:

```json
{
  "mcpServers": {
    "physproof-site": {
      "command": "python3",
      "args": ["/absolute/path/to/physproof-site/mcp/physproof_site_mcp.py"]
    }
  }
}
```

### Option B — Streamable HTTP MCP + REST + SSE

Start the local HTTP server:

```bash
python3 mcp/physproof_site_mcp.py --http --port 18436
```

Connect from **Antigravity, Cursor, Claude Code, Codex, Windsurf, or OpenAI Agents SDK**:

```json
{
  "mcpServers": {
    "physproof-site": {
      "url": "http://127.0.0.1:18436/mcp"
    }
  }
}
```

**VS Code (`.vscode/mcp.json`):**

```json
{
  "servers": {
    "physproof-site": {
      "type": "http",
      "url": "http://127.0.0.1:18436/mcp"
    }
  }
}
```

Generate ready-to-paste configs for any client:

```bash
python3 mcp/physproof_site_mcp.py --print-config [http|stdio|claude|cursor|antigravity|codex|vscode]
```

*(Set `PHYSPROOF_SITE_MCP_URL=http://127.0.0.1:18436` if you want stdio mode to proxy to a running HTTP instance.)*

---

## MCP Capabilities

### 10 Intent-Shaped Read & Write Tools (with Annotations & `structuredContent`)

| Tool | Read-Only | Purpose |
|---|---|---|
| `site_status` | Yes | Site metadata, live URL, content counts (papers, archive, journal, sessions, Lean modules & chunks), build state, MCP status |
| `site_ledger` | Yes | Authoritative Honest Ledger (`public/data/ledger.json`): headline metrics, epistemic breakdown, benchmarks, phases, landmarks, dead ends |
| `site_search_corpus` | Yes | Fast search across 1,367 Lean modules/symbols, 987 session logs, Flagship + Legacy papers, Era Journal chapters, or full Lean source (`scope="lean_source"`) |
| `site_read_lean_module` | Yes | Fetch full or line-sliced Lean 4 source code + import/audit metadata directly from the 32 sharded `public/data/lean-chunks/*.json` files |
| `site_list_content` | Yes | List all Flagship Papers, Era Journal chapters, Legacy Archive manifests, and all static + dynamic Astro routes |
| `site_read_content` | Yes | Read parsed YAML frontmatter, raw MDX body, heading outline, and Lean anchor links for any paper or journal chapter |
| `site_write_paper` | No | Create or update a Flagship MDX paper in `src/content/papers/` with Zod-matching frontmatter validation, honest-debt consistency rules, KaTeX check, MDX code filter, path-traversal guard, and `dry_run` preview (replacing an existing slug needs `overwrite: true`) |
| `site_write_journal_chapter` | No | Create or update an Era Journal MDX chapter in `src/content/journal/` with strict schema validation, KaTeX check, MDX code filter, and `dry_run` preview (replacing an existing slug needs `overwrite: true`) |
| `site_validate_content` | Yes | Audit all MDX schemas, honest-debt consistency (verdict vs. `debtSummary`, anchor module verdicts, archive manifest), internal & Lean `/explore?module=...&line=...` links, line bounds, KaTeX delimiter balance, and all 32+ JSON data shards |
| `site_build` | No | Execute `npm run build` (or optional `extract` / `visualizers` / `all`) with structured exit code, duration, stdout/stderr tails, and SSE events; refuses to run without `confirm: true` |

### 4 Live Resources (`resources/read`)

- `physproof-site://status` — Full site metadata, content counts, and build state JSON
- `physproof-site://ledger` — Authoritative Honest Ledger JSON (`public/data/ledger.json`)
- `physproof-site://papers` — Combined Flagship Papers & 30 Legacy Archive catalog JSON
- `physproof-site://journal` — Curated Era Journal chapters catalog JSON

### 3 Built-In Prompts (`prompts/get`)

- `draft-flagship-paper` (`topic`, optional `legacy_slug`) — Grounded monograph drafting workflow enforcing Honest-Count disclosure, Lean anchor verification, and `dry_run` preview
- `audit-monograph-honesty` (optional `slug`) — Cross-check prose, verdicts, and line numbers against `site_ledger`, `site_validate_content`, and `site_read_lean_module`
- `explore-lean-corpus` (`query`) — Guided multi-source exploration across the 1,367 archived Lean 4 modules, 987 sessions, and 8 flagship editions

---

## REST API v1, OpenAPI 3.1 & Live SSE Examples

```bash
# Start HTTP server
python3 mcp/physproof_site_mcp.py --http --port 18436

# Inspect Agent Manifest & OpenAPI 3.1 schema
curl -s http://127.0.0.1:18436/.well-known/agent.json
curl -s http://127.0.0.1:18436/openapi.json

# Read Honest Ledger & validate all 18 MDX files + 32 Lean chunks
curl -s http://127.0.0.1:18436/api/v1/ledger?section=epistemic
curl -s http://127.0.0.1:18436/api/v1/validate

# Search modules & fetch Lean 4 source lines directly from static shards
curl -s "http://127.0.0.1:18436/api/v1/search?q=StonesTheorem&scope=modules"
curl -s "http://127.0.0.1:18436/api/v1/lean?module=PhysProof.Targets.YangMillsMassGap&start_line=520&end_line=560"

# Subscribe to real-time write/build SSE events
curl -N http://127.0.0.1:18436/api/v1/events
```

---

## Security Guardrails & Verification

- **Loopback-Only by Default (`127.0.0.1:18436`):** Refuses to start on non-loopback hosts (`0.0.0.0`, LAN, Tailscale) unless a Bearer token (`PHYSPROOF_SITE_MCP_TOKEN` or `--token`) is configured.
- **Browser CSRF / DNS-Rebinding Protection:** Every HTTP endpoint rejects requests containing an `Origin:` header with `403 browser_origin_forbidden` and returns `Cache-Control: no-store`.
- **Constant-Time Bearer Auth:** Optional `Authorization: Bearer <token>` verified with `hmac.compare_digest` (configurable via `PHYSPROOF_SITE_MCP_TOKEN`, `--token`, or `~/.config/physproof-site/config.json` -> `agent_remote_token`).
- **Master Kill Switch:** Set `PHYSPROOF_SITE_MCP_ENABLED=false` (or `"agent_mcp_enabled": false` in `~/.config/physproof-site/config.json`) to disable all endpoints (`503 mcp_disabled`).
- **Write + Build Is Code Execution:** MDX `import`/`export` and `{...}` expressions run in Node during `astro build`, and raw HTML ships to visitors. Treat anyone who can call the write tools plus `site_build` as able to run code as you; never expose the server to untrusted callers.
- **Strict Path Sandbox:** Write tools enforce slug regex `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved target paths remain strictly inside `src/content/papers/` or `src/content/journal/`.
- **MDX Body Filter:** Bodies may contain Markdown and KaTeX only: no `import`/`export`, no `{...}` outside `$...$` / `$$...$$` math (write literal braces as `&#123;` / `&#125;`), only allowlisted tags (`div`, `span`, `p`, `em`, `strong`, `b`, `i`, `code`, `sub`, `sup`, `small`, `br`, `blockquote`, `ul`, `ol`, `li`) with at most `class="..."`, and only relative, `http`, `https` or `mailto` links. `site_validate_content` reports violations in existing files as `unsafe_mdx`.
- **Data Pipelines Opt-In:** `site_build(target="extract" | "visualizers" | "all")` runs code from the `PhysProof-early` checkout and rewrites `public/`; it is refused unless the server is started with `PHYSPROOF_SITE_ALLOW_PIPELINES=1`. `target="build"` needs no opt-in.
- **Vendor Bundle Hashes:** `site_validate_content` checks `public/vendor/*.js` against `public/vendor/PROVENANCE.json`, which `scripts/build-visualizers.mjs` rewrites on every bundle build.
- **No Silent Overwrites & Gated Build:** `overwrite` defaults to `false`, and `site_build` requires `confirm: true`. Write tools and `site_build` carry `destructiveHint: true` / `idempotentHint: false` annotations so clients ask before calling them. Build subprocesses receive a minimal environment, not the server's secrets.
- **Isolated Self-Test (Zero Repo Mutation):**

```bash
python3 mcp/physproof_site_mcp.py --self-test
```
