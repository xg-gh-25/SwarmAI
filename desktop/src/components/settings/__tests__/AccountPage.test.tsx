/**
 * AccountPage (Settings, Account and model): does the card say whether the account works and
 * offer the one thing to do; does checking again happen in place; do the ways to the model,
 * the account and the region do what they did on their own pages; does an older link land on
 * what fixes the problem; and is the in-app sign-in gone straight into when the chat asks?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import type { ReactNode } from 'react';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import AccountPage from '../account/AccountPage';
import type { AwsAccountView } from '../../../services/awsAccount';
import { accountView as view, settingsConfig, show } from './harness';

const m = vi.hoisted(() => ({ get: vi.fn(), verify: vi.fn(), check: vi.fn(), chat: vi.fn(), template: vi.fn(), config: vi.fn(), put: vi.fn(), desktop: { on: true },
  connect: { current: null as Record<string, unknown> | null } }));
vi.mock('../../../services/awsAccount', () => ({
  awsAccountService: { get: () => m.get(), verify: () => m.verify(), check: () => m.check(), useForChat: (a: unknown) => m.chat(a), permissionTemplate: () => m.template() },
}));
vi.mock('../../../services/settings', () => ({ settingsService: { getAPIConfiguration: () => m.config(), updateAPIConfiguration: (u: unknown) => m.put(u), getBedrockModels: vi.fn() } }));
vi.mock('../../../services/tauri', async (real) => ({ ...(await real<object>()), isDesktop: () => m.desktop.on }));
vi.mock('../AuthConfigPanel', () => ({ default: (p: { region?: string; onVerifySuccess: () => void }) => <button type="button" data-testid="auth-config-panel" data-region={p.region} onClick={p.onVerifySuccess} /> }));
// the steps and the key's form have their own tests: here only what they are given
vi.mock('../../awsAccount/ConnectAccount', () => ({
  default: (p: Record<string, unknown>) => { m.connect.current = p; return <div data-testid="connect-stub" data-start={String(p.start)} />; },
  BedrockKeyForm: (p: { region: string; context: string; onDone: () => void; onBusy: (yes: boolean) => void; children?: ReactNode }) => <>{p.children}<button type="button" data-testid="key-form" data-region={p.region} data-context={p.context} onClick={p.onDone} onFocus={() => p.onBusy(true)} onBlur={() => p.onBusy(false)} /></>,
}));

const terminal = { kind: 'terminal' as const, command: 'mwinit -f', title: 'Midway sign-in' };
const remedy = (action: NonNullable<AwsAccountView['remediation']>['action']) => ({ message: 'm', fix_text: 'f', settings_tab: 'aws-account', action });
const expired = (over = {}) => view({ state: 'needs_login', state_detail: 'Midway has expired', remediation: remedy(terminal), ...over });
const from = (source: 'sso' | 'login' | 'profile') => ({ ...view().account!, source, ada: null });
const none = (over = {}) => view({ state: 'unconnected', account: null, capabilities: null, ...over });

const card = () => screen.findByTestId('aws-account-state');
const primary = async () => within(await card()).getAllByRole('button').filter((b) => b.hasAttribute('data-main')).map((b) => b.dataset.testid);
const hue = async () => (await card()).dataset.hue;
const went = vi.fn();

beforeEach(async () => {
  for (const f of [m.get, m.verify, m.check, m.chat, m.template, m.config, m.put, went]) f.mockReset();
  m.config.mockResolvedValue(settingsConfig());
  m.put.mockImplementation(async (u: object) => settingsConfig(u as Record<string, unknown>));
  m.desktop.on = true;
  m.connect.current = null;
  Element.prototype.scrollIntoView = function (this: Element) { went((this as HTMLElement).dataset.part); };
  const { takeSignInRequest } = await import('../../common/settingsEvents');
  takeSignInRequest();
});

describe('whether it works', () => {
  it('works: said with the account, nothing to do but check again', async () => {
    m.get.mockResolvedValue(view());
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Connected, and everything works');
    expect(await card()).toHaveTextContent('444455556666 · ADA (Admin)');
    expect(await primary()).toEqual([]);
    expect(await hue()).toBe('good');
    expect(screen.queryByTestId('aws-account-gaps')).toBeNull();
  });

  it('connected and not checked yet is not called working', async () => {
    m.get.mockResolvedValue(view({ capabilities: null }));
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Not checked yet.');
    expect(await card()).not.toHaveTextContent('everything works');
  });

  it('names only what cannot be used, with the template for the administrator; Hives are not this page\'s', async () => {
    const ok = { status: 'ok' as const };
    m.get.mockResolvedValue(view({ capabilities: { bedrock: ok, hive: { status: 'missing', detail: 'ec2' }, storage: { status: 'missing', detail: 's3:PutObject (AccessDenied)' }, voice: { status: 'not_applicable' } } }));
    m.template.mockResolvedValue({ policy: {} });
    const copy = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText: copy } });
    show(<AccountPage />);
    const gaps = await screen.findByTestId('aws-account-gaps');
    expect(within(gaps).getAllByRole('listitem').map((x) => x.textContent)).toEqual(['Cloud storage · missings3:PutObject (AccessDenied)']);
    fireEvent.click(screen.getByTestId('copy-permission-template'));
    await waitFor(() => expect(copy).toHaveBeenCalledWith(JSON.stringify({ policy: {} }, null, 2)));
  });

  it('check again looks at the sign-in, then at what can be used, and shows the answer here', async () => {
    m.get.mockResolvedValue(view({ state: 'unverified' }));
    m.verify.mockResolvedValue(view({ capabilities: null }));
    m.check.mockResolvedValue(view());
    show(<AccountPage />);
    expect(await primary()).toEqual(['aws-account-verify']);
    fireEvent.click(screen.getByTestId('aws-account-verify'));
    await waitFor(async () => expect(await card()).toHaveTextContent('everything works'));
    expect(m.verify).toHaveBeenCalledTimes(1);
    expect(m.check).toHaveBeenCalledTimes(1);
  });

  it('a sign-in that does not work is not checked further', async () => {
    m.get.mockResolvedValue(view());
    m.verify.mockResolvedValue(view({ state: 'account_mismatch' }));
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('aws-account-verify'));
    await waitFor(async () => expect(await card()).toHaveTextContent('The sign-in leads to another account'));
    expect(m.check).not.toHaveBeenCalled();
    expect(await primary()).toEqual(['aws-account-change']);
  });

  it('a check that fails says so and keeps the last answer', async () => {
    m.get.mockResolvedValue(view());
    m.verify.mockRejectedValue(new Error('500'));
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('aws-account-verify'));
    await waitFor(() => expect(screen.getByTestId('aws-account-said').textContent).toBe('That did not work. Try again in a moment.'));
    expect(await card()).toHaveTextContent('everything works');
  });

  it('cannot be read: said, tried again, and the models are there meanwhile', async () => {
    m.get.mockRejectedValueOnce(new Error('500')).mockResolvedValue(view());
    show(<AccountPage />);
    const retry = await screen.findByTestId('aws-account-failed-retry');
    expect(await screen.findByTestId('default-model')).toBeTruthy();
    fireEvent.click(retry);
    expect(await card()).toBeTruthy();
  });
});

describe('the one thing to do', () => {
  it('types the backend\'s command into the terminal, then checking again is next', async () => {
    m.get.mockResolvedValue(expired());
    const typed: unknown[] = [];
    const on = (e: Event) => typed.push((e as CustomEvent).detail);
    window.addEventListener('swarm:terminal-run', on);
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Your Midway sign-in has expired');
    expect(await hue()).toBe('soon');
    // what to type is the button's, not said beside it
    expect(await card()).not.toHaveTextContent('Run mwinit');
    expect(await primary()).toEqual(['aws-account-terminal']);
    fireEvent.click(screen.getByTestId('aws-account-terminal'));
    window.removeEventListener('swarm:terminal-run', on);
    expect(typed).toEqual([{ command: 'mwinit -f', title: 'Midway sign-in' }]);
    expect(screen.getByTestId('aws-account-terminal-hint')).toHaveTextContent('mwinit -f');
    expect(await primary()).toEqual(['aws-account-verify']);
  });

  it('after the chat line typed the command, checking again is next here too', async () => {
    const { markTerminalRun } = await import('../../common/settingsEvents');
    markTerminalRun();
    m.get.mockResolvedValue(expired());
    show(<AccountPage />);
    expect(await primary()).toEqual(['aws-account-verify']);
  });

  it('the web UI has no terminal: the command is copied', async () => {
    m.desktop.on = false;
    m.get.mockResolvedValue(expired());
    const copy = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText: copy } });
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('aws-account-terminal'));
    await waitFor(() => expect(screen.getByTestId('aws-account-terminal')).toHaveAccessibleName('Copied'));
    expect(copy).toHaveBeenCalledWith('mwinit -f');
  });

  it.each(['sso', 'login'] as const)('an expired %s sign-in is done again inside the app', async (source) => {
    m.get.mockResolvedValue(expired({ account: from(source), remediation: remedy({ kind: 'sign_in' }) }));
    show(<AccountPage />);
    expect(await primary()).toEqual(['aws-account-sign-in']);
    fireEvent.click(screen.getByTestId('aws-account-sign-in'));
    expect(screen.getByTestId('connect-stub').dataset.start).toBe(source);
  });

  it('a sign-in only another account can fix leads to changing it, once on the page', async () => {
    m.get.mockResolvedValue(expired({ account: from('profile'), remediation: remedy({ kind: 'settings', tab: 'aws-account' }) }));
    show(<AccountPage />);
    expect(await primary()).toEqual(['aws-account-change']);
    expect(screen.getAllByTestId('aws-account-change')).toHaveLength(1);
  });

  it('the chat\'s sign-in line goes straight into the in-app sign-in', async () => {
    const { openSignIn } = await import('../../common/settingsEvents');
    openSignIn();
    m.get.mockResolvedValue(expired({ account: from('sso') }));
    show(<AccountPage />);
    expect((await screen.findByTestId('connect-stub')).dataset.start).toBe('sso');
  });

  it('nothing connected: connect is all there is to do, and the region is offered on the desktop', async () => {
    m.get.mockResolvedValue(none());
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('No AWS account is connected');
    expect(await hue()).toBe('error');
    expect(await primary()).toEqual(['aws-account-change']);
    expect(screen.queryByTestId('aws-account-verify')).toBeNull();
    expect(screen.getByTestId('aws-account-region')).toBeTruthy();
  });

  it('nothing connected in the web UI: no region of its own', async () => {
    m.desktop.on = false;
    m.get.mockResolvedValue(none());
    show(<AccountPage />);
    await card();
    expect(screen.queryByTestId('aws-account-region')).toBeNull();
  });
});

describe('the account', () => {
  it('another one is chosen in place; its answer is shown, and the keyboard goes on from the card', async () => {
    m.get.mockResolvedValue(view());
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('aws-account-change'));
    expect(m.connect.current).toMatchObject({ mode: 'settings', start: 'pick', prefill: { accountId: '444455556666' } });
    await act(async () => { (m.connect.current!.onConnected as (v: AwsAccountView) => void)(view({ account: { ...view().account!, account_id: '111111111111' } })); });
    expect(await card()).toHaveTextContent('111111111111');
    expect(document.activeElement?.textContent).toBe('Connected, and everything works');
  });

  it('another region is stored and checked there', async () => {
    m.get.mockResolvedValue(view());
    m.check.mockResolvedValue(view({ region: 'eu-west-1' }));
    show(<AccountPage />);
    fireEvent.change(await screen.findByTestId('aws-account-region-pick'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ awsRegion: 'eu-west-1' }));
    await waitFor(() => expect((screen.getByTestId('aws-account-region-pick') as HTMLSelectElement).value).toBe('eu-west-1'));
    expect(m.check).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('aws-account-region-saved').textContent).toBe('Saved');
  });

  it('a region that was stored stays shown and saved when it cannot be checked there', async () => {
    m.get.mockResolvedValue(view());
    m.check.mockRejectedValue(new Error('offline'));
    show(<AccountPage />);
    fireEvent.change(await screen.findByTestId('aws-account-region-pick'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(screen.getByTestId('aws-account-said').textContent).toContain('did not work'));
    expect((screen.getByTestId('aws-account-region-pick') as HTMLSelectElement).value).toBe('eu-west-1');
    expect(screen.getByTestId('aws-account-region-saved').textContent).toBe('Saved');
    // what was found was found for the old region
    expect(await card()).not.toHaveTextContent('everything works');
  });

  it('what was found for another region is not said, also when the page is opened again', async () => {
    m.get.mockResolvedValue(view({ region: 'eu-west-1', capabilities: { ...view().capabilities!, main_region: 'us-east-1' } }));
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Not checked yet.');
    expect(await card()).not.toHaveTextContent('everything works');
  });

  it('a region that could not be changed says so, with the old one', async () => {
    m.get.mockResolvedValue(view());
    m.put.mockRejectedValue(new Error('no'));
    show(<AccountPage />);
    fireEvent.change(await screen.findByTestId('aws-account-region-pick'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(screen.getByTestId('aws-account-region-saved').textContent).toBe('Not saved: no'));
    expect((screen.getByTestId('aws-account-region-pick') as HTMLSelectElement).value).toBe('us-east-1');
  });

  it('what an administrator asks for is behind one tile', async () => {
    m.get.mockResolvedValue(expired());
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('account-admin-toggle'));
    const body = screen.getByTestId('account-admin-body');
    for (const text of ['arn:aws:sts::444455556666:assumed-role/Admin/me', 'Midway has expired', '/tmp/aws/config', 'this account (Bedrock)', 'Set up from your previous settings.']) {
      expect(body).toHaveTextContent(text);
    }
  });
});

describe('the way to the model', () => {
  const pressed = (way: string) => screen.getByTestId(`model-provider-way-${way}`).getAttribute('aria-pressed');

  it('two ways; back to the account goes through the shared switch', async () => {
    m.get.mockResolvedValue(view({ chat_via: 'bedrock_key' }));
    m.chat.mockResolvedValue(undefined);
    m.check.mockResolvedValue(view());
    show(<AccountPage />);
    await card();
    expect(pressed('key')).toBe('true');
    fireEvent.click(screen.getByTestId('model-provider-way-aws'));
    await waitFor(() => expect(m.chat).toHaveBeenCalledWith(view().account));
    await waitFor(() => expect(pressed('aws')).toBe('true'));
    await waitFor(() => expect(m.check).toHaveBeenCalledTimes(1));   // whether the model can be reached this way
  });

  it('a check made while chat used a key does not say the account reaches the model', async () => {
    const ok = { status: 'ok' as const };
    m.get.mockResolvedValue(view({ capabilities: { bedrock: { status: 'not_applicable' }, hive: ok, storage: ok, voice: ok } }));
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Not checked yet.');
  });

  it('Escape in the key form closes it, not the page', async () => {
    m.get.mockResolvedValue(view());
    show(<AccountPage />);
    await card();
    fireEvent.click(screen.getByTestId('model-provider-way-key'));
    const form = screen.getByTestId('key-form');
    fireEvent.focus(form);                               // being checked: how it ends is said in it
    fireEvent.keyDown(form, { key: 'Escape' });
    expect(screen.getByTestId('key-form')).toBeTruthy();
    fireEvent.blur(form);
    fireEvent.keyDown(form, { key: 'Escape' });
    expect(screen.queryByTestId('key-form')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('model-provider-way-aws'));
  });

  it('a key is asked for in the main region, and can be left again both ways', async () => {
    m.get.mockResolvedValue(view({ region: 'eu-west-1' }));
    show(<AccountPage />);
    await card();
    fireEvent.click(screen.getByTestId('model-provider-way-key'));
    expect(screen.getByTestId('key-form').dataset).toMatchObject({ region: 'eu-west-1', context: 'internal' });
    fireEvent.click(screen.getByTestId('model-provider-key-cancel'));
    expect(screen.queryByTestId('key-form')).toBeNull();
    fireEvent.click(screen.getByTestId('model-provider-way-key'));
    fireEvent.click(screen.getByTestId('model-provider-way-aws'));
    expect(screen.queryByTestId('key-form')).toBeNull();
    expect(m.chat).not.toHaveBeenCalled();
  });

  it('chat on a key: a new one can be entered', async () => {
    m.get.mockResolvedValue(view({ chat_via: 'bedrock_key' }));
    show(<AccountPage />);
    fireEvent.click(await screen.findByTestId('model-provider-new-key'));
    fireEvent.click(screen.getByTestId('key-form'));       // done
    await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('key-form')).toBeNull();
  });

  it('without an account Bedrock is this computer\'s own sign-in, and from a key it is connected first', async () => {
    m.get.mockResolvedValue(none({ chat_via: 'bedrock_key' }));
    show(<AccountPage />);
    expect(await card()).toHaveTextContent('Chat uses a Bedrock key');
    expect(await hue()).toBe('soon');   // chat works: nothing is broken
    expect(screen.getByTestId('model-provider-way-aws').textContent).toBe("This computer's AWS sign-in");
    fireEvent.click(screen.getByTestId('model-provider-way-aws'));
    expect(screen.getByTestId('connect-stub').dataset.start).toBe('pick');
    expect(m.chat).not.toHaveBeenCalled();
  });

  it('in the web UI the Hive\'s own panel stands there', async () => {
    m.desktop.on = false;
    m.get.mockResolvedValue(view());
    show(<AccountPage />);
    expect(await screen.findByTestId('auth-config-panel')).toBeTruthy();
    expect(screen.queryByTestId('model-provider')).toBeNull();
  });

  it('that panel follows the region changed here, and what it changed is read again', async () => {
    m.desktop.on = false;
    m.get.mockResolvedValue(view());
    m.check.mockResolvedValue(view({ region: 'eu-west-1' }));
    show(<AccountPage />);
    fireEvent.change(await screen.findByTestId('aws-account-region-pick'), { target: { value: 'eu-west-1' } });
    await waitFor(() => expect(screen.getByTestId('auth-config-panel').dataset.region).toBe('eu-west-1'));
    m.get.mockResolvedValue(view({ region: 'us-west-2' }));
    fireEvent.click(screen.getByTestId('auth-config-panel'));
    await waitFor(() => expect((screen.getByTestId('aws-account-region-pick') as HTMLSelectElement).value).toBe('us-west-2'));
  });
});

describe('an older link', () => {
  const link = async (part: string, v: AwsAccountView) => {
    m.get.mockResolvedValue(v);
    show(<AccountPage at={{ part, asked: 1 }} />);
    await waitFor(() => expect(went).toHaveBeenCalledTimes(1));
    return went.mock.calls[0][0];
  };
  it('for the account goes to the card', async () => { expect(await link('state', view())).toBe('state'); });
  it('for the models goes to the models when they can be reached', async () => { expect(await link('models', view())).toBe('models'); });
  it('for the models goes to the card when the account needs the person', async () => { expect(await link('models', expired())).toBe('state'); });
  it('for the models opens the key\'s form when chat uses a key', async () => {
    expect(await link('models', view({ chat_via: 'bedrock_key' }))).toBe('signin');
    expect(screen.getByTestId('key-form')).toBeTruthy();
  });
  it('for the models goes to the Hive\'s panel in the web UI', async () => {
    m.desktop.on = false;
    expect(await link('models', view())).toBe('signin');
  });
});
