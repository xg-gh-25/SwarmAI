// The steps of Xiaohongshu's publish page. window.mjs calls them with its tools.
//
// The person clicks the picture tab and publishes: the page keeps copies of those buttons that
// are not meant to be seen, made to tell a program from a person. Nothing here looks for either.
// Labels are the page's own words, for the person to find what was left to them.

export const locale = 'zh-CN';
export const atSignIn = (url) => /\/login\b/.test(url);
export const published = (url) => /\/publish\/success\b|[?&]published=true\b/.test(url);

const FIELD = 'input.upload-input';
const TITLE = 'div.d-input input:visible';
const TEXT = 'div.tiptap[contenteditable="true"]:visible';
const TOPIC_OFFER = '#creator-editor-topic-container .item:visible';
const DECLARATION = '添加内容类型声明';
const DECLARATION_OPTION = 'div.declaration-drop-down div.d-option-content:visible';
const MADE_WITH_AI = '笔记含AI合成内容';
const PICTURES = /jpe?g|png|webp|image/i;
const END_OF_TEXT = process.platform === 'darwin' ? 'Meta+ArrowDown' : 'Control+End';
// a topic's name, alone or with its count behind it: 组织 is not 组织学
const named = (tag) => new RegExp(`^\\s*#?\\s*${tag.replace(/[\\^$.*+?()[\]{}|/]/g, '\\$&')}(?!\\p{L})`, 'iu');

export const upload = async (t, note, publishUrl) => {
  const { page } = t;
  const pages = note.kind === 'pages';
  const field = page.locator(FIELD);
  const title = page.locator(TITLE);
  const text = page.locator(TEXT);
  const form = async () => await title.count() > 0 || await text.count() > 0;
  const fieldIsRight = async () => {
    for (const one of await field.all()) {
      if (PICTURES.test(await one.getAttribute('accept') ?? '') === pages) return true;
    }
    return false;
  };

  await t.open(publishUrl);
  const label = pages ? '上传图片' : '上传视频';
  do {                                       // again from the start when a sign-in emptied the page
    t.left.length = 0;
    t.step('upload', 'todo');
    if (pages) t.step('choose', 'now');
    while (!await t.until(async () => await fieldIsRight() || await form()));   // or the person added the files
    if (pages) t.step('choose', 'done');
    t.step('upload', 'now');
    if (!await form() && !await t.control(label, async () => (await t.only(field)).setInputFiles(note.files))) {
      t.step('upload', 'person', label);
    }
  } while (!await t.until(form));            // it comes with the files, whoever gave them; a film's after minutes
  t.step('upload', 'done');
  t.left.length = 0;
  await t.sleep(1_000);

  t.step('fill', 'now');
  await t.control('标题', async () => {
    await t.press(await t.only(title));
    await title.fill(note.title, { timeout: 1_000 });
  });
  const written = await t.control('正文', async () => {
    await t.press(await t.only(text));
    await page.keyboard.insertText(note.body);
  });
  if (note.tags.length) {
    await t.control('话题', async () => {
      if (!written) throw new Error('no text to put them under');
      await text.press(END_OF_TEXT);
      t.check();
      await text.press('Enter');
      for (const tag of note.tags) {
        t.check();
        // through the box, not the bare keyboard: the person may click elsewhere meanwhile
        await text.pressSequentially(`#${tag}`, { delay: 60 });
        // the word itself, for which offers of what was typed before are waited out; else the first
        // that has it
        const offers = page.locator(TOPIC_OFFER);
        const exact = offers.filter({ hasText: named(tag) }).first();
        const offer = await t.comes(exact, 5_000) ? exact : offers.filter({ hasText: tag }).first();
        const taken = await offer.count() > 0 && await t.press(offer).then(() => true, () => false);
        t.check();
        if (!taken) await text.pressSequentially(' ');       // no such topic: the plain word stays
        await t.sleep(400);
      }
    });
  }
  await t.control(DECLARATION, async () => {
    await t.press(await t.only(page.getByText(DECLARATION, { exact: true }).filter({ visible: true })));
    const option = page.locator(DECLARATION_OPTION).filter({ hasText: MADE_WITH_AI });
    await t.press(await t.only(option));
  });
  t.step('fill', t.left.length ? 'person' : 'done', t.left.join('、') || undefined);
};
