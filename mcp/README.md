# MCP & AI Agent Integration (`physproof-site` v2.1.0)

`physproof-site` ships with a **zero-dependency, Python 3.9+ stdlib AI-native control plane** (`mcp/physproof_site_mcp.py`) that gives autonomous agents full read, search, Lean-source inspection, schema-validated MDX authoring, content auditing, and static-build execution over:

- **Universal Stdio MCP (Default):** `npm run mcp`, or `python3 mcp/physproof_site_mcp.py` (`python` / `py -3` on Windows); macOS / Windows / Linux, zero `pip` installs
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

`command` must name a Python 3.9+ interpreter: `python3` on macOS/Linux, usually `python` or `py` on Windows (where `python3` is often missing or the Store stub). `npm run -s mcp -- --print-config claude` prints this block with the absolute path of the interpreter that ran it, which works on every OS.

### Option B — Streamable HTTP MCP + REST + SSE

Start the local HTTP server:

```bash
npm run mcp:http   # = python mcp/physproof_site_mcp.py --http --port 18436, via scripts/py.mjs
```

The HTTP listener always requires `Authorization: Bearer <token>`. If no token is configured (`PHYSPROOF_SITE_MCP_TOKEN`, `--token-file <file>`, `agent_remote_token` in `~/.config/physproof-site/config.json`, or the deprecated `--token`, whose value shows up in the process list), the server generates a random one on first start, stores it in `~/.config/physproof-site/http-token` (user-only file) and prints that path, not the value. Stdio proxy mode (`PHYSPROOF_SITE_MCP_URL`) reads the same file automatically.

Connect from **Antigravity, Cursor, Claude Code, Codex, Windsurf, or OpenAI Agents SDK**:

```json
{
  "mcpServers": {
    "physproof-site": {
      "url": "http://127.0.0.1:18436/mcp",
      "headers": { "Authorization": "Bearer <your-token>" }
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
      "url": "http://127.0.0.1:18436/mcp",
      "headers": { "Authorization": "Bearer <your-token>" }
    }
  }
}
```

Generate ready-to-paste configs for any client:

```bash
npm run -s mcp -- --print-config [http|stdio|claude|cursor|antigravity|codex|vscode]
```

*(Set `PHYSPROOF_SITE_MCP_URL=http://127.0.0.1:18436` if you want stdio mode to proxy to a running HTTP instance. Once it is set, stdio mode never runs a call locally: if the remote is unreachable, times out or fails, the client gets a JSON-RPC `-32000 proxy_unavailable` error for that request. Plain `http://` is only accepted for loopback hosts; use `https://` for anything else.)*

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
| `site_validate_content` | Yes | Audit all MDX schemas, honest-debt consistency (verdict vs. `debtSummary`, anchor module verdicts, archive manifest), internal & Lean `/explore?module=...&line=...` links, line bounds, declaration lines (an anchor or link whose text or matching ledger entry names a declaration must land within 3 lines of its header: `anchor_line_mismatch` / `link_line_mismatch` / `ledger_line_mismatch`; unnamed lines outside any declaration are warned about), KaTeX delimiter balance, and all 32+ JSON data shards |
| `site_build` | No | Execute `npm run build` (or optional `extract` / `visualizers` / `all`) with structured exit code, duration, stdout/stderr tails, and SSE events; refuses to run without `confirm: true` |

#### Frontmatter parsing, validation and updates

- **Parser:** the stdlib YAML reader handles what MDX frontmatter uses: nested block mappings and lists, quoted and plain scalars (also over several lines), literal and folded block scalars (`|`, `|-`, `|+`, `>`, `>-`, `>+`), flow lists (`[a, "b, c"]`), and full-line or trailing `# comments`. Anchors, aliases, tags, duplicate keys and multi-line flow collections are reported as `frontmatter_parse` errors instead of being misread.
- **One schema source:** frontmatter is validated against the JSON Schemas that `astro sync` / `astro build` generate from the Zod schemas in `src/content.config.ts` (`.astro/collections/*.schema.json`), and the `site_write_paper` / `site_write_journal_chapter` fields, types and required lists in `tools/list` are derived from them. Without a build the server uses the committed copy in `mcp/content-schemas/`, so it still needs no `node_modules`. After changing the Zod schema run `npm run mcp:sync-schemas` (`astro sync`, then `--sync-schemas`) and commit the copy; the self-test fails, and `site_validate_content` warns (`schema_snapshot_drift`), while the two differ. `site_validate_content` reports the schema it used in `schema_sources`. The honest-debt `superRefine` rules are not expressible in JSON Schema and stay mirrored in Python.
- **Schema errors vs. authoring warnings:** `schema` errors follow the Zod types in `src/content.config.ts` (for example `order: 1.5`, an empty string or an empty `anchorModules` list are valid, `line: null` is not). Editorial rules Zod does not enforce (blank text, no anchors, a non-whole anchor line, `sessionEnd` before `sessionStart`) are `authoring` warnings in `site_validate_content`; the write tools refuse to author such content.
- **Updates (`overwrite: true`):** the keys a write tool manages are replaced by the call, and an optional managed key you omit (for example `shelfTopic`) is removed. Any other frontmatter key in the existing file is kept and written after the managed keys (`unknown_key` warnings point out keys the schema does not define, which Astro ignores). YAML comments are not kept; the response warns when an update drops them or removes a key. A file whose frontmatter cannot be parsed is never rewritten (`existing_frontmatter_unparseable`): fix it by hand first.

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
npm run mcp:http

# Every request needs the Bearer token (generated file shown; or use $PHYSPROOF_SITE_MCP_TOKEN)
AUTH="Authorization: Bearer $(cat ~/.config/physproof-site/http-token)"

# Inspect Agent Manifest & OpenAPI 3.1 schema
curl -s -H "$AUTH" http://127.0.0.1:18436/.well-known/agent.json
curl -s -H "$AUTH" http://127.0.0.1:18436/openapi.json

# Read Honest Ledger & validate all 18 MDX files + 32 Lean chunks
curl -s -H "$AUTH" http://127.0.0.1:18436/api/v1/ledger?section=epistemic
curl -s -H "$AUTH" http://127.0.0.1:18436/api/v1/validate

# Search modules & fetch Lean 4 source lines directly from static shards
curl -s -H "$AUTH" "http://127.0.0.1:18436/api/v1/search?q=StonesTheorem&scope=modules"
curl -s -H "$AUTH" "http://127.0.0.1:18436/api/v1/lean?module=PhysProof.Targets.YangMillsMassGap&start_line=520&end_line=560"

# Subscribe to real-time write/build SSE events
curl -N -H "$AUTH" http://127.0.0.1:18436/api/v1/events
```

---

## Security Guardrails & Verification

- **Loopback-Only by Default (`127.0.0.1:18436`):** Refuses to start on non-loopback hosts (`0.0.0.0`, LAN, Tailscale) unless a Bearer token (`PHYSPROOF_SITE_MCP_TOKEN` or `--token-file`) of at least 32 characters is explicitly configured and the listener uses TLS (`--tls-cert`/`--tls-key`) or was started with `--insecure-plain-http`.
- **Mandatory Constant-Time Bearer Auth:** Every HTTP request needs `Authorization: Bearer <token>`, verified with `hmac.compare_digest` (configured via `PHYSPROOF_SITE_MCP_TOKEN`, `--token-file`, the deprecated `--token`, or `~/.config/physproof-site/config.json` -> `agent_remote_token`; otherwise generated into `~/.config/physproof-site/http-token`). Missing or wrong tokens get `401 unauthorized` before any work is done.
- **DNS-Rebinding Protection (Host check):** The `Host` header must be `127.0.0.1:<port>`, `localhost:<port>`, `[::1]:<port>`, the bind host, or a name listed in `PHYSPROOF_SITE_MCP_ALLOWED_HOSTS` (comma-separated); anything else gets `421 invalid_host`.
- **Browser CSRF Protection:** Requests carrying an `Origin:` header (`403 browser_origin_forbidden`) or a `Sec-Fetch-Site` value other than `none` (`403 browser_fetch_forbidden`, which also covers no-cors GETs) are rejected, and `POST` bodies must be `Content-Type: application/json` (`415`). Responses carry `Cache-Control: no-store`.
- **Resource Limits:** Sockets time out after 30 s, `POST` bodies need a `Content-Length` header (chunked uploads get `411 length_required`), at most 8 SSE subscribers are served at once (`503 too_many_subscribers`), and at most 2 full `/api/v1/validate` or `scope=lean_source` searches run concurrently (`429 busy`). Only one `site_build` runs at a time (`build_in_progress`), and a step that hits `timeout_seconds` has its whole process tree killed. Validator messages use repository-relative paths.
- **IPv6 & Port Ownership:** `--host ::1` (or `[::1]`) binds an IPv6 loopback listener. On Windows the port is bound with `SO_EXCLUSIVEADDRUSE`, so a second instance fails to start instead of sharing the port.
- **Private Token Storage:** On macOS/Linux a group/world-readable `config.json` keeps its settings but its `agent_remote_token` is ignored with a warning (`chmod 600` fixes it); on Windows leave the folder's default user-only ACL in place. `site_build` stdout/stderr tails are masked by value (the server's token and common credential formats).
- **Audit Trail on stderr:** Every MDX write and every `site_build` run prints one line `[physproof-site] audit {...}` to stderr (JSON with `event`, `collection`, `slug`, `file`, `action`, `bytes`, `sha256_before`/`sha256_after`, or the build `target`, `ok` and per-step `exit_code`). Redirect stderr to a file to keep a durable record of agent changes; the SSE stream is in-memory only.
- **Master Kill Switch:** Set `PHYSPROOF_SITE_MCP_ENABLED=false` (or `"agent_mcp_enabled": false` in `~/.config/physproof-site/config.json`) to disable all endpoints (`503 mcp_disabled`).
- **Write + Build Is Code Execution:** MDX `import`/`export` and `{...}` expressions run in Node during `astro build`, and raw HTML ships to visitors. Treat anyone who can call the write tools plus `site_build` as able to run code as you; never expose the server to untrusted callers.
- **Strict Path Sandbox:** Write tools enforce slug regex `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved target paths remain strictly inside `src/content/papers/` or `src/content/journal/`.
- **MDX Body Filter:** Bodies may contain Markdown and KaTeX only: no `import`/`export`, no `{...}` outside `$...$` / `$$...$$` math (write literal braces as `&#123;` / `&#125;`), only allowlisted tags (`div`, `span`, `p`, `em`, `strong`, `b`, `i`, `code`, `sub`, `sup`, `small`, `br`, `blockquote`, `ul`, `ol`, `li`) with at most `class="..."`, and only relative, `http`, `https` or `mailto` links. `site_validate_content` reports violations in existing files as `unsafe_mdx`.
- **Data Pipelines Opt-In:** `site_build(target="extract" | "visualizers" | "all")` runs code from the `PhysProof-early` checkout and rewrites `public/`; it is refused unless the server is started with `PHYSPROOF_SITE_ALLOW_PIPELINES=1`. `target="build"` needs no opt-in.
- **Vendor Bundle Hashes:** `site_validate_content` checks `public/vendor/*.js` against `public/vendor/PROVENANCE.json`, which `scripts/build-visualizers.mjs` rewrites on every bundle build.
- **No Silent Overwrites & Gated Build:** `overwrite` defaults to `false`, and `site_build` requires `confirm: true`. Write tools and `site_build` carry `destructiveHint: true` / `idempotentHint: false` annotations so clients ask before calling them. Build subprocesses receive a minimal environment, not the server's secrets.
- **Isolated Self-Test (Zero Repo Mutation):**

```bash
npm run mcp:test   # or: python3 mcp/physproof_site_mcp.py --self-test (python / py -3 on Windows)
npm run test:py    # unittest suite in mcp/tests (includes the self-test); what CI runs
```

  The self-test runs every check and reports each failure before exiting 1. `mcp/tests/` adds stdlib `unittest` cases: frontmatter parse/serialize round-trips over every committed MDX file, malformed arguments, the stdio loop with `null` and string arguments, and `site_ledger` output types.
