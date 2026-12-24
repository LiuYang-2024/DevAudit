import { readdir, readFile } from 'node:fs/promises'
import path from 'node:path'
const files = await readdir('dist', { recursive: true })
let links = 0,
  scanned = 0
for (const name of files.filter((f) => /\.(html|css|js|mjs|svg|json)$/i.test(f))) {
  const src = await readFile(path.join('dist', name), 'utf8')
  scanned++
  const urls = new Set(
    src.match(/(?:https?:)?\/\/[a-z0-9.-]+\.[a-z]{2,}(?::\d+)?(?:\/[^"'\s)<>`{}]*)?/gi),
  )
  for (const url of urls) {
    // React includes XML namespace constants and diagnostic documentation URLs.
    if (/^https?:\/\/(www\.w3\.org|react\.dev|reactjs\.org)\//.test(url)) continue
    console.error(name, url)
    links++
  }
  if (
    /(?:src|href)\s*=\s*["'](?:https?:)?\/\/|(?:url\(|@import\s+)\s*["']?(?:https?:)?\/\//i.test(src)
  ) {
    console.error(name, 'external asset reference')
    links++
  }
}
const fonts = files.filter((f) => f.endsWith('.woff2'))
console.log(
  'dist:',
  scanned,
  'text files,',
  fonts.length,
  'local woff2 files,',
  links,
  'external references',
)
if (!scanned || !fonts.length || links) process.exitCode = 1
