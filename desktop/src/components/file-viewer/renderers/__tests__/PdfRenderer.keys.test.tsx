/**
 * PdfRenderer — the arrow keys belong to whoever has focus.
 *
 * Bug: a window listener turned the page on every arrow key and swallowed it, so with a
 * PDF open in the Canvas the caret in the message box beside it did not move.
 */
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { useEffect } from 'react';
import PdfRenderer from '../PdfRenderer';
import { ViewerBarHost } from '../../ViewerBar';

vi.mock('react-pdf', () => ({
  pdfjs: { GlobalWorkerOptions: {} },
  Document: ({ children, onLoadSuccess }: { children: React.ReactNode; onLoadSuccess: (d: { numPages: number }) => void }) => {
    useEffect(() => { onLoadSuccess({ numPages: 5 }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
    return <div>{children}</div>;
  },
  Page: ({ pageNumber }: { pageNumber: number }) => <div>page {pageNumber}</div>,
}));

const show = () => render(
  <>
    <textarea data-testid="chat" />
    <ViewerBarHost><PdfRenderer filePath="a.pdf" fileName="a.pdf" content={null} encoding="base64" mimeType="application/pdf" fileSize={1} /></ViewerBarHost>
  </>,
);

describe('arrow keys', () => {
  it('leave the message box alone', () => {
    show();
    // fireEvent returns false when something called preventDefault
    expect(fireEvent.keyDown(screen.getByTestId('chat'), { key: 'ArrowRight' })).toBe(true);
    expect(screen.getByText('Page 1 / 5')).toBeTruthy();
  });

  it('turn the page once the document has focus, and up / down still scroll', () => {
    show();
    const doc = screen.getByRole('region', { name: 'a.pdf' });
    expect(doc.tabIndex).toBe(0);
    fireEvent.keyDown(doc, { key: 'ArrowRight' });
    expect(screen.getByText('Page 2 / 5')).toBeTruthy();
    fireEvent.keyDown(doc, { key: 'ArrowLeft' });
    expect(screen.getByText('Page 1 / 5')).toBeTruthy();
    expect(fireEvent.keyDown(doc, { key: 'ArrowDown' })).toBe(true);
    // from the bar's own buttons too: they are drawn outside the document's element
    fireEvent.keyDown(screen.getByTitle(/next page/i), { key: 'ArrowRight' });
    expect(screen.getByText('Page 2 / 5')).toBeTruthy();
  });

  it('go on after a click in the bar, also on the last page', () => {
    show();
    const press = (key: string) => fireEvent.keyDown(document.activeElement!, { key });
    // WebKit gives a clicked button no focus, and neither does fireEvent
    fireEvent.click(screen.getByTitle(/zoom in/i));
    press('ArrowRight');
    expect(screen.getByText('Page 2 / 5')).toBeTruthy();
    press('ArrowRight'); press('ArrowRight');
    fireEvent.click(screen.getByTitle(/next page/i));
    expect(screen.getByText('Page 5 / 5')).toBeTruthy();
    // the button is off now, and a browser takes the focus from it
    expect(document.activeElement).toBe(screen.getByTestId('pdf-viewer'));
    press('ArrowLeft');
    expect(screen.getByText('Page 4 / 5')).toBeTruthy();
  });
});
