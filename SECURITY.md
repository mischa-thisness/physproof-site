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
   - **Strict Path Sandbox:** Write tools (`site_write_paper`, `site_write_journal_chapter`) restrict slugs to `^[a-z0-9][a-z0-9-]{0,80}$` and verify resolved paths remain strictly inside `src/content/papers/` or `src/content/journal/`.
   - **Secret Redaction & No Shell Injection:** Any token/secret keys are automatically redacted from JSON outputs, and `site_build` invokes `npm`/`node`/`python` via argument arrays without shell interpolation.

## Supported Versions

Security fixes are applied directly to the `main` branch.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, a path-traversal bypass in the MCP server, XSS in the static exhibition, or credential exposure):

1. **Please do not open a public GitHub issue** with exploit details.
2. Report privately via **GitHub Security Advisories** (`https://github.com/mischa-thisness/physproof-site/security/advisories/new`).
3. Include a minimal reproduction, affected file/endpoint, and impact assessment.

Reports are typically acknowledged within 72 hours.
