/**
 * The line between the shared app and the Bot plugins (design 2026-12-30-bots-as-plugins §3).
 *
 * 1. Shared code imports no plugin; only the list (components/bots/plugins.ts) does.
 * 2. A plugin imports shared modules from ALLOWED only, and never another plugin.
 * 3. Shared code names no Bot a plugin brings.
 *
 * 1 and 2 read the import statements of the sources and nothing else (tests are left out: they
 * are not shipped). It is there for a slip, not against somebody who means to go around it.
 */
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, posix } from 'node:path';
import ts from 'typescript';
import { PLUGINS } from '../components/bots/botPlugin';

const SRC = join(__dirname, '..');
const LIST = 'components/bots/plugins.ts';
/** What a plugin may use of the app. One more is a decision: add it here, where it is seen. */
const ALLOWED = [
  'components/bots/botPlugin',        // what it fills in
  'components/bots/kit',              // the parts and the state of a Bot's page
  'components/inbox/parts',           // how a day and an hour are written
  'components/layout/OverlayState',   // loading, could not be read
  'components/layout/botsText',
  'components/layout/overlayQueries', // a read given up with its page; read again after a write
  'components/look',                  // cards, buttons, marks
  'hooks/useLayer',
  'services/api',
  'services/bots',
  'services/tauri',
  'utils/clipboard',
];

function importsOf(file: string, text: string): string[] {
  const out: string[] = [];
  const add = (n: ts.Node | undefined) => { if (n && ts.isStringLiteralLike(n)) out.push(n.text); };
  const walk = (n: ts.Node): void => {
    if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) add(n.moduleSpecifier);
    else if (ts.isImportTypeNode(n) && ts.isLiteralTypeNode(n.argument)) add(n.argument.literal);
    else if (ts.isCallExpression(n) && n.expression.kind === ts.SyntaxKind.ImportKeyword) add(n.arguments[0]);
    ts.forEachChild(n, walk);
  };
  walk(ts.createSourceFile(file, text, ts.ScriptTarget.Latest, false, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS));
  return out;
}

const pluginOfPath = (path: string) => /^botPlugins\/([^/]+)/.exec(path)?.[1];

/** What *file* (a path under src/) imports across the line, each in words. */
function faults(file: string, text: string): string[] {
  const own = file.split('/').length > 2 ? pluginOfPath(file) : undefined;
  return importsOf(file, text).filter((x) => x.startsWith('.')).flatMap((spec) => {
    const target = posix.join(posix.dirname(file), spec).replace(/\/index$/, '');
    const other = pluginOfPath(target);
    if (!own) return other && file !== LIST ? [`${file} imports the plugin ${other}: only ${LIST} may`] : [];
    if (other) return other === own ? [] : [`${file} imports the plugin ${other}: plugins do not import each other`];
    return ALLOWED.includes(target) ? [] : [`${file} imports ${target}, which is not in ALLOWED`];
  });
}

const sources = (readdirSync(SRC, { recursive: true }) as string[]).map((p) => p.replace(/\\/g, '/'))
  .filter((p) => /\.(tsx?|css)$/.test(p) && !/(^|\/)__tests__\/|\.(test|spec)\.tsx?$/.test(p))
  .map((file) => ({ file, text: readFileSync(join(SRC, file), 'utf8') }));
const inPlugin = (file: string) => file.startsWith('botPlugins/');

describe('the line between the app and the Bot plugins', () => {
  // a path that leads into the folder has its name in it: the other files need no parse
  const read = sources.filter(({ file, text }) => !file.endsWith('.css') && (inPlugin(file) || text.includes('botPlugins')));

  it('no import crosses it', () => {
    expect(read.filter((x) => inPlugin(x.file)).length).toBeGreaterThan(10);   // the folder was read at all
    expect(read.map((x) => x.file)).toContain(LIST);
    expect(read.flatMap((x) => faults(x.file, x.text))).toEqual([]);
  });

  it('what is allowed is used: a line nobody needs goes', () => {
    const used = new Set(read.filter((x) => inPlugin(x.file)).flatMap(({ file, text }) =>
      importsOf(file, text).filter((s) => s.startsWith('.')).map((s) => posix.join(posix.dirname(file), s))));
    expect(ALLOWED.filter((x) => !used.has(x))).toEqual([]);
  });

  it('shared code names no Bot a plugin brings', () => {
    const ids = PLUGINS.flatMap((p) => p.ids);
    expect(ids.length).toBeGreaterThan(0);
    expect(sources.filter((x) => !inPlugin(x.file)).flatMap(({ file, text }) => ids.filter((id) => text.includes(id)).map((id) => `${file} names ${id}`))).toEqual([]);
  });

  it.each([
    ['shared code that imports a plugin', 'components/bots/HomePage.tsx', "import { mainOf } from '../../botPlugins/publishing/model';"],
    ['only its types', 'services/bots.ts', "import type { Note } from '../botPlugins/publishing/social';"],
    ['when it is needed', 'components/bots/GearPage.tsx', "const S = lazy(() => import('../../botPlugins/publishing/Settings'));"],
    ['passed on', 'components/bots/kit.tsx', "export * from '../../botPlugins/publishing';"],
    ['a file beside the plugins', 'botPlugins/all.ts', "import { publishing } from './publishing';"],
    ['a plugin that imports another', 'botPlugins/publishing/row.ts', "import { x } from '../weather';"],
    ['a plugin that imports what is not allowed', 'botPlugins/publishing/row.ts', "import { rosterRows } from '../../components/bots/roster';"],
    ['the same, for its types inline', 'botPlugins/publishing/row.ts', "let r: import('../../components/bots/roster').BotRow;"],
  ])('refuses %s', (_what, file, text) => { expect(faults(file, text)).toHaveLength(1); });

  it.each([
    ['the list', LIST, "export { publishing } from '../../botPlugins/publishing';"],
    ['its own files, what is allowed, and packages', 'botPlugins/publishing/deep/x.tsx', "import a from '../model';\nimport { Act } from '../../../components/look';\nimport { useState } from 'react';"],
    ['a comment or a text about one', 'components/bots/kit.tsx', "// import x from '../../botPlugins/publishing'\nexport const s = \"import '../../botPlugins/publishing'\";"],
  ])('allows %s', (_what, file, text) => { expect(faults(file, text)).toEqual([]); });
});
