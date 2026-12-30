/**
 * What the Inbox Bot answers by itself, on its page and in its settings: a reply about to go out
 * stands on top with its countdown and can be stopped; what was answered, and what the trial would
 * have sent, can be judged and taken back in two presses; a held reply says which rule held it;
 * the settings save one change at a time and say a refusal where it belongs.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { AutoReplyOut } from '../auto';
import { detail, item, noAuto, openBots, row, serve } from '../../../components/bots/__tests__/harness';

const reply = (id: string, over: Partial<AutoReplyOut> = {}): AutoReplyOut => ({
  id, item_id: `it-${id}`, state: 'waiting', line: '', reason: '', params: {}, author: 'Ana', account_name: '', where: 'Slack DM', message: `Question ${id}?`,
  message_url: 'https://x.example/q', text: `Answer ${id}\n(sent automatically)`, why: 'One plain fact.',
  sources: [{ kind: 'said', label: '', url: 'https://x.example/s', text: `I said ${id}` }], writer: null, mark: null,
  due_at: new Date(Date.now() + 95_000).toISOString(), at: new Date().toISOString(), url: '', can_take_back: false, ...over });
const on = (over = {}) => noAuto({ settings: { ...noAuto().settings, mode: 'on' }, mode_now: 'on', ...over });
const inbox = { roster: [row('inbox')], details: [detail('inbox')] };
const openInbox = async () => { openBots(); fireEvent.click(await screen.findByTestId('bots-item-inbox')); };
const openSettings = async () => { await openInbox(); fireEvent.click(await screen.findByTestId('bots-gear')); return screen.findByTestId('auto-reply-settings'); };

beforeEach(() => { vi.restoreAllMocks(); });
afterEach(cleanup);

describe('a reply about to go out', () => {
  it('stands above who waits, whole, with its countdown, and Stop keeps it a draft', async () => {
    const s = serve({ ...inbox, items: { 'inbox/reply': [item('a')] }, auto: on({ waiting: [reply('r1')] }) });
    await openInbox();
    const card = await screen.findByTestId('inbox-auto-card');
    expect(card.compareDocumentPosition(await screen.findByTestId('inbox-detail')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(card).getByTestId('inbox-auto-left').textContent).toMatch(/1:3\d/);
    expect(within(card).getByTestId('inbox-auto-text').textContent).toContain('Answer r1');
    fireEvent.click(within(card).getByTestId('inbox-auto-stop'));
    await waitFor(() => expect(s.auto.stop).toHaveBeenCalledWith('r1'));
    await waitFor(() => expect(screen.queryByTestId('inbox-auto-card')).toBeNull());
    expect(s.auto.now).not.toHaveBeenCalled();
  });

  it('says that it is checked once more at zero, and Send now asks once', async () => {
    const s = serve({ ...inbox, auto: on({ waiting: [reply('r1'), reply('r2', { due_at: new Date(Date.now() - 1000).toISOString() })] }) });
    await openInbox();
    const [first, second] = await screen.findAllByTestId('inbox-auto-card');
    expect(within(second).getByTestId('inbox-auto-left').textContent).toContain('Checking once more');
    expect((within(second).getByTestId('inbox-auto-now') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(within(first).getByTestId('inbox-auto-now'));
    fireEvent.click(within(first).getByTestId('inbox-auto-now'));
    await waitFor(() => expect(s.auto.now).toHaveBeenCalledTimes(1));
  });

  it('shows what it rests on', async () => {
    serve({ ...inbox, auto: on({ waiting: [reply('r1')] }) });
    await openInbox();
    fireEvent.click(await screen.findByTestId('inbox-auto-sources'));
    expect(screen.getByTestId('inbox-auto-source').textContent).toContain('I said r1');
  });
});

describe('a reply that comes while the page is open', () => {
  afterEach(() => { vi.useRealTimers(); });
  it('is shown in time to stop it, without a press', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const s = serve({ ...inbox, auto: on() });
    await openInbox();
    await screen.findByTestId('inbox-ask').catch(() => null);
    expect(screen.queryByTestId('inbox-auto-card')).toBeNull();
    s.world.auto = on({ waiting: [reply('r1')] });
    await vi.advanceTimersByTimeAsync(11_000);
    expect(await screen.findByTestId('inbox-auto-card')).toBeTruthy();
  });
});

describe('a held reply', () => {
  const held = (reason: string, params = {}) => ({ id: 'x', state: 'held', line: '2', reason, params });
  it.each([['chain', { height: 1 }, 'Person a is your manager'], ['chain', { height: 2 }, "Person a is your manager's manager"],
    ['chain', { height: 5 }, 'in your management chain'], ['level', {}, 'a level above yours'], ['on_your_list', {}, 'on your list'],
    ['asks', { asks: 'a_decision' }, 'asks for a decision'], ['subject', { subject: 'money' }, 'about money'], ['new_reason', {}, 'not everything was certain'],
  ])('names the rule: %s', async (reason, params, words) => {
    serve({ ...inbox, items: { 'inbox/reply': [item('a', { auto: held(reason, params) })] }, auto: on() });
    await openInbox();
    expect((await screen.findByTestId('inbox-auto-held')).textContent).toContain(words);
  });

  it("names the colleague where the rule is about the account, though the assistant wrote", async () => {
    serve({ ...inbox, items: { 'inbox/reply': [item('a', { author: "Nova (Ana's assistant)", account_name: 'Ana', auto: held('on_your_list') })] }, auto: on() });
    await openInbox();
    expect((await screen.findByTestId('inbox-auto-held')).textContent).toContain('Ana is on your list');
    expect(screen.getByTestId('inbox-detail').textContent).toContain("Nova (Ana's assistant)");
  });

  it('says that a message without the mark is the colleague', async () => {
    serve({ ...inbox, items: { 'inbox/reply': [item('a', { author: 'Ana', auto: held('unmarked', { name: 'Nova' }) })] }, auto: on() });
    await openInbox();
    expect((await screen.findByTestId('inbox-auto-held')).textContent).toContain("Nova's messages begin with its name and this one does not, so it is from Ana");
  });

  it('says nothing while automatic replies are off', async () => {
    serve({ ...inbox, items: { 'inbox/reply': [item('a', { auto: held('level') })] } });
    await openInbox();
    await screen.findByTestId('inbox-ask');
    expect(screen.queryByTestId('inbox-auto-held')).toBeNull();
  });
});

describe('what was answered, and what would have been', () => {
  it('is judged, and one marked wrong says that nothing more goes out', async () => {
    const s = serve({ ...inbox, auto: on({ answered: [reply('r1', { state: 'sent', url: 'https://x.example/r', can_take_back: true })] }) });
    s.auto.mark.mockImplementation(async () => (s.world.auto = noAuto({ settings: { ...noAuto().settings, mode: 'trial' } })));
    await openInbox();
    fireEvent.click(await screen.findByTestId('bot-rest-auto-answered'));
    fireEvent.click(within(await screen.findByTestId('bot-line-r1')).getByRole('button'));
    fireEvent.click(screen.getByTestId('inbox-auto-wrong'));
    await waitFor(() => expect(s.auto.mark).toHaveBeenCalledWith('r1', 'wrong'));
    expect(await screen.findByText(/Back to Trial/)).toBeTruthy();
  });

  it.each([['on', 'would_send', true], ['trial', 'sent', false]] as const)('says that it went back to Trial only when it did: %s, %s', async (mode, state, said) => {
    const list = state === 'sent' ? 'answered' : 'trial';
    const s = serve({ ...inbox, auto: noAuto({ settings: { ...noAuto().settings, mode }, mode_now: mode, [list]: [reply('r1', { state })] }) });
    s.auto.mark.mockImplementation(async () => (s.world.auto = noAuto({ settings: { ...noAuto().settings, mode: 'trial' } })));
    await openInbox();
    fireEvent.click(await screen.findByTestId(`bot-rest-auto-${list}`));
    fireEvent.click(within(await screen.findByTestId('bot-line-r1')).getByRole('button'));
    fireEvent.click(screen.getByTestId('inbox-auto-wrong'));
    await waitFor(() => expect(screen.queryByTestId(`bot-rest-auto-${list}`)).toBeNull());
    expect(!!screen.queryByText(/Back to Trial/)).toBe(said);
  });

  it('is taken back only on the second press', async () => {
    const s = serve({ ...inbox, auto: on({ answered: [reply('r1', { state: 'sent', can_take_back: true })] }) });
    await openInbox();
    fireEvent.click(await screen.findByTestId('bot-rest-auto-answered'));
    fireEvent.click(within(await screen.findByTestId('bot-line-r1')).getByRole('button'));
    fireEvent.click(screen.getByTestId('inbox-auto-take-back'));
    const ask = await screen.findByTestId('inbox-auto-taking-back');
    expect(ask.textContent).toContain('DM · Ana');
    expect(s.auto.takeBack.mock.calls).toEqual([['r1']]);
    fireEvent.click(await screen.findByTestId('inbox-auto-delete'));
    await waitFor(() => expect(s.auto.takeBack).toHaveBeenLastCalledWith('r1', true));
  });

  it('says that a marked message is the assistant, and whose account it came from', async () => {
    serve({ ...inbox, auto: on({ trial: [reply('r1', { state: 'would_send', author: "Nova (Ana's assistant)", account_name: 'Ana',
      writer: { who: 'assistant', name: 'Nova', why: 'marked', corrected: null } })] }) });
    await openInbox();
    fireEvent.click(await screen.findByTestId('bot-rest-auto-trial'));
    fireEvent.click(within(await screen.findByTestId('bot-line-r1')).getByRole('button'));
    expect(screen.getByTestId('inbox-auto-writer').textContent).toContain("Nova wrote this from Ana's account");
    expect(screen.getByTestId('inbox-auto-correct').textContent).toContain('It was Ana');
    fireEvent.click(screen.getByTestId('inbox-auto-correct'));
    expect(await screen.findByText(/Nova is still known by its name at the start/)).toBeTruthy();
  });

  it('says who the writer was taken for, and the person corrects it', async () => {
    const s = serve({ ...inbox, auto: on({ trial: [reply('r1', { state: 'would_send', writer: { who: 'assistant', name: 'Nova', why: 'says_so', corrected: null } })] }) });
    await openInbox();
    fireEvent.click(await screen.findByTestId('bot-rest-auto-trial'));
    fireEvent.click(within(await screen.findByTestId('bot-line-r1')).getByRole('button'));
    expect(screen.getByTestId('inbox-auto-writer').textContent).toContain('Taken for Nova');
    fireEvent.click(screen.getByTestId('inbox-auto-correct'));
    await waitFor(() => expect(s.auto.writer).toHaveBeenCalledWith('r1', 'colleague'));
  });
});

describe('its settings', () => {
  it('is off at first, and one press turns the trial on', async () => {
    const s = serve({ ...inbox });
    const page = await openSettings();
    expect(within(page).getByTestId('auto-mode-off').getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(within(page).getByTestId('auto-mode-trial'));
    await waitFor(() => expect(s.auto.save).toHaveBeenCalledWith({ mode: 'trial' }));
    await waitFor(() => expect(screen.getByTestId('auto-mode-trial').getAttribute('aria-pressed')).toBe('true'));
  });

  it.each([['changed', 'changed outside this page'], ['unchecked', 'cannot be checked right now']])('says that it was set aside: %s', async (outside, words) => {
    serve({ ...inbox, auto: noAuto({ outside } as Partial<ReturnType<typeof noAuto>>) });
    await openSettings();
    expect(screen.getByTestId('auto-outside').textContent).toContain(words);
  });

  it('offers On beside what the trial got right and wrong', async () => {
    serve({ ...inbox, auto: noAuto({ marks: { right: 7, wrong: 1 } }) });
    const page = await openSettings();
    expect((within(page).getByTestId('auto-mode-on') as HTMLButtonElement).disabled).toBe(false);
    expect(within(page).getByTestId('auto-marks').textContent).toContain('7 right and 1 wrong');
  });

  it('shows who the rule holds back, with when it was looked up', async () => {
    const s = serve({ ...inbox });
    s.auto.heldBack.mockResolvedValue({ at: new Date().toISOString(), problem: '', people: [
      { name: 'kim', rule: 'chain', height: 1 }, { name: 'lou', rule: 'chain', height: 2 }, { name: 'max', rule: 'level', height: 0 },
      { name: 'zed', rule: 'directory_sender', height: 0 }] });
    await openSettings();
    const held = screen.getByTestId('auto-held-back');
    await waitFor(() => expect(held.textContent).toContain('kim · your manager'));
    expect(held.textContent).toContain("lou · your manager's manager");
    expect(held.textContent).toContain('max · level above yours');
    expect(held.textContent).toContain('zed · not known to the directory');
    fireEvent.click(screen.getByTestId('auto-look-again'));
    await waitFor(() => expect(s.auto.heldBack).toHaveBeenLastCalledWith(true));
  });

  it('says a refusal at the setting it is about, and keeps what was typed', async () => {
    const s = serve({ ...inbox });
    s.auto.save.mockRejectedValue(new ApiError({ code: 'DUPLICATE_RESOURCE', message: 'conflict', data: { detail: { code: 'no_such_file', value: 'x' } } }, 409));
    await openSettings();
    const add = screen.getByTestId('auto-files-add') as HTMLInputElement;
    fireEvent.change(add, { target: { value: 'x' } });
    fireEvent.submit(screen.getByTestId('auto-files'));
    expect((await screen.findByTestId('auto-refused')).textContent).toContain('no such text file');
    expect(add.value).toBe('x');
  });

  it('adds an assistant with both of its names', async () => {
    const s = serve({ ...inbox });
    await openSettings();
    fireEvent.change(screen.getByTestId('auto-assistant-name'), { target: { value: 'Nova' } });
    fireEvent.submit(screen.getByTestId('auto-assistants'));
    expect(s.auto.save).not.toHaveBeenCalled();
    fireEvent.change(screen.getByTestId('auto-assistant-account'), { target: { value: 'ana' } });
    fireEvent.submit(screen.getByTestId('auto-assistants'));
    await waitFor(() => expect(s.auto.save).toHaveBeenCalledWith({ assistants: [{ account: 'ana', name: 'Nova' }] }));
  });
});
