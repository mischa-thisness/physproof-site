// Keeps the Content-Security-Policy in public/_headers in step with the built site.
//
//   node scripts/check-csp.mjs           # after `npm run build`: fail if dist/ needs something the CSP forbids
//   node scripts/check-csp.mjs --write   # rewrite the script-src hash list in public/_headers from dist/
//
// Checks every dist/**/*.html file for:
//   - inline <script> blocks whose sha256 is not listed in script-src (theme init, Astro island loaders,
//     the /atlas shell). Hashes are over LF-normalised text, matching the Linux CI build that deploys.
//   - inline event-handler attributes (onclick=...) and javascript: URLs, which a hash-based CSP blocks.
//   - <script src> pointing at another origin (the site self-hosts every script).
// Any edit to an inline script changes its hash: rebuild, run with --write, rebuild, and commit _headers.
import { createHash } from 'node:crypto';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DIST = path.join(ROOT, 'dist');
const HEADERS = path.join(ROOT, 'public', '_headers');
const WRITE = process.argv.includes('--write');
const CSP_LINE_RE = /^(\s*Content-Security-Policy(?:-Report-Only)?:\s*)(.*)$/;

const walk = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]
  );

let htmlFiles;
try {
  htmlFiles = walk(DIST).filter((f) => f.endsWith('.html'));
} catch {
  console.error('ERROR: dist/ not found; run `npm run build` first.');
  process.exit(1);
}

const errors = [];
const needed = new Map(); // hash -> first file that needs it
for (const file of htmlFiles) {
  const rel = path.relative(DIST, file).split(path.sep).join('/');
  const html = readFileSync(file, 'utf8');
  for (const m of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi)) {
    const attrs = m[1];
    const src = attrs.match(/\bsrc\s*=\s*["']?([^"'\s>]+)/i);
    if (src) {
      if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(src[1])) errors.push(`${rel}: external script ${src[1]}`);
      continue;
    }
    const type = (attrs.match(/\btype\s*=\s*["']?([^"'\s>]+)/i) || [])[1];
    if (type && !/^(?:module|text\/javascript|application\/javascript)$/i.test(type)) continue; // data blocks
    const body = m[2].replace(/\r\n/g, '\n');
    const hash = `'sha256-${createHash('sha256').update(body, 'utf8').digest('base64')}'`;
    if (!needed.has(hash)) needed.set(hash, rel);
  }
  for (const m of html.matchAll(/<[a-z][a-z0-9-]*\b[^>]*?\s(on[a-z]+)\s*=/gi)) {
    errors.push(`${rel}: inline event handler ${m[1]}= is blocked by the CSP`);
  }
  if (/\b(?:href|src|action)\s*=\s*["']?\s*javascript:/i.test(html)) {
    errors.push(`${rel}: javascript: URL is blocked by the CSP`);
  }
}

const headersText = readFileSync(HEADERS, 'utf8');
const eol = headersText.includes('\r\n') ? '\r\n' : '\n';
const lines = headersText.split(/\r?\n/);
const cspLines = lines.map((l, i) => [l, i]).filter(([l]) => CSP_LINE_RE.test(l) && /(?:^|;)\s*script-src\b/.test(l));
if (cspLines.length === 0) {
  console.error('ERROR: public/_headers has no Content-Security-Policy(-Report-Only) line with a script-src directive.');
  process.exit(1);
}

const sorted = [...needed.keys()].sort();
if (WRITE) {
  for (const [line, i] of cspLines) {
    const [, prefix, value] = line.match(CSP_LINE_RE);
    const directives = value.split(';').map((d) => d.trim()).filter(Boolean).map((d) => {
      if (!/^script-src\b/.test(d)) return d;
      const kept = d.split(/\s+/).slice(1).filter((t) => !/^'sha(?:256|384|512)-/.test(t));
      return ['script-src', ...kept, ...sorted].join(' ');
    });
    lines[i] = prefix + directives.join('; ');
  }
  writeFileSync(HEADERS, lines.join(eol));
  console.log(`Wrote ${sorted.length} script-src hashes to public/_headers. Rebuild so dist/_headers picks them up.`);
} else {
  for (const [line] of cspLines) {
    const scriptSrc = line.match(CSP_LINE_RE)[2].split(';').map((d) => d.trim()).find((d) => /^script-src\b/.test(d)) || '';
    const allowed = new Set(scriptSrc.split(/\s+/));
    const name = line.trim().split(':')[0];
    for (const [hash, rel] of needed) {
      if (!allowed.has(hash)) errors.push(`${rel}: inline script ${hash} is not in ${name} script-src (run node scripts/check-csp.mjs --write)`);
    }
    for (const token of allowed) {
      if (/^'sha256-/.test(token) && !needed.has(token)) console.warn(`warning: ${name} lists unused hash ${token}`);
    }
  }
}

if (errors.length) {
  for (const e of errors) console.error(`ERROR: ${e}`);
  process.exit(1);
}
console.log(`CSP ok: ${htmlFiles.length} HTML files, ${needed.size} distinct inline scripts, all allowed.`);
