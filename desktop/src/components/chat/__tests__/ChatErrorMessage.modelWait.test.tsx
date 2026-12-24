/**
 * The card of a turn that could not reach the model (ModelBlockedCard, through
 * ChatErrorMessage; the real locales, en and zh).
 *
 * Questions: does each code say its own thing in both languages, with the raw API error
 * only behind Details? Does the card wait only for its own turn (the wait's outcome time),
 * with Try now (what the answer says) and Stop waiting, and offer Continue when it does
 * not? Missing credentials: the sign-in button? Nothing to press in a read-only history
 * or while the reply goes on? Any other code: the card it had? Do the push and the poll
 * feed the store, and does a session that is gone stop waiting?
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../../../i18n';
import { chatService } from '../../../services/chat';
import { modelWaitStore } from '../../../stores/modelWaitStore';
import { FIX_SIGN_IN_EVENT } from '../../common/settingsEvents';
import { ChatErrorMessage } from '../ChatErrorMessage';

vi.mock('../../../contexts/HealthContext', () => ({ useHealth: () => ({ triggerHealthCheck: vi.fn() }) }));

const RAW = 'API Error: 400 Access to Anthropic models is not allowed from unsupported countries, regions, or territories';
const AT = '2026-12-24T10:00:00+00:00';
const card = (code: string, props: Partial<React.ComponentProps<typeof ChatErrorMessage>> = {}) => render(
  <ChatErrorMessage error={{ code, message: 'the backend wording', detail: RAW, suggestedAction: 'tip' }}
    sessionId="s1" outcomeAt={AT} onContinue={() => {}} reloaded {...props} />);
const wait = (outcomeAt = AT) => act(() => modelWaitStore.apply('s1', { kind: 'region', outcomeAt }));

beforeEach(async () => { await i18n.changeLanguage('en'); });
afterEach(async () => { act(() => modelWaitStore.applySnapshot({})); vi.restoreAllMocks(); await i18n.changeLanguage('en'); });

describe('the card of a model that cannot be reached', () => {
  it.each([
    ['en', 'MODEL_REGION_BLOCKED', "The model refuses requests from this network's current location", 'Check your VPN or proxy.'],
    ['zh', 'MODEL_REGION_BLOCKED', '模型拒绝了来自当前网络位置的请求', '请检查 VPN 或代理。'],
    ['en', 'MODEL_UNREACHABLE', "The model service can't be reached from this computer", 'Check your network connection, VPN or proxy.'],
    ['zh', 'MODEL_UNREACHABLE', '这台电脑连不上模型服务', '请检查网络、VPN 或代理。'],
    ['en', 'MODEL_CREDENTIALS_MISSING', 'No working sign-in for the model was found', 'Sign in, and the conversation can go on.'],
    ['zh', 'MODEL_CREDENTIALS_MISSING', '没有找到可用的模型登录凭证', '登录后，对话就能继续。'],
  ])('%s %s says what is wrong and what to check', async (lang, code, title, check) => {
    await i18n.changeLanguage(lang);
    card(code);
    expect(screen.getByText(title)).toBeInTheDocument();
    expect(screen.getByText(check)).toBeInTheDocument();
    expect(screen.queryByText('the backend wording')).toBeNull();
    expect(screen.getByText(RAW).closest('details')).not.toHaveAttribute('open');
  });

  it('waits only for its own turn; Continue is there when it does not wait', () => {
    card('MODEL_REGION_BLOCKED');
    expect(screen.queryByTestId('model-wait-try')).toBeNull();
    expect(screen.getByTestId('continue-button')).toBeInTheDocument();
    wait('another turn');
    expect(screen.queryByTestId('model-wait-try')).toBeNull();
    wait();
    expect(screen.getByTestId('model-wait')).toHaveTextContent('It continues by itself when the model can be reached again.');
    expect(screen.queryByTestId('continue-button')).toBeNull();
  });

  it('Try now asks once and says when it still cannot be reached', async () => {
    let answer!: (v: { waiting: boolean; reachable: boolean }) => void;
    const ask = vi.spyOn(chatService, 'tryModelWait').mockReturnValue(new Promise((r) => { answer = r; }));
    card('MODEL_REGION_BLOCKED');
    wait();
    fireEvent.click(screen.getByTestId('model-wait-try'));
    fireEvent.click(screen.getByTestId('model-wait-try'));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(ask).toHaveBeenCalledWith('s1');
    expect(screen.getByTestId('model-wait-try')).toBeDisabled();
    await act(async () => answer({ waiting: true, reachable: false }));
    expect(screen.getByText("Still can't be reached.")).toBeInTheDocument();
  });

  it('Stop waiting ends it here at once', async () => {
    const stop = vi.spyOn(chatService, 'stopModelWait').mockResolvedValue();
    card('MODEL_REGION_BLOCKED');
    wait();
    fireEvent.click(screen.getByTestId('model-wait-stop'));
    await waitFor(() => expect(screen.queryByTestId('model-wait')).toBeNull());
    expect(stop).toHaveBeenCalledWith('s1');
    expect(screen.getByTestId('continue-button')).toBeInTheDocument();
  });

  it('a request that fails says so and keeps waiting', async () => {
    vi.spyOn(chatService, 'stopModelWait').mockRejectedValue(new Error('down'));
    card('MODEL_REGION_BLOCKED');
    wait();
    fireEvent.click(screen.getByTestId('model-wait-stop'));
    expect(await screen.findByText("That didn't work. Try again.")).toBeInTheDocument();
    expect(screen.getByTestId('model-wait')).toBeInTheDocument();
  });

  it('missing credentials lead to the existing sign-in', () => {
    const seen = vi.fn();
    window.addEventListener(FIX_SIGN_IN_EVENT, seen);
    card('MODEL_CREDENTIALS_MISSING');
    fireEvent.click(screen.getByTestId('chat-error-fix-sign-in'));
    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(FIX_SIGN_IN_EVENT, seen);
  });

  it('has nothing to press when inert', () => {
    card('MODEL_CREDENTIALS_MISSING', { inert: true });
    wait();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('another code keeps its card', () => {
    card('SDK_ERROR');
    expect(screen.queryByTestId('model-blocked-card')).toBeNull();
    expect(screen.getByRole('alert')).toHaveTextContent('the backend wording');
    expect(screen.getByTestId('continue-button')).toBeInTheDocument();
  });
});

describe('the wait in the session state', () => {
  it('is read from the entry, and a session no read lists waits no more', () => {
    expect(chatService.toStreamingStateEntry({ model_wait: { kind: 'region', outcome_at: AT } } as never).modelWait)
      .toEqual({ kind: 'region', outcomeAt: AT });
    expect(chatService.toStreamingStateEntry({} as never).modelWait).toBeUndefined();
    wait();
    act(() => modelWaitStore.applySnapshot({ other: null }));
    expect(modelWaitStore.get('s1')).toBeNull();
  });
});
