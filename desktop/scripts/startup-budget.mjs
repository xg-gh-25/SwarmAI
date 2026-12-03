/**
 * startup-budget — what the app loads before its first screen, checked at build time.
 *
 * The startup set is the entry chunk and every chunk it imports statically (what
 * index.html loads and modulepreloads), read from the bundle itself, never guessed
 * from file names. Two rules, both decided from the bundle's own module list:
 *
 * 1. A third-party package that adds more than LIBRARY_FREE_BYTES to the startup set
 *    is on STARTUP_LIBRARIES, with why it must load at startup. A large library that
 *    only some content needs (highlight.js, mermaid, KaTeX, xterm, pdf.js) belongs in
 *    a chunk of its own, loaded on first use (src/utils/lazyLibs.ts); one that slips
 *    into the startup set by a static import fails the build and names the importer.
 * 2. The startup set stays under STARTUP_CEILING_BYTES: a smoke alarm, set well above
 *    what it is, so the app's own code and strings can grow with its features; only
 *    a jump (a library bundled in many small pieces, a vendored asset) reaches it.
 *
 * The app's own code is not counted against any list: it grows with the product. This
 * replaced a fixed byte cap on the main chunk (check-bundle-size.mjs), which was raised
 * by hand for every few KB of new code while four libraries that only some screens
 * need made up half the chunk.
 *
 * The plugin runs in `vite build` only; `judge` is the pure rule, tested on its own.
 *
 * @exports startupBudget, judge, startupChunks, packageOf, STARTUP_LIBRARIES,
 *   LIBRARY_FREE_BYTES, STARTUP_CEILING_BYTES
 */

/** Packages allowed to add more than LIBRARY_FREE_BYTES to the startup set, each with
 *  why the first screen needs it. Adding one is a decision: say why here. */
export const STARTUP_LIBRARIES = {
  'react-dom': 'renders the app',
  'react-router': 'the app routes',
  '@tanstack/query-core': 'every screen reads through the query cache',
  i18next: 'every string of the first screen',
  axios: 'the first screen calls the backend',
  '@tauri-apps/api': 'the desktop bridge (windows, files, events) the shell starts with',
  // react-markdown's pipeline: the chat, the first screen, renders markdown
  micromark: 'chat markdown (parser)',
  'micromark-core-commonmark': 'chat markdown (parser)',
  'mdast-util-to-hast': 'chat markdown (to HTML)',
  'mdast-util-to-markdown': 'chat markdown (GFM tables and lists)',
  vfile: 'chat markdown (the file each message is parsed as)',
  'property-information': 'chat markdown (HTML attributes)',
};

/** A package adding less than this to the startup set is not listed: small helpers. */
export const LIBRARY_FREE_BYTES = 30 * 1024;

/** The startup set's ceiling, in its JS chunks' bytes as written (minified; CSS is not
 *  counted): well above what it is, a smoke alarm. A package's share is its modules'
 *  rendered length, before minification, so it reads larger than its minified bytes. */
export const STARTUP_CEILING_BYTES = 4 * 1024 * 1024;

/** The npm package a bundled module id belongs to, or null for the app's own code and
 *  bundler helpers. */
export function packageOf(id) {
  const path = String(id).replace(/\\/g, '/');
  const at = path.lastIndexOf('/node_modules/');
  if (at < 0) return null;
  const parts = path.slice(at + '/node_modules/'.length).split('/');
  return parts[0].startsWith('@') ? `${parts[0]}/${parts[1]}` : parts[0];
}

/** The chunks the app loads at startup: each entry chunk and, transitively, the chunks
 *  it imports statically (dynamic imports are loaded later, on use). */
export function startupChunks(bundle) {
  const byName = new Map(Object.values(bundle).filter((c) => c.type === 'chunk').map((c) => [c.fileName, c]));
  const seen = new Set();
  const queue = [...byName.values()].filter((c) => c.isEntry);
  while (queue.length) {
    const chunk = queue.shift();
    if (seen.has(chunk)) continue;
    seen.add(chunk);
    for (const name of chunk.imports ?? []) {
      const next = byName.get(name);
      if (next && !seen.has(next)) queue.push(next);
    }
  }
  return [...seen];
}

/** The rule: the startup chunks' size, each package's share, and the problems (empty
 *  when the build may go on). A package's share is its modules' rendered length. */
export function judge(chunks, {
  libraries = STARTUP_LIBRARIES, freeBytes = LIBRARY_FREE_BYTES, ceiling = STARTUP_CEILING_BYTES,
} = {}) {
  const total = chunks.reduce((n, c) => n + Buffer.byteLength(c.code ?? '', 'utf8'), 0);
  const byPackage = new Map();
  for (const chunk of chunks) {
    for (const [id, info] of Object.entries(chunk.modules ?? {})) {
      const pkg = packageOf(id);
      if (!pkg) continue;
      const row = byPackage.get(pkg) ?? { bytes: 0, example: id };
      row.bytes += info?.renderedLength ?? 0;
      byPackage.set(pkg, row);
    }
  }
  const problems = [];
  for (const [pkg, row] of byPackage) {
    if (row.bytes > freeBytes && !Object.hasOwn(libraries, pkg)) {
      problems.push(`${pkg} adds ${kb(row.bytes)} to the startup chunks (${shortId(row.example)}). `
        + 'Load it on first use (a dynamic import, see src/utils/lazyLibs.ts), or add it to '
        + 'STARTUP_LIBRARIES in scripts/startup-budget.mjs with why the first screen needs it.');
    }
  }
  // a listed package no longer over the line is an exemption doing nothing: say so
  const unneeded = Object.keys(libraries).filter((pkg) => (byPackage.get(pkg)?.bytes ?? 0) <= freeBytes);
  if (total > ceiling) {
    problems.push(`the startup chunks are ${kb(total)}, over the ${kb(ceiling)} ceiling: find what jumped `
      + '(the list below) before raising it.');
  }
  return { total, byPackage, problems, unneeded };
}

function kb(n) {
  return `${Math.round(n / 1024).toLocaleString('en')} kB`;
}

function shortId(id) {
  const path = String(id).replace(/\\/g, '/');
  const at = path.lastIndexOf('/node_modules/');
  return at < 0 ? path : path.slice(at + 1);
}

/** The Vite plugin: judge the startup set after the bundle is written; fail on a problem. */
export function startupBudget() {
  return {
    name: 'swarmai-startup-budget',
    apply: 'build',
    generateBundle(_options, bundle) {
      const chunks = startupChunks(bundle);
      const { total, byPackage, problems, unneeded } = judge(chunks);
      const libraries = [...byPackage].filter(([, r]) => r.bytes > LIBRARY_FREE_BYTES)
        .sort((a, b) => b[1].bytes - a[1].bytes).map(([p, r]) => `${p} ${kb(r.bytes)}`);
      console.log(`startup-budget: ${kb(total)} in ${chunks.length} chunks (${chunks.map((c) => c.fileName).join(', ')}; `
        + `ceiling ${kb(STARTUP_CEILING_BYTES)}); libraries over ${kb(LIBRARY_FREE_BYTES)}: ${libraries.join(', ') || 'none'}`);
      if (unneeded.length) {
        this.warn(`startup-budget: listed but under ${kb(LIBRARY_FREE_BYTES)} in the startup chunks now `
          + `(remove from STARTUP_LIBRARIES): ${unneeded.join(', ')}`);
      }
      if (problems.length) this.error(`startup-budget:\n- ${problems.join('\n- ')}`);
    },
  };
}
