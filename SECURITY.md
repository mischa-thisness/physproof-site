# Security Policy

## Scope

`physproof-site` consists of two distinct surfaces with explicit trust boundaries:

1. **Static Public Exhibition (`https://physproof.thisness.us`):**
   - 100% static HTML, CSS, JavaScript, WebAssembly, and pre-sharded JSON served from Cloudflare Pages CDN.
   - Zero server-side runtime database, zero user authentication, zero KV/Durable Objects, zero telemetry cookies.
   - HTTP hardening headers (`X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`) are declared in `public/_headers`.

2. **Local AI-Native MCP / REST / SSE Server (`mcp/physproof_site_mcp.py`):**
   - **Loopback-Only Default:** `--http` binds strictly to `127.0.0.1:18436` by default and refuses non-loopback binds (`0.0.0.0`, LAN, or Tailscale interfaces) unless a Bearer token (`PHYSPROOF_SITE_MCP_TOKEN` or `--token`) is explicitly configured.
   - **Browser CSRF & DNS-Rebinding Defense:** Every HTTP endpoint rejects any request carrying a browser `Origin:` header with `403 browser_origin_forbidden` and responds with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
   - **Constant-Time Token Verification:** When `PHYSPROOF_SITE_MCP_TOKEN` (or `agent_remote_token` in `~/.config/physproof-site/config.json`) is set, `Authorization: Bearer <token>` is verified with `hmac.compare_digest`.
   - **Master Kill Switch:** Setting `PHYSPROOF_SITE_MCP_ENABLED=false` (or `"agent_mcp_enabled": false` in `~/.config/physproof-site/config.json`) immediately disables all MCP and REST operations (`503 mcp_disabled`).
   - **Write + Build Is Code Execution:** MDX is code. `import`/`export` statements and `{...}` expressions in an `.mdx` file run in Node during `astro build`, and raw HTML is emitted verbatim into the published pages. Anyone who can call the write tools and then `site_build` (an agent steered by prompt injection, or a local process reaching the HTTP listener) can run code as the developer, and a committed payload would run again in CI and ship to visitors. The guards below narrow this surface; they do not make the write tools safe to expose to untrusted callers.
   - **Strict Path Sandbox:** Write tools (`site_write_paper`, `site_write_journal_chapter`) restrict slugs to `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved paths remain strictly inside `src/content/papers/` or `src/content/journal/`.
   - **MDX Body Filter:** Write tools accept Markdown and KaTeX only. They reject `import`/`export`, `{...}` outside `$...$`/`$$...$$` math, any tag other than a small allowlist (`div`, `span`, `p`, `em`, `strong`, `code`, lists, `sub`/`sup`, ...) with at most a plain `class="..."` attribute, and link schemes other than relative, `http`, `https` and `mailto`. `site_validate_content` applies the same rules to every MDX file on disk (`unsafe_mdx` errors).
   - **No Silent Overwrites:** `overwrite` defaults to `false`; replacing an existing paper or chapter needs `overwrite: true`.
   - **Gated Build:** `site_build` refuses to run unless the call carries `confirm: true` (MCP clients should only send it after the user approved the build). The write tools and `site_build` are annotated `destructiveHint: true`, `idempotentHint: false` so annotation-aware clients prompt for approval.
   - **Pipelines Are Opt-In:** `site_build` targets `extract`, `visualizers` and `all` execute code from the `PhysProof-early` checkout (`PHYSPROOF_EARLY_DIR`) and rewrite `public/data`, `public/api` and `public/vendor`. They are refused unless the server itself was started with `PHYSPROOF_SITE_ALLOW_PIPELINES=1`; no tool argument can enable them.
   - **Vendored Bundle Provenance:** `public/vendor/atlas.js` and `argon.js` are minified builds of sources that live outside this repository. `scripts/build-visualizers.mjs` records the source commit and the sha256 of every input and output in `public/vendor/PROVENANCE.json`, and `site_validate_content` (run by the CI self-test) fails if a bundle no longer matches its recorded hash.
   - **Secret Redaction & No Shell Injection:** Any token/secret keys are automatically redacted from JSON outputs, and `site_build` invokes `npm`/`node`/`python` via argument arrays without shell interpolation, with a minimal environment (`PATH`, home/temp/locale and Windows system variables, `PHYSPROOF_*_DIR`) instead of the server's full environment.

## Supported Versions

Security fixes are applied directly to the `main` branch.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, a path-traversal bypass in the MCP server, XSS in the static exhibition, or credential exposure):

1. **Please do not open a public GitHub issue** with exploit details.
2. Report privately via **GitHub Security Advisories** (`https://github.com/mischa-thisness/physproof-site/security/advisories/new`).
3. Include a minimal reproduction, affected file/endpoint, and impact assessment.

Reports are typically acknowledged within 72 hours.
