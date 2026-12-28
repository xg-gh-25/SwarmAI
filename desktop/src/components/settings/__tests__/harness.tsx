/** What the settings tests share: a render with its own query cache, and the account and the
 *  settings in the shape the backend sends them. */
import type { ReactElement } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { AwsAccountView } from '../../../services/awsAccount';

export function show(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (x: ReactElement) => <QueryClientProvider client={client}>{x}</QueryClientProvider>;
  const got = render(wrap(ui));
  return { ...got, client, rerender: (x: ReactElement) => got.rerender(wrap(x)) };
}

const ok = { status: 'ok' as const, detail: 'x' };
export const accountView = (over: Partial<AwsAccountView> = {}): AwsAccountView => ({
  state: 'connected', state_detail: null,
  account: {
    source: 'ada', account_id: '444455556666', region: 'us-east-1', context: 'internal',
    profile: null, caller_arn: 'arn:aws:sts::444455556666:assumed-role/Admin/me',
    verified_at: '2026-10-31T09:00:00+00:00', derived: true, ada: { role: 'Admin', provider: 'isengard' },
  },
  chat_via: 'aws', region: 'us-east-1',
  capabilities: { bedrock: ok, hive: { ...ok, basis: 'read-only' }, storage: ok, voice: ok, checked_at: '2026-10-31T09:00:00+00:00' },
  profile_file: '/tmp/aws/config', supported: true, remediation: null,
  ...over,
});

/** GET /settings as services/settings gives it. */
export const settingsConfig = (over: Record<string, unknown> = {}) => ({
  awsRegion: 'us-east-1', defaultModel: 'claude-opus-5-5', availableModels: ['claude-opus-5-5', 'claude-opus-4-8'], bedrockModelMap: {},
  thinkingMode: 'adaptive', thinkingEffort: 'high', reposDir: '~/SwarmAI-Repos', voiceSttEngine: 'transcribe',
  voicePttShortcut: 'Alt+Shift+Space', voiceStopShortcut: 'Alt+Shift+Escape', awsCredentialsConfigured: true, ...over,
});
