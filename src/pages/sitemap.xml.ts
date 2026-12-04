import { execFileSync } from 'node:child_process';
import type { APIRoute } from 'astro';
import { getCollection } from 'astro:content';

export const prerender = true;

const FALLBACK_SITE = 'https://physproof.thisness.us';
const BUILD_DATE = new Date().toISOString().slice(0, 10);

/**
 * Last commit date (YYYY-MM-DD) touching `paths`, or of the whole repository when no path is given.
 * Falls back to the build date when git or the history is unavailable. In a shallow clone every file
 * reports the checkout commit's date, which is later than the true change but never stale.
 */
function lastCommitDate(...paths: string[]): string {
  try {
    const out = execFileSync('git', ['log', '-1', '--format=%cs', '--', ...paths], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    return /^\d{4}-\d{2}-\d{2}$/.test(out) ? out : BUILD_DATE;
  } catch {
    return BUILD_DATE;
  }
}

export const GET: APIRoute = async ({ site }) => {
  const origin = (site?.toString() ?? FALLBACK_SITE).replace(/\/$/, '');
  const papers = await getCollection('papers');
  const journal = await getCollection('journal');
  // Static pages are assembled from shared layouts and public/data, so they take the newest commit date.
  const siteLastmod = lastCommitDate();

  const staticPaths = [
    '/',
    '/papers/',
    '/papers/archive/',
    '/journal/',
    '/live/',
    '/explore/',
    '/atlas/',
    '/argon/',
  ];

  const entryLastmod = (filePath: string | undefined) => (filePath ? lastCommitDate(filePath) : siteLastmod);
  const pages: { path: string; lastmod: string }[] = [
    ...staticPaths.map((path) => ({ path, lastmod: siteLastmod })),
    ...papers.map((p) => ({ path: `/papers/${p.id}/`, lastmod: entryLastmod(p.filePath) })),
    ...journal.map((j) => ({ path: `/journal/${j.id}/`, lastmod: entryLastmod(j.filePath) })),
  ];

  const urls = pages
    .map(
      ({ path, lastmod }) => `  <url>
    <loc>${origin}${path}</loc>
    <lastmod>${lastmod}</lastmod>
  </url>`
    )
    .join('\n');

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${urls}
</urlset>
`;

  return new Response(xml, {
    headers: { 'Content-Type': 'application/xml; charset=utf-8' },
  });
};
