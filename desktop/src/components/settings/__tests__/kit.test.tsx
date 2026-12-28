/**
 * kit: a text is saved on Enter and when it is left, once; a refused one says why and shows the
 * old value again; Escape puts it back and does not leave the page; a link goes to its part
 * once the page is ready, and again when it is followed again.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { ApiError } from '../../../services/api';
import { Part, Row, SavedText, SetPage, reasonOf, useSave } from '../kit';
import { show } from './harness';

const write = vi.fn<(v: string) => Promise<string>>();
function Field() {
  const [value, setValue] = useState('old');
  const { save, run } = useSave();
  return <Row title="Folder" save={save} testid="row"><SavedText testid="field" label="Folder" value={value} onSave={(v) => run(async () => setValue(await write(v)))} /></Row>;
}
const field = () => screen.getByTestId('field') as HTMLInputElement;
const said = () => screen.getByTestId('row-saved').textContent;
const type = (v: string) => fireEvent.change(field(), { target: { value: v } });

beforeEach(() => { write.mockReset().mockImplementation(async (v) => v); });

describe('SavedText', () => {
  it('Enter saves the trimmed text once, and leaving the field does not save it again', async () => {
    show(<Field />);
    type('  new ');
    fireEvent.keyDown(field(), { key: 'Enter' });
    fireEvent.blur(field());
    await waitFor(() => expect(said()).toBe('Saved'));
    expect(write.mock.calls).toEqual([['new']]);
    expect(field().value).toBe('new');
  });

  it('leaving the field saves; an unchanged one is not written', async () => {
    show(<Field />);
    fireEvent.blur(field());
    type('old ');
    fireEvent.blur(field());
    expect(write).not.toHaveBeenCalled();
    type('new');
    fireEvent.blur(field());
    await waitFor(() => expect(write).toHaveBeenCalledWith('new'));
  });

  it('refused: says why, without the setting\'s internal name, with the old value back', async () => {
    write.mockRejectedValue(new ApiError({ code: 'x', message: 'repos_dir: it is inside SwarmWS' }, 422));
    show(<Field />);
    type('bad');
    fireEvent.keyDown(field(), { key: 'Enter' });
    await waitFor(() => expect(said()).toBe('Not saved: it is inside SwarmWS'));
    expect(field().value).toBe('old');
  });

  it('Escape puts the text back and is not the page\'s; with nothing changed it is', () => {
    const page = vi.fn();
    window.addEventListener('keydown', page);
    show(<Field />);
    type('half');
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(field().value).toBe('old');
    expect(page).not.toHaveBeenCalled();
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(page).toHaveBeenCalledTimes(1);
    window.removeEventListener('keydown', page);
    expect(write).not.toHaveBeenCalled();
  });

  it('Enter that ends a word being composed does not save', () => {
    show(<Field />);
    type('文件');
    fireEvent.keyDown(field(), { key: 'Enter', isComposing: true });
    expect(write).not.toHaveBeenCalled();
  });
});

describe('a link to a part', () => {
  const went = vi.fn();
  beforeEach(() => { went.mockReset(); Element.prototype.scrollIntoView = function (this: Element) { went((this as HTMLElement).dataset.part); }; });
  const page = (asked: number, ready: boolean) => <SetPage title="T" at={{ part: 'b', asked }} ready={ready}><Part id="a" icon="x" hue={0} title="A">1</Part><Part id="b" icon="x" hue={1} title="B">2</Part></SetPage>;

  it('waits for the page, goes there once per request, and its title has the focus', () => {
    const { rerender } = show(page(1, false));
    expect(went).not.toHaveBeenCalled();
    rerender(page(1, true));
    rerender(page(1, true));
    expect(went.mock.calls).toEqual([['b']]);
    expect(document.activeElement?.textContent).toBe('B');
    rerender(page(2, true));
    expect(went).toHaveBeenCalledTimes(2);
  });
});

it('the reason is the message, whatever failed', async () => {
  expect(reasonOf(new Error('offline'))).toBe('offline');
  await act(async () => {});
});
