# Changelog

All notable changes to **PhysProof Site** (`physproof.thisness.us`) are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [v2.2.0] — 2026-12-04

### Highlights
- **Audit PRs #1–#7 + KaTeX `0.18.2` (`331c58a`, `b314062`):** Fixed paper debt-manifest verdicts, gated Cloudflare Pages deploy on CI, self-hosted DOMPurify (zero external CDNs), added HSTS/CSP headers, fixed `/explore` deep links, `/live` date-axis curve, and dark-mode theme override, hardened MCP server, and added full 11-step `npm run verify` (31 Vitest + 8 Python MCP tests + CSP + 791-link check).

### Changed
- **Documentation & Sovereign Studio Visuals (`d9e58fa`, `0ce600e`):** Added Sovereign Studio hero art, hardware icons, architecture schematics, cross-OS screenshots, and an evergreen README hero banner.

## [v2.1.0] — 2026-11-29

### Added
- **Initial MIT Public Release (`0403322`, `051d01f`, `7145373`):**
  - Astro 5 static Swiss Architectural Monograph exhibition for the PhysProof Lean 4 formal physics corpus (`https://physproof.thisness.us`), including distilled flagship papers, 32-shard Lean reader, static 2D/3D visualizers, and live `public/llms.txt`.
  - Local loopback-only AI-native MCP (stdio + Streamable HTTP on `127.0.0.1:18436`), REST API v1, OpenAPI 3.1, and SSE corpus server (`mcp/physproof_site_mcp.py`) with slug sandboxing, browser CSRF rejection, and secret redaction.
  - Verified multi-agent provenance table, portable AI agent skill (`skills/physproof-site/SKILL.md`), `AGENTS.md`, `SECURITY.md`, and `CONTRIBUTING.md`.
