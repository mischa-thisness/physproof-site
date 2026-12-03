import { build, version as ESBUILD_VERSION } from 'esbuild';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const SITE_ROOT = path.resolve(process.env.PHYSPROOF_SITE_DIR || path.resolve(SCRIPT_DIR, '..'));
const EARLY_ROOT = path.resolve(process.env.PHYSPROOF_EARLY_DIR || path.resolve(SITE_ROOT, '..', 'PhysProof-early'));
const EARLY_DASH = path.join(EARLY_ROOT, 'dashboard');
const SITE_PUBLIC = path.join(SITE_ROOT, 'public');
const OUT_DIR = path.join(SITE_PUBLIC, 'vendor');

// --purify-only / --check-purify handle the self-hosted DOMPurify alone and need no PhysProof-early
// checkout, so a dependency-update PR that bumps the `dompurify` devDependency can be refreshed
// (--purify-only) and is caught in CI until it is (--check-purify).
const PURIFY_ONLY = process.argv.includes('--purify-only');
const PURIFY_CHECK = process.argv.includes('--check-purify');

if (!PURIFY_ONLY && !PURIFY_CHECK && !existsSync(EARLY_DASH)) {
  console.error(
    `ERROR: PhysProof-early dashboard sources not found at ${EARLY_DASH}.\n` +
      'Set PHYSPROOF_EARLY_DIR=/path/to/PhysProof-early to re-bundle 2D Atlas and 3D Argon.'
  );
  process.exit(1);
}

mkdirSync(OUT_DIR, { recursive: true });

// Provenance: every input that ends up in (or generates) the shipped files, and the hash of each
// shipped bundle, is recorded in public/vendor/PROVENANCE.json. site_validate_content verifies the
// bundle hashes, so a hand-edited or swapped public/vendor/*.js fails validation and CI.
// Hashes are over LF-normalised bytes so Windows (autocrlf) and Linux checkouts agree.
const sha256 = (data) => {
  const buf = Buffer.isBuffer(data) ? data : Buffer.from(data, 'utf8');
  return createHash('sha256').update(buf.toString('latin1').replace(/\r\n/g, '\n'), 'latin1').digest('hex');
};
const provenanceInputs = {};
const displayPath = (abs) => {
  const inEarly = path.relative(EARLY_ROOT, abs);
  if (!inEarly.startsWith('..') && !path.isAbsolute(inEarly)) return `PhysProof-early/${inEarly.split(path.sep).join('/')}`;
  const inSite = path.relative(SITE_ROOT, abs);
  if (!inSite.startsWith('..') && !path.isAbsolute(inSite)) return inSite.split(path.sep).join('/');
  return `external/${path.basename(abs)}`;
};
const recordInput = (abs) => {
  provenanceInputs[displayPath(abs)] = sha256(readFileSync(abs));
};
const recordMetafileInputs = (result) => {
  for (const rel of Object.keys(result.metafile.inputs)) recordInput(path.resolve(process.cwd(), rel));
};
const gitOutput = (...args) => {
  try {
    return execFileSync('git', ['-C', EARLY_ROOT, ...args], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
  } catch {
    return null;
  }
};
mkdirSync(path.join(SITE_PUBLIC, 'atlas'), { recursive: true });
mkdirSync(path.join(SITE_PUBLIC, 'argon'), { recursive: true });

// 0. Self-host DOMPurify for /argon from the exact version pinned in package.json (devDependency)
// instead of the jsDelivr <script> the upstream Argon shell emits. The trailing sourceMappingURL
// comment is dropped because the .map file is not shipped.
const require = createRequire(import.meta.url);
const PURIFY_SRC = require.resolve('dompurify/dist/purify.min.js');
// dompurify's "exports" map does not expose ./package.json, so read it next to dist/.
const PURIFY_VERSION = JSON.parse(readFileSync(path.join(path.dirname(PURIFY_SRC), '..', 'package.json'), 'utf8')).version;
const PURIFY_OUT = path.join(OUT_DIR, 'purify.min.js');
const PROVENANCE_PATH = path.join(OUT_DIR, 'PROVENANCE.json');
recordInput(PURIFY_SRC);
const purifyJs = readFileSync(PURIFY_SRC, 'utf8')
  .replace(/\r\n/g, '\n')
  .replace(/\n?\/\/# sourceMappingURL=\S+\s*$/, '\n');

if (PURIFY_CHECK || PURIFY_ONLY) {
  const provenance = JSON.parse(readFileSync(PROVENANCE_PATH, 'utf8'));
  const want = sha256(purifyJs);
  if (PURIFY_CHECK) {
    const problems = [];
    if (!existsSync(PURIFY_OUT) || sha256(readFileSync(PURIFY_OUT)) !== want)
      problems.push(`public/vendor/purify.min.js is not DOMPurify ${PURIFY_VERSION} from node_modules`);
    if (provenance.dompurify !== PURIFY_VERSION)
      problems.push(`PROVENANCE.json records DOMPurify ${provenance.dompurify}, but ${PURIFY_VERSION} is installed`);
    if (provenance.outputs?.['vendor/purify.min.js'] !== want)
      problems.push('PROVENANCE.json outputs["vendor/purify.min.js"] does not match the installed DOMPurify');
    if (problems.length) {
      for (const p of problems) console.error(`ERROR: ${p}`);
      console.error('Run `node scripts/build-visualizers.mjs --purify-only` and commit public/vendor/.');
      process.exit(1);
    }
    console.log(`Self-hosted DOMPurify matches the locked version (${PURIFY_VERSION}).`);
    process.exit(0);
  }
  // --purify-only: refresh the copy and its provenance entries; the Atlas/Argon records stay as they are.
  writeFileSync(PURIFY_OUT, purifyJs);
  provenance.dompurify = PURIFY_VERSION;
  provenance.outputs = { ...provenance.outputs, 'vendor/purify.min.js': want };
  const purifyInput = displayPath(PURIFY_SRC);
  if (provenance.inputs && purifyInput in provenance.inputs) provenance.inputs[purifyInput] = provenanceInputs[purifyInput];
  writeFileSync(PROVENANCE_PATH, JSON.stringify(provenance, null, 2) + '\n');
  console.log(`Copied DOMPurify ${PURIFY_VERSION} to public/vendor/purify.min.js and updated PROVENANCE.json`);
  process.exit(0);
}

// Every output is generated in memory first and written only after all of them succeeded, so a
// missing input or a failed patch leaves the committed bundles and shells untouched (never a mix
// of new bundles and stale shells).
const staged = new Map(); // absolute path -> contents
const stage = (abs, contents) => staged.set(abs, contents);
const relOut = (abs) => path.relative(SITE_PUBLIC, abs).split(path.sep).join('/');

// String patches against the upstream shells must match: String.replace returns its input
// unchanged on a miss, which would silently ship the v1 nav or drop the static-api-shim <script>.
// The replacement is inserted literally (no `$&`-style expansion).
const mustReplace = (text, pattern, replacement, label, { optional = false } = {}) => {
  let count = 0;
  const out = text.replace(pattern, () => {
    count++;
    return replacement;
  });
  if (count === 0) {
    if (optional) {
      console.warn(`WARN: shell patch "${label}" matched nothing (optional, skipped).`);
      return text;
    }
    throw new Error(`Shell patch "${label}" matched nothing; the upstream shell changed, update scripts/build-visualizers.mjs.`);
  }
  return out;
};

const manifest = JSON.parse(readFileSync(path.join(SITE_PUBLIC, 'api/atlas/manifest/v2'), 'utf8'));
const binHash = manifest.hash || '';
if (!binHash) throw new Error('public/api/atlas/manifest/v2 has no "hash"; regenerate the Atlas data first.');

stage(PURIFY_OUT, purifyJs);

// Legal comments (licence banners of bundled dependencies) are kept in <bundle>.LEGAL.txt next to
// each bundle, linked from a comment at its end, so the shipped third-party code stays attributable.
const bundle = async (entry, outName) => {
  const outfile = path.join(OUT_DIR, outName);
  const result = await build({
    entryPoints: [path.join(EARLY_DASH, entry)],
    bundle: true,
    format: 'iife',
    write: false,
    outfile,
    charset: 'ascii',
    target: 'es2022',
    minify: true,
    legalComments: 'linked',
    metafile: true,
  });
  recordMetafileInputs(result);
  const js = result.outputFiles.find((f) => path.resolve(f.path) === path.resolve(outfile));
  if (!js) throw new Error(`esbuild produced no ${outName}`);
  const files = result.outputFiles.map((f) => ({ abs: path.resolve(f.path), text: f.text }));
  for (const f of files) stage(f.abs, f.text);
  return { js: js.text, files };
};

// 1. Bundle 2D Proof Atlas client directly from read-only PhysProof-early source
const atlas = await bundle('src/atlas/main.js', 'atlas.js');

// 2. Bundle 3D Argon WebGL2 + WebAssembly client directly from read-only PhysProof-early source
const argon = await bundle('src/argon/app.js', 'argon.js');

// 3. Emit harmonized Swiss-Monograph-nav static shells for /atlas and /argon

// NOTE: the shell modules are executed in Node (not just bundled), so this script trusts the
// PhysProof-early checkout it points at. Their hashes are recorded in PROVENANCE.json for review.
const ATLAS_SHELL = path.join(EARLY_DASH, 'src/atlas/shell.js');
recordInput(ATLAS_SHELL);
const { buildAtlasHtml } = await import(pathToFileURL(ATLAS_SHELL).href);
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

// Dropping the unused JetBrains Mono 600/700 faces only saves bytes, so it may miss.
atlasHtml = mustReplace(
  atlasHtml,
  /@font-face\s*\{\s*font-family:'JetBrains Mono';[^}]*jetbrains-mono-v21-latin-(?:600|700)\.woff2[^}]*\}/g,
  '',
  'atlas: drop JetBrains Mono 600/700',
  { optional: true }
);
// The Crimson Pro italic file is a static weight-400 instance (no fvar), so a 200-900 range
// stops browsers synthesising bold italic. Optional: upstream may fix or rename the face.
atlasHtml = mustReplace(
  atlasHtml,
  /font-style:italic; font-weight:200 900;(?=[^}]*crimson-pro-v28-latin-var-italic\.woff2)/,
  'font-style:italic; font-weight:400;',
  'atlas: Crimson Pro italic is a static 400 face',
  { optional: true }
);
atlasHtml = mustReplace(atlasHtml, /<nav class="pp-scale-switcher a-desktop-only"[\s\S]*?<\/nav>/, V2_ATLAS_NAV, 'atlas: v2 nav');
atlasHtml = mustReplace(
  atlasHtml,
  /<a class="a-back" href="\/"[^>]*>.*?<\/a>/,
  '<a class="a-back" href="/explore" title="Back to PhysProof Explorer">&larr; Explorer</a>',
  'atlas: back link'
);
atlasHtml = mustReplace(atlasHtml, '</head>', V2_ATLAS_STYLE_PATCH, 'atlas: style patch');
atlasHtml = mustReplace(
  atlasHtml,
  '<script defer src="/vendor/atlas.js"></script>',
  '<script src="/vendor/static-api-shim.js"></script>\n<script defer src="/vendor/atlas.js"></script>',
  'atlas: static-api-shim <script>'
);

stage(path.join(SITE_PUBLIC, 'atlas/index.html'), atlasHtml);

const ARGON_SHELL = path.join(EARLY_DASH, 'src/argon/shell.js');
recordInput(ARGON_SHELL);
const { getArgonShellHtml } = await import(pathToFileURL(ARGON_SHELL).href);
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

argonHtml = mustReplace(argonHtml, 'WASM + WebGL2 LIVE', 'WASM + WebGL2 · 001–1062', 'argon: session badge');
argonHtml = mustReplace(argonHtml, /<nav class="pp-scale-switcher"[\s\S]*?<\/nav>/, V2_ARGON_NAV, 'argon: v2 nav');
argonHtml = mustReplace(
  argonHtml,
  /<a class="argon-ctrl-btn" href="\/cluster-area-law"[\s\S]*?<\/a>/,
  '<a class="argon-ctrl-btn" href="/papers/yang-mills-frontier" title="Read Constructive Yang-Mills Flagship Paper">◈ Yang–Mills ↗</a>',
  'argon: Yang-Mills button'
);
argonHtml = mustReplace(
  argonHtml,
  /<a class="argon-ctrl-btn" href="\/classic"[\s\S]*?<\/a>/,
  '<a class="argon-ctrl-btn" href="/explore" title="Open Swiss Module Explorer">Explorer ↗</a>',
  'argon: Explorer button'
);
argonHtml = mustReplace(argonHtml, '</head>', V2_ARGON_STYLE_PATCH, 'argon: style patch');
argonHtml = mustReplace(
  argonHtml,
  /<div style="display:flex;gap:8px;align-items:center;font-family:var\(--font-mono\);font-size:11px;color:var\(--fg-dim\);white-space:nowrap">[\s\S]*?<\/div>\s*<\/footer>/,
  V2_ARGON_FOOTER_LINKS + '\n  </footer>',
  'argon: footer links'
);
argonHtml = mustReplace(argonHtml, '<script src="/glossary-tooltips.js" defer></script>', '', 'argon: drop glossary-tooltips.js');
argonHtml = mustReplace(
  argonHtml,
  '<script src="/argon.js" defer></script>',
  '<script src="/vendor/static-api-shim.js"></script>\n  <script src="/vendor/argon.js" defer></script>',
  'argon: static-api-shim <script>'
);

// Swap the upstream CDN DOMPurify for the self-hosted copy plus the fail-closed guard
// (public/vendor/purify-guard.js). Both are deferred, so they run in order before argon.js.
// Fail loudly if the upstream tag changes shape: shipping argon.js without a sanitiser would
// re-enable its regex fallback.
const CDN_PURIFY_RE = /<script\b[^>]*\bsrc="https:\/\/cdn\.jsdelivr\.net\/npm\/dompurify@[^"]*"[^>]*><\/script>/;
if (!CDN_PURIFY_RE.test(argonHtml)) {
  console.error('ERROR: Argon shell no longer contains the jsDelivr DOMPurify <script>; update the self-hosting patch.');
  process.exit(1);
}
argonHtml = argonHtml.replace(
  CDN_PURIFY_RE,
  '<script defer src="/vendor/purify.min.js"></script>\n  <script defer src="/vendor/purify-guard.js"></script>'
);
if (/<script\b[^>]*\bsrc="(?:https?:)?\/\//i.test(argonHtml)) {
  console.error('ERROR: Argon shell still loads a script from an external origin.');
  process.exit(1);
}

stage(path.join(SITE_PUBLIC, 'argon/index.html'), argonHtml);

// 4. Everything generated: write the staged outputs, then their provenance record.
for (const [abs, contents] of staged) {
  mkdirSync(path.dirname(abs), { recursive: true });
  writeFileSync(abs, contents);
  console.log(`Wrote public/${relOut(abs)} (${contents.length.toLocaleString()} bytes)`);
}
const sortedInputs = Object.fromEntries(Object.entries(provenanceInputs).sort(([a], [b]) => a.localeCompare(b)));
const sourceStatus = gitOutput('status', '--porcelain');
const provenance = {
  generator: 'scripts/build-visualizers.mjs',
  generatedAt: new Date().toISOString(),
  source: {
    repository: 'PhysProof-early',
    commit: gitOutput('rev-parse', 'HEAD'),
    dirty: sourceStatus === null ? null : sourceStatus.length > 0,
  },
  outputs: Object.fromEntries(
    [...atlas.files, ...argon.files, { abs: PURIFY_OUT, text: purifyJs }]
      .map((f) => [relOut(f.abs), sha256(f.text)])
      .sort(([a], [b]) => a.localeCompare(b))
  ),
  esbuild: ESBUILD_VERSION,
  dompurify: PURIFY_VERSION,
  inputs: sortedInputs,
};
writeFileSync(PROVENANCE_PATH, JSON.stringify(provenance, null, 2) + '\n');
console.log(
  `Wrote public/vendor/PROVENANCE.json (${Object.keys(sortedInputs).length} inputs, source commit ${provenance.source.commit || 'unknown'})`
);
