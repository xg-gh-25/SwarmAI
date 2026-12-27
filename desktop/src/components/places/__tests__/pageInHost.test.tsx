/** The page's host and the file beside it (layout/OverlayHost with ../PageCanvas): who takes
 *  Escape, and what is left when a page with a file is opened again. */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { OverlayProvider, useOverlay } from '../../../contexts/OverlayContext';
import { OverlayHost } from '../../layout/OverlayHost';
import { registerOverlay } from '../../layout/overlayRegistry';
import { usePageCanvas } from '../PageCanvas';
import { pageFiles } from '../pageFiles';

vi.mock('../../file-viewer/FileViewer', () => ({ default: () => <div data-testid="viewer" /> }));

function List() {
  const { open } = usePageCanvas();
  return <button data-testid="row" onClick={() => open({ path: 'a.md' })} />;
}
registerOverlay({ id: 'artifacts', render: () => <List /> });

function Nav() {
  const { openOverlay, closeOverlay } = useOverlay();
  return <><button data-testid="in" onClick={() => openOverlay('artifacts')} /><button data-testid="out" onClick={closeOverlay} /></>;
}
const click = (id: string) => fireEvent.click(screen.getByTestId(id));
const escape = () => fireEvent.keyDown(document.body, { key: 'Escape' });

afterEach(() => { cleanup(); act(() => pageFiles.reset()); });

it('Escape closes the file and then the page, also when the page is opened again with its file', async () => {
  render(<OverlayProvider><Nav /><OverlayHost /></OverlayProvider>);
  click('in');
  click('row');
  await screen.findByTestId('viewer');
  click('out');
  expect(screen.queryByTestId('row')).toBeNull();
  click('in');
  await screen.findByTestId('viewer');
  escape();
  expect(screen.queryByTestId('viewer')).toBeNull();
  expect(screen.getByTestId('row')).toBeTruthy();
  escape();
  expect(screen.queryByTestId('row')).toBeNull();
});
