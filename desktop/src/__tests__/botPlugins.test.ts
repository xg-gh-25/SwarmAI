/**
 * The line between the shared app and the Bot plugins (designs 2026-12-30-bots-as-plugins §3,
 * 2026-12-30-all-bots-as-plugins §2.4).
 *
 * 1. Shared code imports no plugin; only the list (components/bots/plugins.ts) does.
 * 2. A plugin imports shared modules from ALLOWED only, and never another plugin (one exception while one
 *    replaces the other: TAKES_OVER).
 * 3. The page and the backend (backend/bot_plugins) list the same plugins.
 * 4. The shared Bots pages do not ask which Bot it is: nothing in them is compared with, or keyed
 *    by, a name a plugin registers there (a Bot, an input, a kind of source, an action).
 * 5. A shared page takes no look from a plugin's stylesheet, which goes with the plugin.
 * 6. No shared file makes a value of the list of plugins while the app's files load.
 *
 * It reads the sources and nothing else (tests are left out: they are not shipped). It is there
 * for a slip, not against somebody who means to go around it.
 */
import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
import { join, posix } from 'node:path';
import ts from 'typescript';
import * as pagePlugins from '../components/bots/plugins';

const SRC = join(__dirname, '..');
const LIST = 'components/bots/plugins.ts';
/** What a plugin may use of the app. One more is a decision: add it here, where it is seen. */
const ALLOWED = [
  'components/bots/botPlugin',        // what it fills in
  'components/bots/kit',              // the parts and the state of a Bot's page
  'components/bots/decisions',        // what a Bot asks about itself, and what it keeps track of
  'components/bots/homeParts',        // a section on the overview of Bots
  'components/bots/waits',            // the kinds of what waits, and their words
  'components/bots/SettingRow',       // one decision in the settings every Bot has
  'components/bots/reply',            // an answer the person writes, and its draft
  'components/common/settingsEvents', // the way to the app's own settings
  'components/inbox/chatPrompt',      // somebody else's words in a prompt, as data
  'components/inbox/parts',           // how a day and an hour are written
  'components/layout/OverlayState',   // loading, could not be read
  'components/layout/botsText',
  'components/layout/overlayQueries', // a read given up with its page; read again after a write
  'components/layout/overlayShell',   // how a time is written there
  'components/overlay',               // a label and a hint in a form
  'components/look',                  // cards, buttons, marks
  'hooks/useLayer',
  'services/api',
  'services/bots',
  'services/ddd',                     // the person's Brains, to name one
  'services/inbox',                   // what the message layer collected, whoever shows it
  'services/tauri',
  'utils/clipboard',
  'utils/openExternal',
];
/** A plugin that is built beside the one it replaces, on its parts. The last step of docs/design/2026-12-31-social-bot.md
 *  moves what is still used and takes this line out; it holds only while the new one is in no list. */
const TAKES_OVER: Readonly<Record<string, string>> = { social: 'publishing' };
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
    if (other) return other === own || TAKES_OVER[own] === other ? [] : [`${file} imports the plugin ${other}: plugins do not import each other`];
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

  it('the plugin that takes over another\'s parts is in no list yet', () => {
    expect(Object.keys(TAKES_OVER).filter((p) => p in pagePlugins && TAKES_OVER[p] in pagePlugins)).toEqual([]);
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

it('no shared page takes its look from a plugin\'s stylesheet', () => {
  const classes = (own: boolean) => new Set(sources.filter(({ file }) => file.endsWith('.css') && inPlugin(file) === own)
    .flatMap(({ text }) => [...text.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/\.(bt-[\w-]+)(?=[^{}]*\{)/g)].map((m) => m[1])));
  const shared = classes(false);
  const theirs = [...classes(true)].filter((c) => !shared.has(c));
  expect(theirs).toEqual(expect.arrayContaining(['bt-queue', 'bt-lead', 'bt-two']));     // the stylesheets were read at all
  const uses = new RegExp(`(?<![\\w-])(?:${theirs.join('|')})(?![\\w-])`);
  expect(sources.filter(({ file, text }) => file.endsWith('.tsx') && !inPlugin(file) && uses.test(text)).map(({ file, text }) => `${file}: ${uses.exec(text)?.[0]}`)).toEqual([]);
});

const BACKEND = join(SRC, '../../backend/bot_plugins');
/** The strings in the first tuple or dict called *name* at the margin of a Python file of names. */
function namesIn(text: string, name: string): string[] {
  const body = new RegExp(`^${name}(?:: [^=]+)? = ([({][\\s\\S]*?[)}])(?=\\n\\S|\\n*$)`, 'm').exec(text)?.[1] ?? '';
  if (body.startsWith('(')) return [...body.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  return [...body.matchAll(/^(?:\{| {4})"([^"]+)":/gm)].map((m) => m[1]);
}
const backendPlugins = namesIn(readFileSync(join(BACKEND, '__init__.py'), 'utf8'), 'PLUGINS');

it('the page and the backend have the same plugins', () => {
  expect(Object.keys(pagePlugins).sort()).toEqual([...backendPlugins].sort());
});

const parsed = (file: string, text: string) =>
  ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);

/** The names of *names* that *text* compares something with, looks up, or keys a table by. */
function asked(file: string, text: string, names: ReadonlySet<string>): string[] {
  const out: string[] = [];
  const named = (n: ts.Node) => { if ((ts.isStringLiteralLike(n) || ts.isIdentifier(n)) && names.has(n.text.split(':')[0])) out.push(`${file}: ${n.text}`); };
  const literal = (n: ts.Node) => { if (ts.isStringLiteralLike(n)) named(n); };
  const equals = [ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken];
  const root = parsed(file, text);
  /** The texts in a list or a set, written there or in a constant of the file. */
  const listed = (n: ts.Node): readonly ts.Node[] => {
    if (ts.isArrayLiteralExpression(n)) return n.elements;
    if (ts.isAsExpression(n) || ts.isParenthesizedExpression(n)) return listed(n.expression);
    if (ts.isNewExpression(n)) return (n.arguments ?? []).flatMap((a) => listed(a));
    if (!ts.isIdentifier(n)) return [];
    const of = root.statements.flatMap((s) => (ts.isVariableStatement(s) ? [...s.declarationList.declarations] : [])).find((d) => ts.isIdentifier(d.name) && d.name.text === n.text);
    return of?.initializer && !ts.isIdentifier(of.initializer) ? listed(of.initializer) : [];
  };
  const walk = (n: ts.Node): void => {
    if (ts.isBinaryExpression(n) && equals.includes(n.operatorToken.kind)) { literal(n.left); literal(n.right); }
    else if (ts.isCaseClause(n)) literal(n.expression);
    else if (ts.isPropertyAssignment(n)) named(n.name);
    else if (ts.isElementAccessExpression(n)) literal(n.argumentExpression);
    else if (ts.isPropertyAccessExpression(n) && ['includes', 'has'].includes(n.name.text)) listed(n.expression).forEach(literal);
    else if (ts.isCallExpression(n) && ts.isPropertyAccessExpression(n.expression) && ['get', 'has', 'startsWith'].includes(n.expression.name.text)) n.arguments.slice(0, 1).forEach(literal);
    ts.forEachChild(n, walk);
  };
  walk(root);
  return out;
}

describe('the shared Bots pages do not ask which Bot it is', () => {
  // what each manifest names: a plugin that is added is in it without a change here
  const names = new Set(backendPlugins.flatMap((p) => {
    const text = readFileSync(join(BACKEND, p, 'manifest.py'), 'utf8');
    return [p, ...['IDS', 'TEMPLATES', 'INPUTS', 'SOURCES', 'ACTIONS'].flatMap((x) => namesIn(text, x))];
  }));
  /** The shared Bots pages, and what the app reads for them before they are opened. */
  const SHARED = /^(components\/(bots\/|inbox\/|layout\/([Bb]ots?[A-Z]|overlay(Queries|Chunks)\.ts))|services\/(bots|inbox)\.ts)/;
  const shared = sources.filter(({ file }) => SHARED.test(file) && !file.endsWith('.css'));

  it('in none of them', () => {
    expect([...names]).toEqual(expect.arrayContaining(['inbox', 'calendar', 'code_review', 'github', 'feed', 'signals', 'xiaohongshu', 'publish_review']));
    expect(shared.length).toBeGreaterThan(20);   // the folders were read at all
    expect(shared.flatMap(({ file, text }) => asked(file, text, names))).toEqual([]);
  });

  it.each([
    ["row.id === 'inbox' ? a : b", 1], ["if ('code_review' !== kind) go();", 1], ["switch (k) { case 'feed': break; }", 1],
    ["const HUE = { github: 2, 'signals': 3 };", 2], ["LOOKS['github']; ['slack', 'feed'].includes(kind);", 2],
    ["const OWN = ['a', 'inbox'] as const; OWN.includes(id);", 1], ["new Set(['inbox']).has(id);", 1], ["kind.startsWith('feed:') || looks.get('github');", 2],
    ["const s = t('ui.Bots.name_github'); // id === 'inbox'\nread(inbox); x === 'deck'; f(['inbox']);", 0],
  ])('%s', (text, n) => { expect(asked('x.ts', text, names)).toHaveLength(n); });
});

it('the guide names every entry a plugin can fill in', () => {
  const file = 'components/bots/botPlugin.ts';
  const of = parsed(file, readFileSync(join(SRC, file), 'utf8')).statements.find((s): s is ts.InterfaceDeclaration => ts.isInterfaceDeclaration(s) && s.name.text === 'BotPlugin');
  const names = of!.members.map((m) => (m.name as ts.Identifier).text);
  const guide = readFileSync(join(SRC, '../../docs/bot-plugins.md'), 'utf8');
  expect(names.length).toBeGreaterThan(20);
  expect(names.filter((n) => !guide.includes(`\`${n}\``))).toEqual([]);
});

/** What *text* makes of the plugins while its module loads: a call or a read of what it imports from
 *  ./botPlugin or ./plugins, also through its own functions, outside every function. A plugin's files read shared
 *  ones, so the list may not be whole then, and the page fails with whoever is opened first. */
function madeWhileLoading(file: string, text: string): string[] {
  const root = parsed(file, text);
  const reads = new Set<string>();
  for (const s of root.statements) {
    if (!ts.isImportDeclaration(s) || !/(^|\/)(botPlugin|plugins)$/.test((s.moduleSpecifier as ts.StringLiteral).text) || s.importClause?.isTypeOnly) continue;
    const of = s.importClause?.namedBindings;
    if (of && ts.isNamespaceImport(of)) reads.add(of.name.text);
    else if (of) of.elements.filter((e) => !e.isTypeOnly).forEach((e) => reads.add(e.name.text));
  }
  if (!reads.size) return [];
  /** The first name of *reads* in *n* that is evaluated with it; *deep*: also in the functions in it. */
  const used = (n: ts.Node, deep: boolean): string | undefined => {
    if (ts.isTypeNode(n) || ts.isImportDeclaration(n) || !deep && (ts.isFunctionLike(n) || ts.isExportDeclaration(n))) return undefined;
    if (ts.isIdentifier(n) && reads.has(n.text) && !(ts.isPropertyAccessExpression(n.parent) && n.parent.name === n) && !(ts.isPropertyAssignment(n.parent) && n.parent.name === n)) return n.text;
    return ts.forEachChild(n, (c) => used(c, deep));
  };
  // the file's own functions that read the list do it when they are called
  const own = root.statements.flatMap((s): [string, ts.Node][] => (ts.isFunctionDeclaration(s) && s.name && s.body ? [[s.name.text, s.body]]
    : ts.isVariableStatement(s) ? s.declarationList.declarations.flatMap((d): [string, ts.Node][] => (ts.isIdentifier(d.name) && d.initializer && ts.isFunctionLike(d.initializer) ? [[d.name.text, d.initializer]] : [])) : []));
  for (let more = true; more;) {
    more = false;
    for (const [name, body] of own) if (!reads.has(name) && ts.forEachChild(body, (c) => used(c, true))) { reads.add(name); more = true; }
  }
  return root.statements.flatMap((s) => {
    const parts: ts.Node[] = ts.isVariableStatement(s) ? s.declarationList.declarations.flatMap((d) => (d.initializer ? [d.initializer] : [])) : ts.isFunctionDeclaration(s) ? [] : [s];
    return parts.flatMap((p) => { const name = used(p, false); return name ? [`${file}:${root.getLineAndCharacterOfPosition(s.getStart()).line + 1} reads the Bot plugins (${name}) while the app loads`] : []; });
  });
}

describe('nothing is made of the list of plugins while the app\'s files load', () => {
  it('in no shared file', () => {
    const read = sources.filter(({ file, text }) => !file.endsWith('.css') && !inPlugin(file) && /(botPlugin|plugins)'/.test(text));
    expect(read.map((x) => x.file)).toEqual(expect.arrayContaining(['components/bots/botPlugin.ts', 'components/bots/HomePage.tsx', 'components/settings/app/GetBack.tsx']));
    expect(read.flatMap(({ file, text }) => madeWhileLoading(file, text))).toEqual([]);
  });

  const FROM = "import { plugins, addsTo, type BotPlugin } from './botPlugin';\n";
  it.each([
    ['a value', `${FROM}const KINDS = plugins().flatMap((p) => p.waits ?? []);`, 1],
    ['through a function of its own', `${FROM}const of = (x: number) => plugins()[x];\nfunction two() { return of(2); }\nexport const T = { a: two() };`, 1],
    ['the list itself', "import * as list from './plugins';\nconst M = new Map(Object.entries(list));", 1],
    ['a statement', `${FROM}if (addsTo(x)) go();`, 1],
    ['when it is used', `${FROM}const kinds = () => plugins();\nexport function Page({ p }: { p: BotPlugin }) { return kinds().length; }\nconst o = { run: () => addsTo(x) };`, 0],
    ['a word of the same name', "import { x } from './other';\nconst plugins = [x];\nconst y = plugins.length;", 0],
  ])('%s', (_what, text, n) => { expect(madeWhileLoading('components/bots/x.tsx', text)).toHaveLength(n); });
});
