import { expect, type Page, type Route } from '@playwright/test';

// What the walks of a page's fit share (page-fit-*.spec.ts, one a place): a page keeps its
// content inside itself, so nothing runs past its edge and nothing is cut off where no scroll
// can reach it. The question is the window's size, so every one of them is tagged @small and
// runs in both windows. A walk opens a view and looks; it goes no further (what a page does is
// another walk's), and never sets a window, a theme or a zoom of its own: in the regular
// window a page is already wider than where its layout last changes (but for Swarm Out, whose list
// sets a run's time on one line from 820 px on).
//
// The data is long, because short data hides a fault: a text with a long unbroken path and long
// Chinese text (the Inbox once grew past the page and cut off its actions and Send), a list of
// thirty Bots with long names, titles that are long or have no break in them. What only one
// place shows is in that place's file.

export const now = new Date().toISOString();
export const json = (route: Route, body: unknown) =>
  route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

export const LONG_PATH = '/Users/someone/Desktop/workspace/a-very-long-repository-name-without-any-break/src/components/layout/SomeVeryLongComponentName.tsx';
// a token with no break opportunity at all (a message id, a hash, text decoded wrongly):
// hyphens and slashes let a path wrap, this does not
export const TOKEN = 'ReferenceNumber'.repeat(8);   // plain letters: a secret scanner reads random-looking text as a key
export const ASK = '开发者你好：智能体编码的实际应用（第一集）— please review the attached plan and reply before the end of the week';
export const LONG_ASK = `${ASK} (${LONG_PATH})`;

const bot = (id: string, name: string, over: object = {}) => ({ id, name, kind: 'bot', group: 'work', status: 'online', status_reason: '',
  status_code: 'online', status_params: {}, attention_count: 0, last_wake_at: null, waits: {}, fresh: 0, ...over });
const BOT_NAMES = ['Release notes and dependency upgrade watcher for every repository', '竞品动态与价格变化每周跟踪助手', 'CR'];
const ROSTER = [
  bot('inbox', '', { kind: 'channel', plugin: 'inbox', attention_count: 3, waits: { reply: 2, due: 1 } }),
  ...Array.from({ length: 28 }, (_, i) => bot(`bot-${i}`, `${BOT_NAMES[i % BOT_NAMES.length]} ${i}`, i % 3 ? {} : { plugin: 'review', attention_count: 12, waits: { approve: 12 } })),
  bot('github', '', { kind: 'channel', plugin: 'github', group: 'external', waits: { post: 2, answer: 1 } }),
  bot('signals', '', { kind: 'channel', plugin: 'signals', group: 'external', fresh: 5 }),
];
/** The Bots, wherever a page lists them: in Bots, in Needs You, in who may do what. */
export const stubBots = (page: Page) =>
  page.route((u) => u.pathname.endsWith('/api/bots/roster'), (r) => json(r, { bots: ROSTER, channels_readable: true }));

/** What does not fit `root`: visible elements past its left or right edge that no
 *  sideways scroll holds, and content cut off by an ancestor that clips without
 *  scrolling (an ellipsis or a line clamp is a deliberate cut and is left alone). */
function misfits(root: Element): string[] {
  const rr = root.getBoundingClientRect();
  const out: string[] = [];
  const shown = (el: Element) => {
    for (let e: Element | null = el; e && e !== document.body; e = e.parentElement) {
      const c = getComputedStyle(e);
      if (c.display === 'none' || c.visibility === 'hidden' || c.opacity === '0') return false;
      if (e.getAttribute('aria-hidden') === 'true') return false;
    }
    return true;
  };
  const cuts = (c: CSSStyleDeclaration) => c.textOverflow === 'ellipsis' || (!!c.webkitLineClamp && c.webkitLineClamp !== 'none');
  const name = (el: Element) => `${el.tagName.toLowerCase()}${el.getAttribute('data-testid') ? `[${el.getAttribute('data-testid')}]` : ''} "${(el.textContent || '').trim().slice(0, 40)}"`;
  for (const el of Array.from(root.querySelectorAll('*'))) {
    const b = el.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) continue;   // sr-only and empty boxes
    if (!el.childElementCount && !(el.textContent || '').trim()) continue;
    let held = false; let clipper: Element | null = null;
    for (let a = el.parentElement; a && a !== root.parentElement; a = a.parentElement) {
      const ac = getComputedStyle(a);
      if (cuts(ac)) { held = true; break; }
      if (['auto', 'scroll'].includes(ac.overflowX) || ['auto', 'scroll'].includes(ac.overflowY)) { held = true; break; }
      if (['hidden', 'clip'].includes(ac.overflowX) || ['hidden', 'clip'].includes(ac.overflowY)) { clipper = a; break; }
    }
    const ec = getComputedStyle(el);
    if (cuts(ec) || !shown(el)) continue;
    // a child wider than this box, drawn over its neighbours (a name that cannot shrink
    // inside a row that can): the box neither scrolls, clips nor cuts it. Checked inside
    // scroll areas too: a scroll area moves its content, it does not stop overlap. A
    // child that reaches out by its own negative margin (a full-bleed bar, a hover row
    // reaching past the text) does so on purpose.
    if (ec.overflowX === 'visible' && ['block', 'flex', 'inline-flex', 'grid', 'inline-block'].includes(ec.display)) {
      let spill = 0;
      // a display:contents child has no box of its own: its children stand in for it
      const kids = (e: Element): Element[] => Array.from(e.children).flatMap((c) =>
        getComputedStyle(c).display === 'contents' ? kids(c) : [c]);
      for (const c of kids(el)) {
        const cs = getComputedStyle(c);
        if (cs.position === 'absolute' || cs.position === 'fixed' || !shown(c)) continue;
        const cb = c.getBoundingClientRect();
        const bleedR = Math.max(0, -parseFloat(cs.marginRight || '0'));
        const bleedL = Math.max(0, -parseFloat(cs.marginLeft || '0'));
        spill = Math.max(spill, cb.right - b.right - bleedR, b.left - cb.left - bleedL);
      }
      if (spill > 2) { out.push(`${name(el)} spills ${Math.round(spill)} px out of its own box`); continue; }
    }
    if (held) continue;
    if (b.right > rr.right + 1 || b.left < rr.left - 1) {
      out.push(`${name(el)} runs ${Math.round(Math.max(b.right - rr.right, rr.left - b.left))} px past the panel`);
      continue;
    }
    if (clipper && clipper !== root) {
      const cb = clipper.getBoundingClientRect();
      const cut = Math.max(cb.left - b.left, b.right - cb.right, cb.top - b.top, b.bottom - cb.bottom);
      const cc = getComputedStyle(clipper) as CSSStyleDeclaration & { webkitMaskImage?: string };
      // a fade over the cut edge says there is more (a "Show all" fold)
      const masked = [cc.maskImage, cc.webkitMaskImage].some((m) => !!m && m !== 'none');
      if (cut > 2 && !masked) out.push(`${name(el)} is cut off by ${Math.round(cut)} px`);
    }
  }
  return out.slice(0, 8);
}

export async function settle(page: Page) {
  // the page has stopped changing for 300 ms (its reads answered and rendered);
  // a clock ticking once a minute or a CSS spinner does not hold this up
  await page.waitForFunction(() => new Promise<boolean>((done) => {
    let timer = setTimeout(() => { mo.disconnect(); done(true); }, 300);
    const mo = new MutationObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => { mo.disconnect(); done(true); }, 300);
    });
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
  }), undefined, { timeout: 2_500 }).catch(() => undefined);
  await expect(page.getByTestId('page-loading')).toHaveCount(0);
}

export async function expectFits(page: Page, root: ReturnType<Page['locator']>, where: string) {
  await expect.poll(async () => root.evaluate(misfits), { message: `${where}: content must stay inside the page`, timeout: 10_000 })
    .toEqual([]);
}

/** How a person reaches a view: the nav entry, then a tab of the page's bar, a page of its list
 *  or a cell of it, `also` one step further. `at` names it in a failure. */
export type View = { at: string; nav: string; then?: string; also?: string };

export async function expectPageFits(page: Page, { at, nav, then, also }: View) {
  await page.goto('/');
  await page.getByTestId(nav).click();
  if (then) await page.getByTestId(then).first().click();
  if (also) await page.getByTestId(also).click();
  const panel = page.getByTestId('page-stage');
  const bar = page.getByTestId('page-bar');
  await expect(panel).toBeVisible();
  await expect(panel).toBeInViewport({ ratio: 1 });
  await settle(page);
  await expectFits(page, panel, at);
  await expectFits(page, bar, `${at}, its bar`);
  // the page's own views: at the bar's right end, or tabs inside it
  for (const tabs of [bar.getByTestId('page-slot').getByRole('tab'), panel.getByRole('tab')]) {
    const n = await tabs.count();
    for (let i = 0; i < n; i += 1) {
      const tab = tabs.nth(i);
      const name = ((await tab.textContent()) ?? `tab ${i}`).trim();
      await tab.click();
      await settle(page);
      await expectFits(page, panel, `${at} → ${name}`);
    }
    if (n > 0) { await tabs.first().click(); await settle(page); }
  }
}
