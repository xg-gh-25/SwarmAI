/**
 * fixtures — the large files the Canvas measurement opens (measure.mjs), made the same every
 * time: no clock, no random source of the machine.
 *
 * The Markdown one is shaped like a Brain's own documents: thousands of list entries of a few
 * lines each under a few dozen headings, long paragraphs, some code, tables, Chinese, and links
 * whose addresses stand at the end of the file.
 *
 * @exports files, makeMarkdown, NEAR_THE_END, FOUND_ONCE
 */

/** A heading and a word of the Markdown file, both near its end. */
export const NEAR_THE_END = 'Closing section';
export const FOUND_ONCE = 'zanzibar-7431';

const WORDS = ('the canvas shows a long document in pieces and keeps the place while someone reads a decision '
  + 'about delivery review tools sessions memory project branch commit measure window scroll heading outline comment '
  + 'edit result because when after before without with from into over under every other value number').split(' ');
const HAN = '画布打开很长的文档时只画出屏幕附近的部分其余的分成小段慢慢读入不会卡住输入也不会让位置跳动';

/** A small generator with a fixed start (mulberry32). */
function dice(seed) {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function writer(seed) {
  const roll = dice(seed);
  const pick = (from) => from[Math.floor(roll() * from.length)];
  const words = (n) => Array.from({ length: n }, () => pick(WORDS)).join(' ');
  const han = (n) => { const at = Math.floor(roll() * (HAN.length - 12)); return HAN.slice(at, at + Math.min(n, 12)); };
  return { roll, pick, words, han };
}

/** *bytes*: about how long. Its list entries are about 330 characters each: 6,000 in 2 MB. */
export function makeMarkdown(bytes = 2_000_000) {
  const { roll, words, han } = writer(7);
  const out = ['# A large document', '', `It has ${words(40)}.`, ''];
  let size = 200;
  const put = (...lines) => { for (const l of lines) { out.push(l); size += l.length + 1; } };
  let entry = 0;
  for (let part = 1; size < bytes - 6000; part++) {
    put(`## Part ${part}: ${words(4)}`, '', `${words(90)}. ${han(12)}，${han(10)}。 See [the reference][ref-${part % 7}] and \`tools/${part}.py\`.`, '');
    if (part % 3 === 0) put('```python', ...Array.from({ length: 12 }, (_, i) => `def step_${i}(value):  # ${words(4)}`), '```', '');
    if (part % 4 === 0) put('| name | value | note |', '| --- | --- | --- |', ...Array.from({ length: 10 }, (_, i) => `| ${words(2)} | ${i} | ${words(5)} |`), '');
    put(`### Entries of part ${part}`, '');
    for (let i = 0; i < 180 && size < bytes - 6000; i++) {
      entry += 1;
      put(`- [decision] **Entry ${entry}: ${words(6)}** ${words(16)}, \`path/to/file_${entry}.ts\` ${roll() < 0.2 ? han(12) : words(3)}. **Why:** ${words(14)}.`,
        `  <!-- source:S${entry % 9} -->`);
    }
    put('');
  }
  put(`## ${NEAR_THE_END}`, '', `Here stands ${FOUND_ONCE}, once. ${words(60)}.`, '', ...Array.from({ length: 12 }, () => `${words(70)}.\n`));
  put(...Array.from({ length: 7 }, (_, i) => `[ref-${i}]: https://example.com/reference/${i} "Reference ${i}"`), '');
  return out.join('\n');
}

/** One list with nothing else round it: no blank line, no heading to cut at. */
function oneList(bytes) {
  const { words } = writer(11);
  const out = ['# One list', ''];
  for (let i = 1, size = 0; size < bytes; i++) { const l = `${i}. ${words(40)}`; out.push(l); size += l.length + 1; }
  return `${out.join('\n')}\n`;
}

function html(bytes) {
  const { words } = writer(3);
  const out = ['<!doctype html><html><head><meta charset="utf-8"><title>Large page</title><style>body{font:15px/1.6 system-ui;margin:2rem}</style></head><body><h1>Large page</h1>'];
  for (let i = 0, size = 0; size < bytes; i++) {
    const l = i % 40 ? `<p id="p${i}">${words(40)}</p>` : `<h2>Part ${i / 40}</h2>`;
    out.push(l); size += l.length + 1;
  }
  return `${out.join('\n')}\n</body></html>\n`;
}

function code(bytes) {
  const { words, pick } = writer(5);
  const out = [];
  for (let i = 0, size = 0; size < bytes; i++) {
    const l = pick([`export function step${i}(value: number): string {`, `  const total${i} = value * ${i} + 1; // ${words(5)}`,
      `  if (total${i} > 10) return \`step ${i}: \${total${i}}\`;`, '}', '', `  /* ${words(12)} */`]);
    out.push(l); size += l.length + 1;
  }
  return out.join('\n');
}

function csv(rows) {
  const { words, roll } = writer(9);
  const out = ['id,name,amount,date,city,note'];
  for (let i = 1; i <= rows; i++) out.push(`${i},${words(2)},${(roll() * 1000).toFixed(2)},2026-0${1 + (i % 9)}-1${i % 9},${words(1)},"${words(6)}, ${words(2)}"`);
  return `${out.join('\n')}\n`;
}

function json(bytes, indent) {
  const { words, roll } = writer(13);
  const items = [];
  for (let i = 0, size = 0; size < bytes; i++) {
    const it = { id: i, name: words(3), value: Math.round(roll() * 1e6), tags: [words(1), words(1)], note: words(12) };
    items.push(it); size += JSON.stringify(it, null, indent).length + (indent ? 40 : 1);
  }
  return JSON.stringify({ items }, null, indent);
}

/** The older text a file is compared with in Changes: a line in every 400 another one. */
function older(text) {
  return text.split('\n').map((l, i) => (i % 400 === 200 ? `${l} (as it was)` : l)).join('\n');
}

/** What a document seldom has, all at once: a very long code block and table, one endless line,
 *  footnotes and addresses by the thousand, an entry with thousands in it. */
function odd() {
  const { words } = writer(17);
  const many = (n, of) => Array.from({ length: n }, (_, i) => of(i)).join('\n');
  return ['# Odd parts', `\`\`\`ts\n${code(300_000)}\n\`\`\``, `| name | value | note |\n| --- | --- | --- |\n${many(2500, (i) => `| ${words(2)} | ${i} | ${words(8)} |`)}`,
    words(1).repeat(30_000), many(1500, (i) => `Said once[^n${i}] and [there][far-${i}].\n`), `- one entry\n${many(4000, (i) => `  - with ${i} in it`)}`,
    many(1500, (i) => `[far-${i}]: https://example.com/far/${i}`), many(1500, (i) => `[^n${i}]: ${words(9)}\n`), makeMarkdown(60_000)].join('\n\n');
}

/** name → text; `before`: what is committed of it. */
export function files() {
  const changed = makeMarkdown(1_500_000);
  const source = code(1_500_000);
  return {
    'small.md': { text: makeMarkdown(60_000) },
    // the longest the editor keeps in the browser's text box, with colours (editorLimits)
    'medium.md': { text: makeMarkdown(97_000) },
    'medium.ts': { text: code(97_000) },
    'large.md': { text: makeMarkdown(2_000_000) },
    'list.md': { text: oneList(1_000_000) },
    'odd.md': { text: odd() },
    'large.html': { text: html(2_000_000) },
    'large.ts': { text: code(1_000_000) },
    'rows.csv': { text: csv(10_000) },
    'large.json': { text: json(2_000_000, 2) },
    'one-line.json': { text: json(2_000_000, 0) },
    'changed.md': { text: changed, before: older(changed) },
    'changed.ts': { text: source, before: older(source) },
  };
}
