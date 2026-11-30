import type { APIRoute } from 'astro';
import { getCollection } from 'astro:content';

export const prerender = true;

const SITE = 'https://physproof.thisness.us';

export const GET: APIRoute = async () => {
  const papers = await getCollection('papers');
  const journal = await getCollection('journal');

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

  const dynamicPaths = [
    ...papers.map((p) => `/papers/${p.id}/`),
    ...journal.map((j) => `/journal/${j.id}/`),
  ];

  const lastmod = '2026-11-29';
  const urls = [...staticPaths, ...dynamicPaths]
    .map(
      (p) => `  <url>
    <loc>${SITE}${p}</loc>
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
