import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';

const siteKind = process.env.REACT_APP_SITE || 'map';
const siteUrl = siteKind === 'map1'
  ? 'https://map1.navernyborshchu.com'
  : 'https://map.navernyborshchu.com';
const apiUrl = process.env.SITEMAP_API_URL || 'https://api.navernyborshchu.com/api/borsches/?page_size=100';
const publicDir = path.resolve('public');

const escapeXml = (value) => String(value)
  .replaceAll('&', '&amp;')
  .replaceAll('<', '&lt;')
  .replaceAll('>', '&gt;')
  .replaceAll('"', '&quot;')
  .replaceAll("'", '&apos;');

async function fetchBorsches() {
  const rows = [];
  let next = apiUrl;
  while (next) {
    const response = await fetch(next, { headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error(`Borsch API returned ${response.status} for ${next}`);
    const payload = await response.json();
    if (!Array.isArray(payload.results)) throw new Error('Borsch API response has no results array');
    rows.push(...payload.results);
    next = payload.next;
  }
  return rows;
}

await mkdir(publicDir, { recursive: true });

if (siteKind === 'map1') {
  await writeFile(path.join(publicDir, 'robots.txt'), 'User-agent: *\nDisallow: /\n', 'utf8');
  console.log('Generated map1 robots.txt (noindex crawl policy); sitemap omitted from the build.');
  process.exit(0);
}

const borsches = await fetchBorsches();
const staticPaths = ['/', '/list', '/help', '/faq', '/app-guide', '/pamyat'];
const dynamicPaths = borsches
  .filter(({ id }) => id)
  .map(({ id, updated_at: updatedAt }) => ({ path: `/borsch/${id}`, updatedAt }))
  .sort((a, b) => a.path.localeCompare(b.path));
const urls = [
  ...staticPaths.map((urlPath) => ({ path: urlPath })),
  ...dynamicPaths,
];
const entries = urls.map(({ path: urlPath, updatedAt }) => {
  const loc = `  <loc>${escapeXml(new URL(urlPath, siteUrl).href)}</loc>`;
  const lastmod = updatedAt ? `\n  <lastmod>${escapeXml(new Date(updatedAt).toISOString())}</lastmod>` : '';
  return `<url>\n${loc}${lastmod}\n</url>`;
}).join('\n');
const sitemap = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${entries}\n</urlset>\n`;

await writeFile(path.join(publicDir, 'sitemap.xml'), sitemap, 'utf8');
await writeFile(path.join(publicDir, 'robots.txt'), `User-agent: *\nDisallow:\n\nSitemap: ${siteUrl}/sitemap.xml\n`, 'utf8');
console.log(`Generated sitemap.xml with ${urls.length} URLs (${dynamicPaths.length} borsches).`);
