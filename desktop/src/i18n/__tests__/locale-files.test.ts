/**
 * The locale folders keep the shape that lets two changes add strings without a conflict:
 * one file per namespace, in locales/en and locales/zh alike.
 *
 * What is tested (the real folders, and the objects the app loads from them):
 * - nothing but en/ and zh/ holds strings (an old branch merged late could bring the
 *   former one file per language back, which no code reads)
 * - every en file has its zh twin with the same keys, and the other way round
 * - a namespace lives in one file: no `x.json` beside a folder `x/`, no two names that
 *   differ only in case (one file on macOS), no file wrapped in its own name
 * - `ui` is the only folder, and every file in it is one component's strings
 * - what the app loads is exactly the files: path = key path, content = the file's
 */
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { en, zh } from '../locales';

type Tree = { [k: string]: string | Tree };
const ROOT = resolve(__dirname, '../locales');
const jsonFiles = (dir: string): string[] =>
  (readdirSync(dir, { recursive: true }) as string[]).map((p) => p.replace(/\\/g, '/')).filter((p) => p.endsWith('.json')).sort();
const read = (lang: string, file: string): Tree => JSON.parse(readFileSync(join(ROOT, lang, file), 'utf-8'));
const leaves = (t: Tree, pre = ''): string[] =>
  Object.entries(t).flatMap(([k, v]) => (typeof v === 'string' ? [`${pre}${k}`] : leaves(v, `${pre}${k}.`))).sort();

const EN = jsonFiles(join(ROOT, 'en'));
const ZH = jsonFiles(join(ROOT, 'zh'));

describe('locale files', () => {
  it('strings live only in locales/en and locales/zh', () => {
    expect(EN.length).toBeGreaterThan(100); // the folders were read at all
    expect(jsonFiles(ROOT).filter((p) => !/^(en|zh)\//.test(p))).toEqual([]);
  });

  it('every en file has its zh twin with the same keys', () => {
    expect(ZH).toEqual(EN);
    for (const file of EN) expect({ file, keys: leaves(read('zh', file)) }).toEqual({ file, keys: leaves(read('en', file)) });
  });

  it('a namespace lives in one file, named after it', () => {
    const names = EN.map((f) => f.replace(/\.json$/, ''));
    expect(names.filter((n) => !/^(ui\/)?[A-Za-z]\w*$/.test(n))).toEqual([]);
    expect(names).not.toContain('ui');
    const folded = names.map((n) => n.toLowerCase());
    expect(folded.filter((n, i) => folded.indexOf(n) !== i)).toEqual([]);
    for (const [lang, files] of [['en', EN], ['zh', ZH]] as const) {
      const wrapped = files.filter((f) => {
        const keys = Object.keys(read(lang, f));
        return keys.length === 0 || (keys.length === 1 && keys[0] === f.split('/').pop()!.replace(/\.json$/, ''));
      });
      expect(wrapped).toEqual([]);
    }
  });

  it('the app loads exactly these files, each at its key path', () => {
    for (const [lang, loaded] of [['en', en], ['zh', zh]] as const) {
      const { ui, ...top } = loaded;
      const parts = Object.fromEntries([
        ...Object.entries(top).map(([k, v]) => [`${k}.json`, v]),
        ...Object.entries(ui).map(([k, v]) => [`ui/${k}.json`, v]),
      ]);
      expect(Object.keys(parts).sort()).toEqual(EN);
      for (const file of EN) expect(parts[file]).toEqual(read(lang, file));
    }
  });
});
