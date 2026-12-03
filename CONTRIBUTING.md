# Contributing to `physproof-site`

Contributions to the **PhysProof Swiss Architectural Monograph** (`https://physproof.thisness.us`), its interactive visualizers, and its AI-native MCP tooling are warmly welcomed.

## Epistemic & Editorial Standards

`physproof-site` is built around **Honest-Count Disclosure**:

1. **Never overclaim formal proofs:** Every Flagship Paper (`src/content/papers/*.mdx`) must accurately report its `epistemicVerdict` (`pure`, `axiom_backed`, `open_sorry`, or `permanent`), `debtSummary`, and clickable Lean 4 `anchorModules` verified against `public/data/lean-path-shards.json`. The build (`src/content.config.ts`, rules in `src/lib/debt-rules.ts`) and the MCP validator reject a paper whose verdict contradicts its own figures: worst debt wins (`pure` needs 0 axioms and 0 sorrys; `axiom_backed` needs axioms > 0 and 0 sorrys; any sorrys need `open_sorry` or `permanent`), a `verdictLabel` may not state different counts, no listed anchor may be worse than the paper in `modules-index.json`, and `debtSummary` must equal the `Papers/<legacySlug>` manifest in `papers-archive.json` when one exists.
2. **Preserve static CDN purity:** The live site deploys as 100% static output (`dist/`) on Cloudflare Pages with zero runtime servers or external CDNs. Keep fonts, data shards, interactive islands, and third-party scripts self-hosted (DOMPurify is copied into `public/vendor/` from the pinned devDependency by `scripts/build-visualizers.mjs`; bump it with `npm install --save-exact --save-dev dompurify@<version>` and re-run the script or copy the file and update `public/vendor/PROVENANCE.json`).
3. **No personal paths or secrets:** Never hardcode machine-specific absolute home directories, private hostnames, LAN/Tailscale IPs, or tokens. Use environment variables (`PHYSPROOF_EARLY_DIR`, `PHYSPROOF_SITE_DIR`, `PHYSPROOF_KV_BACKUP_DIR`, `PHYSPROOF_SITE_MCP_TOKEN`).

## Local Development Workflow

The npm scripts run Python through `scripts/py.mjs`, which picks `py -3`, `python` or `python3` (whichever is a real Python 3.9+; set `PYTHON=/path/to/python` to override), so the same commands work on Windows, macOS and Linux.

```bash
# 1. Install Node.js dependencies (Node 20+ / 22 LTS recommended)
npm ci

# 2. Start Astro dev server (http://localhost:4321)
npm run dev

# 3. Validate all MDX schemas, Lean anchor links, KaTeX delimiters & JSON shards
#    (the MCP self-test), then the MCP unit tests in mcp/tests, which include it
npm run mcp:test
npm run test:py

# 4. Type-check .ts/.tsx/.astro under tsconfig's strict mode (astro check),
#    then lint (typescript-eslint, React hook rules, eslint-plugin-astro)
npm run check
npm run lint

# 5. Python: ruff and mypy --strict over mcp/ and scripts/ (pyproject.toml).
#    Dev tools only; the MCP server itself needs nothing beyond the stdlib.
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # Windows: .venv\Scripts\pip
PYTHON=.venv/bin/python npm run lint:py                                # Windows: set PYTHON=.venv\Scripts\python

# 6. Unit/component tests (vitest, tests/) and the public/data contract
npm test
npm run check:data

# 7. Run full production static build -> dist/
npm run build

# Or everything CI's verify job checks, in one command (DOMPurify pin, type
# check, lint, data contract, tests, build, CSP hashes, links, extractor and MCP self-tests, privacy
# scan). Step 5 (lint:py) is separate because it needs requirements-dev.txt.
npm run verify
```

Formatting: `.editorconfig` sets the basics for every editor, and `.prettierrc.json` (with `prettier-plugin-astro`) is the house style for code. Format the files you touch with `npm run format -- <files>`. CI does not yet gate on `npm run format:check`, because most existing files predate the config: adopting it repo-wide needs one dedicated reformatting commit, followed by `npm run check:csp` (reformatting a `<script is:inline>` changes its CSP hash in `public/_headers`). Python follows the same rule with `ruff format` (configured in `pyproject.toml`, not yet gated).

To run the privacy scan before every commit, add a local hook (the scan takes a second; `npm run verify` is the full pre-PR gate):

```bash
printf '#!/bin/sh\nexec npm run -s check:privacy\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
```

## Authoring or Auditing Content via MCP

You can author, validate, and build content using any MCP-compatible AI coding agent:

```bash
# Start Streamable HTTP MCP + REST + SSE on http://127.0.0.1:18436
npm run mcp:http

# Or inspect client configuration JSON
npm run -s mcp -- --print-config cursor
```

Changing a frontmatter field in `src/content.config.ts` needs no MCP edit: the MCP validates against, and builds its write-tool fields from, the JSON Schemas Astro generates from Zod. Run `npm run mcp:sync-schemas` and commit `mcp/content-schemas/` (the self-test fails until the committed copy matches the generated one).

Always preview writes with `dry_run: true` first, then run `site_validate_content` and `site_build` (with `confirm: true`). Updating an existing slug needs `overwrite: true`, and MDX bodies may only contain Markdown, KaTeX math and allowlisted tags: `import`/`export` and `{...}` expressions are rejected because MDX runs them as code at build time.

## CI & Production Deploy

`.github/workflows/ci.yml` builds, checks and deploys; `.github/workflows/codeql.yml` runs CodeQL code scanning (JavaScript/TypeScript, Python and the workflow files) on pushes to `main`, pull requests and weekly, and never touches the deploy. `ci.yml` has four jobs:

1. **`verify`** runs on every pull request and on every push to `main`: `npm ci`, the `astro check` type check, ESLint, ruff and `mypy --strict`, the `public/data` contract, the vitest suite, the Astro build, the `dist/` output checks, the Python/Node syntax checks, the MCP unit tests and self-test, the zero-PII & secret scan (`scripts/privacy-scan.py`) and a check that `public/vendor/purify.min.js` is the DOMPurify version in `package-lock.json`. It references no secrets. On `main` it finishes by uploading `dist/` as the `verified-dist` artifact.
2. **`deploy`** has `needs: verify`, so a failing check blocks the release. It checks out no code and runs no install or build; it downloads `verified-dist` and publishes exactly those files with the `wrangler` version locked in `package-lock.json` (an exact devDependency that `verify` reads and passes on). It is the only job that receives `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID`, and it runs in the `production` environment.
3. **`verify-windows`** repeats the build and the extractor and MCP self-tests on `windows-latest` (the MCP server has Windows-only code paths, and `scripts/py.mjs` picks a different interpreter there). It is not a prerequisite of `deploy`, which publishes the Linux `verify` build.
4. **`audit`** runs `npm audit --omit=dev --audit-level=high` against `package-lock.json`. It is not yet a prerequisite of `deploy`, because the current Astro 5 lockfile carries advisories that are only fixed in a later Astro major; make it one (`needs: [verify, audit]`) once it passes on `main`.

`deploy` only runs for a push to `main`, or for a manual **Run workflow** on `main` with the `deploy` box ticked (a manual run without the box only verifies). Pull requests and other branches can never deploy.

When changing the workflow: keep every `uses:` pinned to a full commit SHA with the release in a trailing comment, keep `wrangler` an exact devDependency (the deploy reads its version from `package-lock.json`), and never add a secret to the `verify` or `audit` jobs.

Dependency updates: `.github/dependabot.yml` opens weekly grouped pull requests for npm packages and for the pinned actions. They go through `verify` like any other change. A `dompurify` bump fails the DOMPurify check until `node scripts/build-visualizers.mjs --purify-only` (needs no PhysProof-early checkout) is run on the branch and `public/vendor/` is committed.

Maintainer setup (GitHub repository settings, one time): create the `production` environment restricted to the `main` branch, store the two Cloudflare secrets as environment secrets there instead of repository secrets, and require the `verify` status check on `main`. Until that is done the workflow still works with repository secrets. Under Code security, enable Dependabot alerts and security updates, and leave CodeQL "default setup" off (it conflicts with `codeql.yml`).

## Pull Request Checklist

- [ ] `npm run verify` passes (or at least `npm run build` completes with 0 errors and all routes build cleanly).
- [ ] `npm run test:py` passes (MCP unit tests plus the self-test, `ALL n/n SELF-TESTS PASSED`) and `npm test` passes (vitest).
- [ ] No personal file paths, emails, hostnames, or secrets were introduced (`npm run check:privacy` passes). Local secrets belong in git-ignored files such as `.env.local` or `.dev.vars`, never in tracked files.
- [ ] `.github/workflows/ci.yml` (`verify` gate, then `deploy` of the verified `dist/`) and Cloudflare Pages static headers remain intact.
- [ ] Any new Flagship Paper or Era Journal chapter passes `site_validate_content` with 0 errors (valid Zod frontmatter, consistent honest-debt verdict, valid Lean anchors, balanced KaTeX math).

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
