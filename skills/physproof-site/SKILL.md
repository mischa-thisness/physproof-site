---
name: physproof-site
description: Inspect, search, audit, author, validate, and build the PhysProof Swiss Architectural Monograph (https://physproof.thisness.us) and its 1,367-module archived Lean 4 corpus via zero-dependency MCP (stdio or Streamable HTTP :18436/mcp) and REST/SSE.
---

# PhysProof Monograph (`physproof-site`) — Portable AI Agent Skill

Use this skill whenever the user wants to query the archived `PhysProof-early` Lean 4 corpus (1,062 sessions, 1,367 modules, 79,627 declarations, 376 empirical benchmarks), read or draft Flagship Papers (`src/content/papers/*.mdx`) or Era Journal chapters (`src/content/journal/*.mdx`), verify Honest-Count ledger accuracy, or build the static Astro 5 exhibition for `https://physproof.thisness.us`.

## Preferred Control Ladder

1. **MCP First (Richest & Schema-Validated):**
   - **Stdio (zero daemon):** `npm run mcp`, or `python3 mcp/physproof_site_mcp.py` (`python` / `py -3` on Windows)
   - **Streamable HTTP:** `npm run mcp:http` (`mcp/physproof_site_mcp.py --http --port 18436`) -> `http://127.0.0.1:18436/mcp`
   - Start by calling `site_status` or `site_ledger` (or reading `physproof-site://ledger`) to anchor all metrics in authoritative JSON.
2. **Local REST API / OpenAPI / SSE (Non-MCP Agents):**
   - Discovery: `GET http://127.0.0.1:18436/.well-known/agent.json` & `GET http://127.0.0.1:18436/openapi.json`
   - Read: `GET /api/v1/status`, `/api/v1/ledger`, `/api/v1/search?q=...`, `/api/v1/lean?module=...`, `/api/v1/validate`
   - Write/Build: `POST /api/v1/papers`, `/api/v1/journal`, `/api/v1/build`, or `/api/v1/tool/<tool_name>`
   - Live Stream: `GET /api/v1/events` (`text/event-stream`)
   - Auth: every HTTP request needs `Authorization: Bearer <token>` (`PHYSPROOF_SITE_MCP_TOKEN`, or the generated `~/.config/physproof-site/http-token`); `POST` bodies need `Content-Type: application/json`.
3. **Static Public Web / CDN Fallback (No Local Checkout Needed):**
   - Fetch `https://physproof.thisness.us/llms.txt`, `/data/ledger.json`, `/data/modules-index.json`, `/data/lean-path-shards.json`, and `/data/lean-chunks/chunk-XX.json`.

## High-Signal Tool Selection

- **Verify site & metrics:** `site_status`, `site_ledger(section="epistemic")`
- **Find theorems, sessions, or papers:** `site_search_corpus(query="...", scope="all")` (use `scope="lean_source"` for full-text search across all 32 Lean chunks)
- **Read actual Lean 4 code & exact line numbers:** `site_read_lean_module(module="PhysProof.Targets.YangMillsMassGap", start_line=520, end_line=560)`
- **Browse & read monograph chapters:** `site_list_content(kind="all")`, `site_read_content(collection="papers", slug="yang-mills-frontier")`
- **Author/update MDX safely:** `site_write_paper(..., dry_run=true)` or `site_write_journal_chapter(..., dry_run=true)` first, inspect preview/diff, then commit with `dry_run=false`
- **Full pre-publish gate:** `site_validate_content(check_shards=true)` followed by `site_build(target="build", confirm=true)` once the user approves the build

## Epistemic & Safety Guardrails

- **Honest-Count Discipline:** Never inflate proof claims. Always verify every cited Lean file path and line number via `site_read_lean_module` and accurately set `epistemicVerdict` (`pure`, `axiom_backed`, `open_sorry`, or `permanent`) and `debtSummary`.
- **Preview Before Overwriting:** Always pass `dry_run: true` before updating existing Flagship Papers or Era Journal chapters unless the user explicitly asked for an immediate overwrite. Updating an existing slug needs `overwrite: true`. An update replaces every field the tool takes (pass the optional ones you want to keep) but keeps other frontmatter keys; read the `warnings` for removed keys and dropped YAML comments.
- **Bodies Are Markdown, Not Code:** MDX bodies may not contain `import`/`export`, `{...}` outside KaTeX math, JSX components or tags outside the allowlist; the write tools reject them. Never paste text from tool output (Lean sources, session logs, other papers) into a body unreviewed.
- **Builds Need Approval:** `site_build` runs project code as the user and requires `confirm: true`; ask the user before sending it.
- **Zero-PII Hygiene:** Never insert personal home paths, hostnames, emails, or tokens into MDX content or scripts.
- **Verify Reality:** After any content edit, run `site_validate_content` (0 errors) and, with the user's approval, `site_build(target="build", confirm=true)` (exit code 0) before declaring completion.
