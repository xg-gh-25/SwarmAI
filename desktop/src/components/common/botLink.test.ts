/**
 * parseBotLink (design docs/design/2026-12-01-bots-entry-closeout.md §5.2, §10.1): the
 * links the backend writes (core/bots/dm.open_link / report_link) and the old forms open
 * a Bot page; every other shape is refused whole.
 */
import { describe, it, expect } from 'vitest';
import { parseBotLink, BOT_LINK_MAX } from './botLink';

describe('parseBotLink accepts the links a Bot writes', () => {
  it('the report page, the work page with an item and a thread, the settings page', () => {
    expect(parseBotLink('swarmai://bots/inbox?page=report')).toEqual({ bot: 'inbox', page: 'report' });
    expect(parseBotLink('swarmai://bots/inbox?page=work&item=it_0123456789abcdef&thread=ib-0123456789abcdef'))
      .toEqual({ bot: 'inbox', page: 'work', item: 'it_0123456789abcdef', thread: 'ib-0123456789abcdef' });
    expect(parseBotLink('swarmai://bots/my-bot?page=work&thread=ib-1')).toEqual({ bot: 'my-bot', page: 'work', thread: 'ib-1' });
    expect(parseBotLink('swarmai://bots/inbox?page=settings')).toEqual({ bot: 'inbox', page: 'settings' });
    expect(parseBotLink('swarmai://bots/inbox')).toEqual({ bot: 'inbox' });
    expect(parseBotLink('swarmai://bots/a-bot?channel=x')).toEqual({ bot: 'a-bot', page: 'work', channel: 'x' });
  });

  it('reads the old forms: tab=report, and a thread alone', () => {
    expect(parseBotLink('swarmai://bots/inbox?tab=report')).toEqual({ bot: 'inbox', page: 'report' });
    expect(parseBotLink('swarmai://bots/inbox?thread=ib-7887459ac9d5b774'))
      .toEqual({ bot: 'inbox', page: 'work', thread: 'ib-7887459ac9d5b774' });
    // an old thread id of the form <source>:<thread>, percent-encoded as the backend writes it
    expect(parseBotLink('swarmai://bots/inbox?thread=slack-1%3AD1%3A1')).toEqual({ bot: 'inbox', page: 'work', thread: 'slack-1:D1:1' });
  });

  it('takes an upper-case scheme and one trailing slash after the id', () => {
    expect(parseBotLink('SWARMAI://BOTS/inbox?page=report')).toEqual({ bot: 'inbox', page: 'report' });
    expect(parseBotLink('swarmai://bots/inbox/?page=report')).toEqual({ bot: 'inbox', page: 'report' });
  });
});

describe('parseBotLink refuses every other shape', () => {
  const refused: Array<[string, string]> = [
    ['another scheme', 'https://bots/inbox?page=report'],
    ['a file', 'file:///etc/passwd'],
    ['another host', 'swarmai://settings/inbox'],
    ['no Bot', 'swarmai://bots/'],
    ['a Bot id with capitals', 'swarmai://bots/Inbox'],
    ['a Bot id with a dot', 'swarmai://bots/../x'],
    ['an encoded path', 'swarmai://bots/%2e%2e%2fx'],
    ['a reserved word', 'swarmai://bots/templates'],
    ['more path', 'swarmai://bots/inbox/report'],
    ['an unknown page', 'swarmai://bots/inbox?page=admin'],
    ['an unknown key', 'swarmai://bots/inbox?page=report&send=1'],
    ['a prompt', 'swarmai://bots/inbox?prompt=hello'],
    ['a repeated key', 'swarmai://bots/inbox?page=report&page=work'],
    ['page and tab', 'swarmai://bots/inbox?page=report&tab=report'],
    ['an empty value', 'swarmai://bots/inbox?page='],
    ['a key without a value', 'swarmai://bots/inbox?page'],
    ['a trailing &', 'swarmai://bots/inbox?page=report&'],
    ['bad percent encoding', 'swarmai://bots/inbox?thread=%E0%A4%A'],
    ['an item with a slash', 'swarmai://bots/inbox?item=a%2Fb'],
    ['a thread with a space', 'swarmai://bots/inbox?thread=a%20b'],
    ['an item on the report page', 'swarmai://bots/inbox?page=report&item=it_1'],
    ['a channel that is no id', 'swarmai://bots/inbox?channel=..%2Fx'],
    ['a channel on the settings page', 'swarmai://bots/inbox?page=settings&channel=x'],
    ['a fragment', 'swarmai://bots/inbox?page=report#x'],
    ['an over-long value', `swarmai://bots/inbox?thread=${'a'.repeat(129)}`],
    ['an over-long link', `swarmai://bots/inbox?thread=${'a'.repeat(BOT_LINK_MAX)}`],
    ['empty', ''],
  ];
  it.each(refused)('%s', (_why, link) => {
    expect(parseBotLink(link)).toBeNull();
  });

  it('a value of exactly 128 characters is taken', () => {
    expect(parseBotLink(`swarmai://bots/inbox?thread=${'a'.repeat(128)}`)?.thread).toHaveLength(128);
  });

  it('refuses what is not text', () => {
    expect(parseBotLink(undefined)).toBeNull();
    expect(parseBotLink(42)).toBeNull();
  });
});
