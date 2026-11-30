import { build } from 'esbuild';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const SITE_ROOT = path.resolve(process.env.PHYSPROOF_SITE_DIR || path.resolve(SCRIPT_DIR, '..'));
const EARLY_ROOT = path.resolve(process.env.PHYSPROOF_EARLY_DIR || path.resolve(SITE_ROOT, '..', 'PhysProof-early'));
const EARLY_DASH = path.join(EARLY_ROOT, 'dashboard');
const SITE_PUBLIC = path.join(SITE_ROOT, 'public');
const OUT_DIR = path.join(SITE_PUBLIC, 'vendor');

if (!existsSync(EARLY_DASH)) {
  console.error(
    `ERROR: PhysProof-early dashboard sources not found at ${EARLY_DASH}.\n` +
      'Set PHYSPROOF_EARLY_DIR=/path/to/PhysProof-early to re-bundle 2D Atlas and 3D Argon.'
  );
  process.exit(1);
}

mkdirSync(OUT_DIR, { recursive: true });
mkdirSync(path.join(SITE_PUBLIC, 'atlas'), { recursive: true });
mkdirSync(path.join(SITE_PUBLIC, 'argon'), { recursive: true });

// 1. Bundle 2D Proof Atlas client directly from read-only PhysProof-early source
const atlas = await build({
  entryPoints: [path.join(EARLY_DASH, 'src/atlas/main.js')],
  bundle: true,
  format: 'iife',
  write: false,
  charset: 'ascii',
  target: 'es2022',
  minify: true,
  legalComments: 'none',
});
writeFileSync(path.join(OUT_DIR, 'atlas.js'), atlas.outputFiles[0].text);
console.log(`Built public/vendor/atlas.js (${atlas.outputFiles[0].text.length.toLocaleString()} bytes)`);

// 2. Bundle 3D Argon WebGL2 + WebAssembly client directly from read-only PhysProof-early source
const argon = await build({
  entryPoints: [path.join(EARLY_DASH, 'src/argon/app.js')],
  bundle: true,
  format: 'iife',
  write: false,
  charset: 'ascii',
  target: 'es2022',
  minify: true,
  legalComments: 'none',
});
writeFileSync(path.join(OUT_DIR, 'argon.js'), argon.outputFiles[0].text);
console.log(`Built public/vendor/argon.js (${argon.outputFiles[0].text.length.toLocaleString()} bytes)`);

// 3. Emit harmonized Swiss-Monograph-nav static shells for /atlas and /argon
const manifest = JSON.parse(readFileSync(path.join(SITE_PUBLIC, 'api/atlas/manifest/v2'), 'utf8'));
const binHash = manifest.hash || '';

const { buildAtlasHtml } = await import(pathToFileURL(path.join(EARLY_DASH, 'src/atlas/shell.js')).href);
let atlasHtml = buildAtlasHtml({ scriptSrc: '/vendor/atlas.js', binHash });

const V2_ATLAS_NAV = `<nav class="pp-scale-switcher a-desktop-only" aria-label="PhysProof Monograph & Observatory">
  <a href="/">Monograph</a>
  <a href="/papers">Papers</a>
  <a href="/live">Live</a>
  <a href="/explore">Index</a>
  <a href="/atlas" class="is-active" aria-current="page">2D Atlas</a>
  <a href="/argon">3D Argon</a>
</nav>`;

const V2_ATLAS_STYLE_PATCH = `<style>
.pp-scale-switcher { flex-shrink: 0; white-space: nowrap; }
.pp-scale-switcher a { white-space: nowrap; flex-shrink: 0; }
#atlas-search-wrap { flex: 0 1 210px; min-width: 140px; }
</style></head>`;

atlasHtml = atlasHtml
  .replace(/@font-face\s*\{\s*font-family:'JetBrains Mono';[^}]*jetbrains-mono-v21-latin-(?:600|700)\.woff2[^}]*\}/g, '')
  .replace(
    /<nav class="pp-scale-switcher a-desktop-only"[\s\S]*?<\/nav>/,
    V2_ATLAS_NAV
  )
  .replace(
    /<a class="a-back" href="\/"[^>]*>.*?<\/a>/,
    '<a class="a-back" href="/explore" title="Back to PhysProof Explorer">&larr; Explorer</a>'
  )
  .replace('</head>', V2_ATLAS_STYLE_PATCH)
  .replace(
    '<script defer src="/vendor/atlas.js"></script>',
    '<script src="/vendor/static-api-shim.js"></script>\n<script defer src="/vendor/atlas.js"></script>'
  );

writeFileSync(path.join(SITE_PUBLIC, 'atlas/index.html'), atlasHtml);
console.log(`Built public/atlas/index.html (${atlasHtml.length.toLocaleString()} bytes)`);

const { getArgonShellHtml } = await import(pathToFileURL(path.join(EARLY_DASH, 'src/argon/shell.js')).href);
let argonHtml = getArgonShellHtml();

const V2_ARGON_NAV = `<nav class="pp-scale-switcher" aria-label="PhysProof Monograph & Observatory">
          <a href="/" title="PhysProof Exhibition Monograph">Monograph</a>
          <a href="/papers" title="Flagship Papers & Archive">Papers</a>
          <a href="/live" title="1,062-Session Playback">Live</a>
          <a href="/explore" title="Module & Theorem Index">Index</a>
          <a href="/atlas" title="2D Polar Proof Atlas">2D Atlas</a>
          <a href="/argon" aria-current="page" title="3D Formal Verification Cosmos">3D Argon</a>
        </nav>`;

const V2_ARGON_STYLE_PATCH = `<style>
.pp-scale-switcher a { white-space: nowrap; }
.argon-controls-row { flex-wrap: wrap !important; overflow-x: visible !important; gap: 5px !important; }
.argon-ctrl-btn { padding: 3px 7px !important; font-size: 10.5px !important; }
#argon-global-search { width: 175px !important; }
</style></head>`;

const V2_ARGON_FOOTER_LINKS = `<div style="display:flex;gap:8px;align-items:center;font-family:var(--font-mono);font-size:11px;color:var(--fg-dim);white-space:nowrap">
      <a href="/" style="color:var(--fg-dim);text-decoration:none">Monograph</a>
      <span>·</span>
      <a href="/explore" style="color:var(--emerald);text-decoration:none">Index &amp; Graph</a>
      <span>·</span>
      <a href="/atlas" style="color:var(--cyan);text-decoration:none">2D Atlas</a>
      <span>·</span>
      <a href="/papers" style="color:var(--gold);text-decoration:none">Papers</a>
      <span>·</span>
      <a href="/journal" style="color:var(--teal);text-decoration:none">Journal</a>
      <span>·</span>
      <a href="/live" style="color:var(--violet);text-decoration:none">Live Replay</a>
    </div>`;

argonHtml = argonHtml
  .replace('WASM + WebGL2 LIVE', 'WASM + WebGL2 · 001–1062')
  .replace(
    /<nav class="pp-scale-switcher"[\s\S]*?<\/nav>/,
    V2_ARGON_NAV
  )
  .replace(
    /<a class="argon-ctrl-btn" href="\/cluster-area-law"[\s\S]*?<\/a>/,
    '<a class="argon-ctrl-btn" href="/papers/yang-mills-frontier" title="Read Constructive Yang-Mills Flagship Paper">◈ Yang–Mills ↗</a>'
  )
  .replace(
    /<a class="argon-ctrl-btn" href="\/classic"[\s\S]*?<\/a>/,
    '<a class="argon-ctrl-btn" href="/explore" title="Open Swiss Module Explorer">Explorer ↗</a>'
  )
  .replace('</head>', V2_ARGON_STYLE_PATCH)
  .replace(
    /<div style="display:flex;gap:8px;align-items:center;font-family:var\(--font-mono\);font-size:11px;color:var\(--fg-dim\);white-space:nowrap">[\s\S]*?<\/div>\s*<\/footer>/,
    V2_ARGON_FOOTER_LINKS + '\n  </footer>'
  )
  .replace('<script src="/glossary-tooltips.js" defer></script>', '')
  .replace(
    '<script src="/argon.js" defer></script>',
    '<script src="/vendor/static-api-shim.js"></script>\n  <script src="/vendor/argon.js" defer></script>'
  );

writeFileSync(path.join(SITE_PUBLIC, 'argon/index.html'), argonHtml);
console.log(`Built public/argon/index.html (${argonHtml.length.toLocaleString()} bytes)`);
