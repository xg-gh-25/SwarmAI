/**
 * The UI's strings, one object per language, put together from one file per namespace.
 *
 * A file's path is its key path: `en/chat.json` holds `chat.*`, `en/ui/ChatPage.json`
 * holds `ui.ChatPage.*`. Two changes that add strings to different components so touch
 * different files and never conflict. The app, the tests and the tools read these two
 * objects (or the folders), never a copy; src/i18n/__tests__/locale-files.test.ts holds
 * the shape.
 *
 * @exports en, zh
 */

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- a tree of strings of any depth, read by key path
type Strings = Record<string, any>;

const files = import.meta.glob<Strings>('./{en,zh}/**/*.json', { eager: true, import: 'default' });

function language(name: 'en' | 'zh'): Strings {
  const root: Strings = {};
  for (const [path, strings] of Object.entries(files)) {
    const [, lang, ...keys] = path.replace(/\.json$/, '').split('/');
    if (lang !== name) continue;
    const last = keys.pop() as string;
    keys.reduce((node, key) => (node[key] ??= {}), root)[last] = strings;
  }
  return root;
}

export const en = language('en');
export const zh = language('zh');
