// Fails when a root-relative link shipped by the site resolves to neither a built file nor a
// Cloudflare redirect rule in public/_redirects.
//
//   npm run build && node scripts/check-links.mjs
//
// Scanned:
//   - href/src attributes in every dist/**/*.html page;
//   - route-like string literals ("/something", optionally followed by ?query or #fragment) inside
//     the vendored /atlas and /argon bundles (public/vendor/atlas.js, argon.js), whose v1 links
//     cannot be patched here and therefore rely on public/_redirects;
//   - every _redirects target, which must be a built page (and, with #fragment, an element id in it).
// A path resolves if dist/ holds it as a file, as <path>/index.html or <path>.html, as a directory
// (prefix used by a client to build e.g. /api/atlas/detail/<id>), or if _redirects has a rule for it.
// Query strings and fragments are ignored: Cloudflare matches redirects on the path alone.
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DIST = path.join(ROOT, 'dist');
const REDIRECTS = path.join(ROOT, 'public', '_redirects');
const BUNDLES = ['public/vendor/atlas.js', 'public/vendor/argon.js'];
// Endpoints answered in the browser by public/vendor/static-api-shim.js, not by a file.
const SHIM_ENDPOINTS = new Set(['/api/file']);

if (!existsSync(DIST)) {
  console.error('ERROR: dist/ not found; run `npm run build` first.');
  process.exit(1);
}

// Static sources of public/_redirects (dynamic splat/placeholder rules match by prefix).
const staticRules = new Set();
const dynamicPrefixes = [];
const ruleTargets = []; // [from, to]
for (const raw of readFileSync(REDIRECTS, 'utf8').split(/\r?\n/)) {
  const line = raw.trim();
  if (!line || line.startsWith('#')) continue;
  const [from, to] = line.split(/\s+/);
  if (!from || !to) {
    console.error(`ERROR: malformed _redirects line: ${raw}`);
    process.exit(1);
  }
  ruleTargets.push([from, to]);
  if (/[*:]/.test(from)) dynamicPrefixes.push(from.replace(/[*:].*$/, ''));
  else staticRules.add(from.replace(/\/+$/, '') || '/');
}

const isFile = (p) => existsSync(p) && statSync(p).isFile();
const resolves = (urlPath) => {
  let p;
  try {
    p = decodeURIComponent(urlPath);
  } catch {
    return false;
  }
  const norm = p.replace(/\/+$/, '') || '/';
  if (SHIM_ENDPOINTS.has(norm) || staticRules.has(norm) || dynamicPrefixes.some((d) => norm.startsWith(d))) return true;
  const abs = path.join(DIST, ...norm.split('/').filter(Boolean));
  if (!abs.startsWith(DIST)) return false;
  if (norm === '/') return isFile(path.join(DIST, 'index.html'));
  if (isFile(abs) || isFile(path.join(abs, 'index.html')) || isFile(abs + '.html')) return true;
  // A trailing-slash literal is a prefix the client appends an id to.
  return p.endsWith('/') && existsSync(abs) && statSync(abs).isDirectory();
};

const walk = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]
  );

const broken = new Map(); // path -> Set(sources)
const note = (urlPath, source) => {
  if (resolves(urlPath)) return;
  if (!broken.has(urlPath)) broken.set(urlPath, new Set());
  broken.get(urlPath).add(source);
};
const stripQuery = (u) => u.replace(/[?#].*$/, '') || '/';

let checked = 0;
for (const file of walk(DIST).filter((f) => f.endsWith('.html'))) {
  const rel = path.relative(DIST, file).split(path.sep).join('/');
  const html = readFileSync(file, 'utf8');
  for (const m of html.matchAll(/\b(?:href|src)\s*=\s*["'](\/(?!\/)[^"']*)["']/gi)) {
    checked++;
    note(stripQuery(m[1].replace(/&amp;/g, '&')), `dist/${rel}`);
  }
}

// Route-like literals: a slash, a lowercase word, optional further segments, then the end of the
// literal or a query/fragment. Regex-literal fragments such as "/g" are too short to match.
const ROUTE_RE = /["'`](\/[a-z][a-z0-9-]+(?:\/[A-Za-z0-9._-]+)*\/?)(?=["'`?#])/g;
for (const rel of BUNDLES) {
  const text = readFileSync(path.join(ROOT, rel), 'utf8');
  for (const m of text.matchAll(ROUTE_RE)) {
    checked++;
    note(m[1], rel);
  }
}

// Every redirect must land on a built page, and a #fragment on an element id in that page.
for (const [from, to] of ruleTargets) {
  if (/^[a-z][a-z0-9+.-]*:/i.test(to) || /:[a-z]|\*/i.test(to)) continue; // external or dynamic target
  checked++;
  const [target, frag] = to.split('#');
  const pathOnly = stripQuery(target);
  const norm = pathOnly.replace(/\/+$/, '') || '/';
  const parts = norm.split('/').filter(Boolean);
  const page = [path.join(DIST, ...parts, 'index.html'), path.join(DIST, ...parts) + '.html'].find(isFile);
  if (!page) {
    note(pathOnly + ' (redirect target)', `public/_redirects ${from}`);
    continue;
  }
  const ids = new Set([...readFileSync(page, 'utf8').matchAll(/\sid=["']([^"']+)["']/g)].map((m) => m[1]));
  if (frag && !ids.has(frag))
    note(`${to} (no element with id "${frag}")`, `public/_redirects ${from}`);
}

if (broken.size) {
  console.error(`ERROR: ${broken.size} root-relative link target(s) resolve to no page and no _redirects rule:`);
  for (const [p, srcs] of [...broken].sort(([a], [b]) => a.localeCompare(b))) {
    const list = [...srcs];
    console.error(`  ${p}  (${list.slice(0, 3).join(', ')}${list.length > 3 ? `, +${list.length - 3} more` : ''})`);
  }
  console.error('Add a page, fix the link, or add a rule to public/_redirects.');
  process.exit(1);
}
console.log(`Link check passed: ${checked} root-relative links resolve to a built file or a _redirects rule.`);
