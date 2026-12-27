/**
 * The Brain page as the app mounts it, for its tests: over the real services and `./backend`,
 * with the overlay id as the app holds it. Each test file mocks `services/api`, the file viewer
 * and the heavy parts itself (vi.mock is per file).
 */
import { useEffect } from 'react';
import { vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { OverlayProvider, useOverlay } from '../../../../contexts/OverlayContext';
import type { OverlayId } from '../../../layout/overlayIds';
import { PageCanvasFrame, PageFileViewers } from '../../PageCanvas';
import { BrainPage } from '../BrainPage';

let open: (id: OverlayId) => void = () => undefined;
/** Another surface asks for a page (the nav, a link, the agent). */
export const openPage = (id: OverlayId) => act(() => open(id));

export function show(id: OverlayId = 'brain-hub') {
  const close = vi.fn();
  const onDispatch = vi.fn((_prompt: string, _opts?: { autoSend?: boolean }) => true);
  function Host() {
    const { activeOverlay, openOverlay } = useOverlay();
    useEffect(() => { open = openOverlay; openOverlay(id); }, [openOverlay]);
    if (!activeOverlay) return null;
    if (activeOverlay === 'new-brain') return <div data-testid="new-brain-page" />;
    return (
      <div data-testid="host" data-id={activeOverlay}>
        <PageFileViewers shown="brain" />
        <PageCanvasFrame place="brain"><BrainPage id={activeOverlay} close={close} onDispatch={onDispatch} /></PageCanvasFrame>
      </div>
    );
  }
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(<QueryClientProvider client={qc}><OverlayProvider><Host /></OverlayProvider></QueryClientProvider>);
  return { close, onDispatch, ...view };
}

export const shownId = () => screen.getByTestId('host').dataset.id;
export const view = () => screen.getByTestId('brain-page').dataset.view;
