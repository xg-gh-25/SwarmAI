/**
 * CMBrainOverlay "Needs you" load-error classification of what every turn carries.
 * A failed load
 * classifies 4xx-vs-outage while PRESERVING the domain nuance ("This is NOT
 * 'nothing to do'.") on the outage branch.
 *
 * CMBrain uses TanStack Query (api.get under the hood) — mock api.get to reject,
 * wrap in a QueryClientProvider with retry disabled so isError fires immediately.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { CMBrainContent } from '../CMBrainOverlay';
import api, { ApiError } from '../../../services/api';

vi.mock('../../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../services/api')>();
  return { ...actual, default: { get: vi.fn() } };
});

function renderOpen() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <CMBrainContent />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByTestId('cm-tab-context'));
}

describe('CMBrainOverlay needs-error classification', () => {
  beforeEach(() => vi.clearAllMocks());

  it('4xx → client-error message, NOT the outage nuance', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    (api.get as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError({ code: 'VALIDATION_FAILED', message: 'bad' }, 400),
    );
    renderOpen();
    const err = await screen.findByTestId('cm-needs-error');
    expect(err.textContent).toContain('HTTP 400');
    expect(err.textContent).toContain('client error');
    expect(err.textContent).not.toContain('nothing to do');
  });

  it('outage → preserves the "NOT nothing to do" domain nuance', async () => {
    (api.get as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError({ code: 'SERVICE_UNAVAILABLE', message: 'down' }, 503),
    );
    renderOpen();
    const err = await screen.findByTestId('cm-needs-error');
    expect(err.textContent).toContain('nothing to do');
    expect(err.textContent).toContain('SwarmAI may not be running');
    expect(err.textContent).not.toContain('client error');
  });
});
