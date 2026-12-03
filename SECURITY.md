# Security Policy

## Scope

`physproof-site` consists of two distinct surfaces with explicit trust boundaries:

1. **Static Public Exhibition (`https://physproof.thisness.us`):**
   - 100% static HTML, CSS, JavaScript, WebAssembly, and pre-sharded JSON served from Cloudflare Pages CDN.
   - Zero server-side runtime database, zero user authentication, zero KV/Durable Objects, zero telemetry cookies.
   - HTTP hardening headers are declared in `public/_headers`: `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Strict-Transport-Security` (1 year, includeSubDomains), `X-Frame-Options: SAMEORIGIN`, a `Permissions-Policy` that disables camera, microphone, geolocation, payment and USB, and an enforced CSP limited to `frame-ancestors`/`base-uri`/`object-src`/`form-action`. The full CSP (`script-src` with sha256 hashes of every inline script, `wasm-unsafe-eval` for Argon) currently ships as `Content-Security-Policy-Report-Only`; `npm run check:csp` (run in CI after the build) fails when an inline script is missing from it, and `node scripts/check-csp.mjs --write` regenerates the hashes.

2. **Local AI-Native MCP / REST / SSE Server (`mcp/physproof_site_mcp.py`):**
   - **Loopback-Only Default:** `--http` binds strictly to `127.0.0.1:18436` by default and refuses non-loopback binds (`0.0.0.0`, LAN, or Tailscale interfaces) unless a Bearer token (`PHYSPROOF_SITE_MCP_TOKEN` or `--token-file`) of at least 32 characters is explicitly configured. Non-loopback listeners must also use TLS (`--tls-cert`/`--tls-key`) or be started with `--insecure-plain-http`, which is meant only for networks that already encrypt traffic (Tailscale/WireGuard).
   - **Mandatory Bearer Token:** Every HTTP request must carry `Authorization: Bearer <token>`, verified with `hmac.compare_digest`. The token comes from `PHYSPROOF_SITE_MCP_TOKEN`, `--token-file`, `agent_remote_token` in `~/.config/physproof-site/config.json` or the deprecated `--token` (which warns, because argv is visible in the process list); if none is set, `--http` generates a random token into `~/.config/physproof-site/http-token` (a user-only file) and prints the path, never the value. Unauthenticated requests get `401` before any work is done, so a web page cannot trigger validation, search or SSE work.
   - **DNS-Rebinding Defense:** The `Host` header must name the listener (`127.0.0.1`, `localhost`, `[::1]` or the bind host, with the listening port, plus any names in `PHYSPROOF_SITE_MCP_ALLOWED_HOSTS`); other values get `421 invalid_host`.
   - **Browser CSRF Defense:** Requests carrying an `Origin:` header (`403 browser_origin_forbidden`) or a `Sec-Fetch-Site` value other than `none` (`403 browser_fetch_forbidden`) are rejected, `POST` bodies must be `Content-Type: application/json` (`415`), and responses carry `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
   - **Resource Limits:** Handler sockets time out after 30 s, SSE subscribers are capped at 8, and at most 2 full validations or `lean_source` searches run at once (`429 busy`). Validator messages report repository-relative paths.
   - **Fail-Closed Stdio Proxy:** When `PHYSPROOF_SITE_MCP_URL` is set, stdio mode forwards every request to that server and never falls back to local execution; connection errors, timeouts and HTTP errors become JSON-RPC `-32000 proxy_unavailable` replies. The bearer token is only sent over `https://`, or plain `http://` to a loopback host.
   - **Master Kill Switch:** Setting `PHYSPROOF_SITE_MCP_ENABLED=false` (or `"agent_mcp_enabled": false` in `~/.config/physproof-site/config.json`) immediately disables all MCP and REST operations (`503 mcp_disabled`).
   - **Write + Build Is Code Execution:** MDX is code. `import`/`export` statements and `{...}` expressions in an `.mdx` file run in Node during `astro build`, and raw HTML is emitted verbatim into the published pages. Anyone who can call the write tools and then `site_build` (an agent steered by prompt injection, or a local process reaching the HTTP listener) can run code as the developer, and a committed payload would run again in CI and ship to visitors. The guards below narrow this surface; they do not make the write tools safe to expose to untrusted callers.
   - **Strict Path Sandbox:** Write tools (`site_write_paper`, `site_write_journal_chapter`) restrict slugs to `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved paths remain strictly inside `src/content/papers/` or `src/content/journal/`.
   - **MDX Body Filter:** Write tools accept Markdown and KaTeX only. They reject `import`/`export`, `{...}` outside `$...$`/`$$...$$` math, any tag other than a small allowlist (`div`, `span`, `p`, `em`, `strong`, `code`, lists, `sub`/`sup`, ...) with at most a plain `class="..."` attribute, and link schemes other than relative, `http`, `https` and `mailto`. `site_validate_content` applies the same rules to every MDX file on disk (`unsafe_mdx` errors).
   - **No Silent Overwrites:** `overwrite` defaults to `false`; replacing an existing paper or chapter needs `overwrite: true`.
   - **Gated Build:** `site_build` refuses to run unless the call carries `confirm: true` (MCP clients should only send it after the user approved the build). The write tools and `site_build` are annotated `destructiveHint: true`, `idempotentHint: false` so annotation-aware clients prompt for approval.
   - **Pipelines Are Opt-In:** `site_build` targets `extract`, `visualizers` and `all` execute code from the `PhysProof-early` checkout (`PHYSPROOF_EARLY_DIR`) and rewrite `public/data`, `public/api` and `public/vendor`. They are refused unless the server itself was started with `PHYSPROOF_SITE_ALLOW_PIPELINES=1`; no tool argument can enable them.
   - **Vendored Bundle Provenance:** `public/vendor/atlas.js` and `argon.js` are minified builds of sources that live outside this repository. `scripts/build-visualizers.mjs` records the source commit and the sha256 of every input and output in `public/vendor/PROVENANCE.json`, and `site_validate_content` (run by the CI self-test) fails if a bundle no longer matches its recorded hash.
   - **Token Files Stay Private:** On macOS/Linux an `agent_remote_token` in a `config.json` that is group- or world-accessible (`mode & 077`) is ignored with a warning (other settings still apply), and a too-open token file is not used (the generated one is recreated as `0600`); fix with `chmod 600`. On Windows keep `%USERPROFILE%\.config\physproof-site\` with its default user-only ACL (do not grant other accounts access). `site_build` output tails are also masked by value: the server's own token and common credential formats (bearer headers, `*_TOKEN=`/`*_SECRET=`/`*_API_KEY=` assignments, GitHub/AWS/Slack/OpenAI-style keys, PEM private keys) become `***REDACTED***`.
   - **Secret Redaction & No Shell Injection:** Values of known secret keys (exact names such as `agent_remote_token`, `token`, `authorization`, `api_key`, `password`, `secret`) are redacted from JSON outputs, while data fields that merely contain those words (for example the ledger's `open_tokens`/`done_tokens` counts) are returned unchanged, and `site_build` invokes `npm`/`node`/`python` via argument arrays without shell interpolation, with a minimal environment (`PATH`, home/temp/locale and Windows system variables, `PHYSPROOF_*_DIR`) instead of the server's full environment.

## Supported Versions

Security fixes are applied directly to the `main` branch.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, a path-traversal bypass in the MCP server, XSS in the static exhibition, or credential exposure):

1. **Please do not open a public GitHub issue** with exploit details.
2. Report privately via **GitHub Security Advisories** (`https://github.com/mischa-thisness/physproof-site/security/advisories/new`).
3. Include a minimal reproduction, affected file/endpoint, and impact assessment.

Reports are typically acknowledged within 72 hours.
