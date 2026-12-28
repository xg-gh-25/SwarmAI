/**
 * AuthConfigPanel tests (AC4 + AC5).
 *
 * AC4: SSO must NOT show a dead editable Account ID input (boto3/SSO reads the
 *      account from the profile; an editable value was silently discarded).
 *      ADA keeps the editable field (it builds the ada-credentials-update cmd).
 * AC5: verify happens with the attempted override body; persist only on success.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import AuthConfigPanel from '../AuthConfigPanel';

const mockVerifyAuth = vi.fn();
const mockGetAuthHint = vi.fn();
const mockGetAPIConfiguration = vi.fn();
const mockUpdateAPIConfiguration = vi.fn();

const mockSetAuthMethod = vi.fn();
const mockPersistBearerToken = vi.fn();

vi.mock('../../../services/system', () => ({
  systemService: {
    verifyAuth: (...a: unknown[]) => mockVerifyAuth(...a),
    getAuthHint: (...a: unknown[]) => mockGetAuthHint(...a),
    setAuthMethod: (...a: unknown[]) => mockSetAuthMethod(...a),
    persistBearerToken: (...a: unknown[]) => mockPersistBearerToken(...a),
  },
}));
vi.mock('../../../services/settings', () => ({
  settingsService: {
    getAPIConfiguration: (...a: unknown[]) => mockGetAPIConfiguration(...a),
    updateAPIConfiguration: (...a: unknown[]) => mockUpdateAPIConfiguration(...a),
  },
}));
vi.mock('../../common', () => ({
  Dropdown: ({ label }: { label: string }) => <div data-testid="dropdown">{label}</div>,
}));

beforeEach(() => {
  vi.clearAllMocks();
  mockGetAPIConfiguration.mockResolvedValue({ awsRegion: 'us-east-1' });
  mockUpdateAPIConfiguration.mockResolvedValue({});
  mockVerifyAuth.mockResolvedValue({ success: true, model: 'claude-opus-4-8', latencyMs: 100 });
  mockSetAuthMethod.mockResolvedValue(undefined);
  mockPersistBearerToken.mockResolvedValue(undefined);
});

describe('AuthConfigPanel — AC2 context-filtered method cards', () => {
  it('internal context shows ADA + SSO, NOT Anthropic Direct', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'internal', suggestedMethod: 'ada', hasAdaDir: true, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    expect(screen.getByText('Ada')).toBeInTheDocument();
    expect(screen.getByText('AWS SSO')).toBeInTheDocument();
    expect(screen.queryByText(/Anthropic/i)).not.toBeInTheDocument();
  });

  it('external context shows SSO + Bedrock key, NOT ADA, never Anthropic', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    expect(screen.getByText('AWS SSO')).toBeInTheDocument();
    expect(screen.getByText('Bedrock API Key')).toBeInTheDocument();
    expect(screen.queryByText(/Anthropic/i)).not.toBeInTheDocument();   // not supported
    expect(screen.queryByText('Ada')).not.toBeInTheDocument();
  });

  it('one-click toggle flips external -> internal card set', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    // external: no ADA yet
    expect(screen.queryByText('Ada')).not.toBeInTheDocument();
    // toggle to internal
    const toggle = screen.getByText(/internal \(ADA\) setup/i);
    await act(async () => { fireEvent.click(toggle); });
    expect(screen.getByText('Ada')).toBeInTheDocument();
  });

  // ── AC6: Bedrock API Key card in BOTH contexts + short-term guidance ──
  it('shows Bedrock API Key card in EXTERNAL context', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    expect(screen.getByText('Bedrock API Key')).toBeInTheDocument();
  });

  it('shows Bedrock API Key card in INTERNAL context too (account-agnostic)', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'internal', suggestedMethod: 'ada', hasAdaDir: true, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    expect(screen.getByText('Bedrock API Key')).toBeInTheDocument();
  });

  it('Bedrock API Key card shows a bearer-token input + short-term-key guidance + long-term warning', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'bedrock_api_key', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('Bedrock API Key').closest('button')!); });
    // password input for the token
    expect(screen.getByPlaceholderText(/ABSK/i)).toBeInTheDocument();
    // default-guides to short-term keys (guidance mentions "max 12h"), warns on long-term
    expect(screen.getByText(/max 12h/i)).toBeInTheDocument();
    expect(screen.getByText(/long-term keys/i)).toBeInTheDocument();
  });

  it('successful Bedrock API Key verify persists the token via persistBearerToken + sets method', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'bedrock_api_key', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="settings" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('Bedrock API Key').closest('button')!); });
    const tokenInput = screen.getByPlaceholderText(/ABSK/i);
    await act(async () => { fireEvent.change(tokenInput, { target: { value: 'bearer-tok-xyz' } }); });
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockPersistBearerToken).toHaveBeenCalledWith('bearer-tok-xyz'));
    // verify sent the token + auth_method
    expect(mockVerifyAuth).toHaveBeenCalledWith(expect.objectContaining({
      auth_method: 'bedrock_api_key', aws_bearer_token_bedrock: 'bearer-tok-xyz',
    }));
    expect(mockSetAuthMethod).toHaveBeenCalledWith('bedrock_api_key', 'external');
  });

  // ── F1b: verify override must carry auth_method for ada/sso too (not only
  //    bedrock_api_key), so the backend's method-aware remediation resolves the
  //    real method instead of None (→ generic fallback, losing the SSO hint). ──
  it('SSO verify sends auth_method:sso in the override body', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('AWS SSO').closest('button')!); });
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockVerifyAuth).toHaveBeenCalled());
    expect(mockVerifyAuth).toHaveBeenCalledWith(expect.objectContaining({
      auth_method: 'sso',
    }));
  });

  it('ADA verify sends auth_method:ada in the override body', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'internal', suggestedMethod: 'ada', hasAdaDir: true, runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('Ada').closest('button')!); });
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockVerifyAuth).toHaveBeenCalled());
    expect(mockVerifyAuth).toHaveBeenCalledWith(expect.objectContaining({ auth_method: 'ada' }));
  });
});

describe('AuthConfigPanel — F3 low-confidence detection makes the toggle prominent', () => {
  it('low confidence: shows a discoverable "which environment?" prompt near the toggle', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'external', suggestedMethod: 'sso', hasAdaDir: false,
      detectionConfidence: 'low', runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    // A low-confidence hint surfaces a prominent confirm-your-environment prompt
    // (not just the tiny dotted link), so a pre-mwinit Amazon employee finds it.
    expect(screen.getByText(/couldn't detect|not sure|which environment|confirm your environment/i)).toBeInTheDocument();
  });

  it('high confidence: does NOT show the prominent prompt (toggle stays subtle)', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'internal', suggestedMethod: 'ada', hasAdaDir: true,
      detectionConfidence: 'high', runMode: 'desktop',
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    expect(screen.queryByText(/couldn't detect|which environment|confirm your environment/i)).not.toBeInTheDocument();
  });
});

describe('AuthConfigPanel — AC4 SSO account input', () => {
  it('SSO with a probed account shows a READ-ONLY account (no editable textbox)', async () => {
    mockGetAuthHint.mockResolvedValue({
      suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
      iamDetails: { accountId: '123456789012', region: 'us-east-1' },
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    // The probed account is shown (findBy waits for the mount-effect state set)...
    expect(await screen.findByText('123456789012')).toBeInTheDocument();
    // ...but NOT as an editable input with the old placeholder.
    expect(screen.queryByPlaceholderText(/12-digit AWS account ID/i)).not.toBeInTheDocument();
  });

  it('SSO with NO probed account hides the field entirely (no empty read-only box)', async () => {
    mockGetAuthHint.mockResolvedValue({
      suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop',
      // no iamDetails, no adaDetails → accountId stays ''
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    // No editable input AND no read-only "AWS Account ID" label at all.
    expect(screen.queryByPlaceholderText(/12-digit AWS account ID/i)).not.toBeInTheDocument();
    expect(screen.queryByText('AWS Account ID')).not.toBeInTheDocument();
  });

  it('ADA keeps an EDITABLE account input', async () => {
    mockGetAuthHint.mockResolvedValue({
      deploymentContext: 'internal', suggestedMethod: 'ada', hasAdaDir: true, runMode: 'desktop',
      adaDetails: { accountId: '', roleName: '' },
    });
    render(<AuthConfigPanel mode="onboarding" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    // Select ADA method (card button)
    await act(async () => { fireEvent.click(screen.getByText('Ada').closest('button')!); });
    expect(screen.getByPlaceholderText(/12-digit AWS account ID/i)).toBeInTheDocument();
  });
});

describe('AuthConfigPanel — AC5 verify then persist', () => {
  it('failed verify does NOT persist config', async () => {
    mockGetAuthHint.mockResolvedValue({ suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop' });
    mockVerifyAuth.mockResolvedValue({ success: false, errorType: 'access_denied', fixHint: 'x' });
    render(<AuthConfigPanel mode="settings" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockVerifyAuth).toHaveBeenCalled());
    expect(mockUpdateAPIConfiguration).not.toHaveBeenCalled();
  });

  it('successful verify passes the attempted override to verifyAuth, then persists', async () => {
    mockGetAuthHint.mockResolvedValue({ suggestedMethod: 'sso', hasAdaDir: false, runMode: 'desktop' });
    render(<AuthConfigPanel mode="settings" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockUpdateAPIConfiguration).toHaveBeenCalled());
    expect(mockVerifyAuth).toHaveBeenCalledWith(expect.objectContaining({ auth_method: 'sso' }));
    // only the region goes through the settings route; the method goes through its own
    const persisted = mockUpdateAPIConfiguration.mock.calls[0][0] as Record<string, unknown>;
    expect(Object.keys(persisted)).toEqual(['aws_region']);
  });

  it('on a page that changes the region itself, verifying writes the region there is now', async () => {
    mockGetAuthHint.mockResolvedValue({ suggestedMethod: 'iam_role', hasAdaDir: false, runMode: 'hive', iamDetails: { accountId: '123456789012', region: 'us-east-1' } });
    const { rerender } = render(<AuthConfigPanel mode="settings" region="us-east-1" />);
    await waitFor(() => screen.getByText('Verify Connection'));
    rerender(<AuthConfigPanel mode="settings" region="eu-west-1" />);
    await act(async () => { fireEvent.click(screen.getByText('Verify Connection').closest('button')!); });
    await waitFor(() => expect(mockUpdateAPIConfiguration).toHaveBeenCalledWith({ aws_region: 'eu-west-1' }));
    expect(mockGetAPIConfiguration).not.toHaveBeenCalled();
    expect(await screen.findByText(/claude-opus-4-8/)).toBeInTheDocument();
    rerender(<AuthConfigPanel mode="settings" region="us-west-2" />);
    expect(screen.queryByText(/claude-opus-4-8/)).not.toBeInTheDocument();   // that was another region
  });
});
