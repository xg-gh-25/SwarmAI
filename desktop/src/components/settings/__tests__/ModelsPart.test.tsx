/**
 * ModelsPart, MoreModels (Settings, Account and model): thinking follows what the DEFAULT model
 * takes, which the backend says with every answer; the list of models is changed from what is
 * stored, never from what the page last saw.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import ModelsPart from '../account/ModelsPart';
import { useConfig } from '../settingsData';
import { ApiError } from '../../../services/api';
import { settingsConfig, show } from './harness';

const m = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), look: vi.fn() }));
vi.mock('../../../services/settings', () => ({ settingsService: { getAPIConfiguration: () => m.get(), updateAPIConfiguration: (u: unknown) => m.put(u), getBedrockModels: () => m.look() } }));

function Page() { return <ModelsPart settings={useConfig()} />; }
const modes = () => screen.getAllByTestId(/^thinking-mode-pick-/).map((b) => b.dataset.testid!.replace('thinking-mode-pick-', ''));
const on = (prefix: string) => screen.getAllByTestId(new RegExp(`^${prefix}-`)).filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.dataset.testid);

beforeEach(() => {
  for (const f of [m.get, m.put, m.look]) f.mockReset();
  m.get.mockResolvedValue(settingsConfig());
  m.look.mockResolvedValue({ available: true, error: null, models: [] });
});

describe('thinking', () => {
  it('offers only what the model takes, and says when the stored way is not in effect', async () => {
    m.get.mockResolvedValue(settingsConfig({ thinkingMode: 'disabled', supportedThinkingModes: ['adaptive'], effectiveThinkingMode: 'adaptive' }));
    m.put.mockResolvedValue(settingsConfig({ thinkingMode: 'adaptive', supportedThinkingModes: ['adaptive'], effectiveThinkingMode: 'adaptive' }));
    show(<Page />);
    expect((await screen.findByTestId('thinking-mode-not-in-effect')).textContent).toContain('You chose "Never"');
    expect(modes()).toEqual(['adaptive']);
    fireEvent.click(screen.getByTestId('thinking-mode-keep'));
    await waitFor(() => expect(screen.queryByTestId('thinking-mode-not-in-effect')).toBeNull());
    expect(m.put).toHaveBeenCalledWith({ thinkingMode: 'adaptive' });
  });

  it('an older backend that does not say: all three, the stored one on', async () => {
    m.get.mockResolvedValue(settingsConfig({ thinkingMode: 'enabled' }));
    show(<Page />);
    await screen.findByTestId('thinking-mode');
    expect(modes()).toEqual(['adaptive', 'enabled', 'disabled']);
    expect((screen.getByTestId('thinking-mode-pick') as HTMLSelectElement).value).toBe('enabled');
  });

  it('an unknown stored way is not called one', async () => {
    m.get.mockResolvedValue(settingsConfig({ thinkingMode: 'bogus', supportedThinkingModes: ['adaptive'], effectiveThinkingMode: 'adaptive' }));
    show(<Page />);
    await screen.findByTestId('thinking-mode');
    expect(screen.queryByTestId('thinking-mode-not-in-effect')).toBeNull();
  });

  it('another default model changes what is offered', async () => {
    m.get.mockResolvedValue(settingsConfig({ supportedThinkingModes: ['adaptive'], effectiveThinkingMode: 'adaptive' }));
    m.put.mockResolvedValue(settingsConfig({ defaultModel: 'claude-opus-4-8', thinkingMode: 'disabled', supportedThinkingModes: ['adaptive', 'enabled', 'disabled'], effectiveThinkingMode: 'disabled' }));
    show(<Page />);
    fireEvent.click(await screen.findByText('Opus 4.8'));
    await waitFor(() => expect(modes()).toEqual(['adaptive', 'enabled', 'disabled']));
    expect(m.put).toHaveBeenCalledWith({ defaultModel: 'claude-opus-4-8' });
    // it does not think: how hard is no question
    expect((screen.getByTestId('thinking-effort-pick-max') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('thinking-effort').textContent).toContain('Counts only when it may think first');
  });

  it('how hard is saved at the click; refused, it says why and the old one is on', async () => {
    m.put.mockRejectedValue(new ApiError({ code: 'x', message: 'no' }, 400));
    show(<Page />);
    fireEvent.click(await screen.findByTestId('thinking-effort-pick-max'));
    await waitFor(() => expect(screen.getByTestId('thinking-effort-saved').textContent).toBe('Not saved: no'));
    expect(m.put).toHaveBeenCalledWith({ thinkingEffort: 'max' });
    expect(on('thinking-effort-pick')).toEqual(['thinking-effort-pick-high']);
  });
});

describe('the usual model', () => {
  const list = ['claude-opus-5-5', 'claude-opus-4-8', 'a', 'b', 'c'];
  const others = () => screen.getByTestId('default-model-others') as HTMLSelectElement;

  it('the first three stand side by side, the others in a list that says how many and is used like them', async () => {
    m.get.mockResolvedValue(settingsConfig({ availableModels: list }));
    m.put.mockImplementation(async (u: Record<string, unknown>) => settingsConfig({ availableModels: list, ...u }));
    show(<Page />);
    await screen.findByTestId('default-model-others');
    expect(screen.getByTestId('default-model-pick').querySelectorAll('button')).toHaveLength(3);
    expect([others().value, others().options[0].textContent]).toEqual(['', '2 others']);
    fireEvent.change(others(), { target: { value: 'c' } });
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ defaultModel: 'c' }));
    await waitFor(() => expect(others().value).toBe('c'));   // it is said which one is used, though it is not side by side
    expect(on('model')).toEqual([]);
  });

  it('one that is refused leaves the old one on and says why; four need no list', async () => {
    m.get.mockResolvedValue(settingsConfig({ availableModels: list.slice(0, 4) }));
    m.put.mockRejectedValue(new ApiError({ code: 'x', message: 'no' }, 400));
    show(<Page />);
    fireEvent.click(await screen.findByTestId('model-b'));
    await waitFor(() => expect(screen.getByTestId('default-model-saved').textContent).toBe('Not saved: no'));
    expect(on('model')).toEqual(['model-claude-opus-5-5']);
    expect(screen.queryByTestId('default-model-others')).toBeNull();
  });
});

describe('the list of models', () => {
  const found = [{ shortName: 'claude-opus-5-5', bedrockId: 'us.a', isNew: false }, { shortName: 'claude-haiku-5', bedrockId: 'us.b', isNew: true }];
  const open = async () => { show(<Page />); fireEvent.click(await screen.findByTestId('models-more')); };

  it('one found on Bedrock joins the list and the map as they are stored now', async () => {
    m.look.mockResolvedValue({ available: true, error: null, models: found });
    await open();
    const add = await screen.findByRole('button', { name: 'Add Haiku 5' });
    expect(screen.queryByTestId('found-claude-opus-5-5')).toBeNull();
    // meanwhile another window added one
    m.get.mockResolvedValue(settingsConfig({ availableModels: ['claude-opus-5-5', 'claude-opus-4-8', 'other'], bedrockModelMap: { other: 'us.o' } }));
    m.put.mockImplementation(async (u: Record<string, unknown>) => settingsConfig(u));
    fireEvent.click(add);
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({
      availableModels: ['claude-opus-5-5', 'claude-opus-4-8', 'other', 'claude-haiku-5'], bedrockModelMap: { other: 'us.o', 'claude-haiku-5': 'us.b' } }));
    await waitFor(() => expect(screen.getByTestId('model-claude-haiku-5')).toBeTruthy());
  });

  it('Bedrock cannot say: why, and the list stays', async () => {
    m.look.mockResolvedValue({ available: false, error: 'AccessDenied', models: [] });
    await open();
    expect((await screen.findByTestId('models-look-failed')).textContent).toContain('AccessDenied');
    expect(screen.getByTestId('model-remove-claude-opus-4-8')).toBeTruthy();
  });

  it('one is added by its id; the default is never taken off, another one is', async () => {
    m.put.mockImplementation(async (u: Record<string, unknown>) => settingsConfig(u));
    await open();
    expect(await screen.findByTestId('models-none-new')).toBeTruthy();
    fireEvent.change(screen.getByTestId('model-id'), { target: { value: ' my-model ' } });
    fireEvent.click(screen.getByTestId('model-id-add'));
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ availableModels: ['claude-opus-5-5', 'claude-opus-4-8', 'my-model'] }));
    expect(screen.queryByTestId('model-remove-claude-opus-5-5')).toBeNull();
    await waitFor(() => expect((screen.getByTestId('model-remove-claude-opus-4-8') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId('model-remove-claude-opus-4-8'));
    await waitFor(() => expect(m.put).toHaveBeenLastCalledWith({ availableModels: ['claude-opus-5-5'] }));
  });

  it('one that became the default meanwhile is not taken off', async () => {
    await open();
    m.get.mockResolvedValue(settingsConfig({ defaultModel: 'claude-opus-4-8' }));
    fireEvent.click(screen.getByTestId('model-remove-claude-opus-4-8'));
    await waitFor(() => expect(screen.getByTestId('more-models-saved').textContent).toContain('choose another one first'));
    expect(m.put).not.toHaveBeenCalled();
  });
});
