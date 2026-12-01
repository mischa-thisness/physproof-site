# Contributing to `physproof-site`

Contributions to the **PhysProof Swiss Architectural Monograph** (`https://physproof.thisness.us`), its interactive visualizers, and its AI-native MCP tooling are warmly welcomed.

## Epistemic & Editorial Standards

`physproof-site` is built around **Honest-Count Disclosure**:

1. **Never overclaim formal proofs:** Every Flagship Paper (`src/content/papers/*.mdx`) must accurately report its `epistemicVerdict` (`pure`, `axiom_backed`, `open_sorry`, or `permanent`), `debtSummary`, and clickable Lean 4 `anchorModules` verified against `public/data/lean-path-shards.json`. The build (`src/content.config.ts`, rules in `src/lib/debt-rules.ts`) and the MCP validator reject a paper whose verdict contradicts its own figures: worst debt wins (`pure` needs 0 axioms and 0 sorrys; `axiom_backed` needs axioms > 0 and 0 sorrys; any sorrys need `open_sorry` or `permanent`), a `verdictLabel` may not state different counts, no listed anchor may be worse than the paper in `modules-index.json`, and `debtSummary` must equal the `Papers/<legacySlug>` manifest in `papers-archive.json` when one exists.
2. **Preserve static CDN purity:** The live site deploys as 100% static output (`dist/`) on Cloudflare Pages with zero runtime servers or external CDNs. Keep fonts, data shards, and interactive islands self-hosted.
3. **No personal paths or secrets:** Never hardcode machine-specific absolute home directories, private hostnames, LAN/Tailscale IPs, or tokens. Use environment variables (`PHYSPROOF_EARLY_DIR`, `PHYSPROOF_SITE_DIR`, `PHYSPROOF_KV_BACKUP_DIR`, `PHYSPROOF_SITE_MCP_TOKEN`).

## Local Development Workflow

```bash
# 1. Install Node.js dependencies (Node 20+ / 22 LTS recommended)
npm ci

# 2. Start Astro dev server (http://localhost:4321)
npm run dev

# 3. Validate all MDX schemas, Lean anchor links, KaTeX delimiters & JSON shards
python3 mcp/physproof_site_mcp.py --self-test

# 4. Run full production static build -> dist/
npm run build
```

## Authoring or Auditing Content via MCP

You can author, validate, and build content using any MCP-compatible AI coding agent:

```bash
# Start Streamable HTTP MCP + REST + SSE on http://127.0.0.1:18436
python3 mcp/physproof_site_mcp.py --http --port 18436

# Or inspect client configuration JSON
python3 mcp/physproof_site_mcp.py --print-config cursor
```

Always preview writes with `dry_run: true` first, then run `site_validate_content` and `site_build`.

## Pull Request Checklist

- [ ] `npm run build` completes with 0 errors and all routes build cleanly.
- [ ] `python3 mcp/physproof_site_mcp.py --self-test` passes (`ALL 6/6 SELF-TESTS PASSED`).
- [ ] No personal file paths, emails, hostnames, or secrets were introduced.
- [ ] `.github/workflows/deploy.yml` and Cloudflare Pages static headers remain intact.
- [ ] Any new Flagship Paper or Era Journal chapter passes `site_validate_content` with 0 errors (valid Zod frontmatter, consistent honest-debt verdict, valid Lean anchors, balanced KaTeX math).

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
