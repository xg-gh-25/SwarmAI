/**
 * MarkdownBlock — a top-level block of the Markdown preview that can be edited in place
 * (docs/design/2026-12-27-canvas-review-in-place.md §5). rehypeSourceBlocks makes the
 * element, with the block's source lines on it; useBlockEdit decides when it is open.
 *
 * Open, the block is hidden, not removed: what was selected in it is still there when the
 * box closes. The box is a text area as tall as its text: a hidden copy of the text in the
 * same grid cell gives the height and the caret's place.
 */
import { memo, useContext, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { BlockEditContext, type BlockEditValue, type OpenBox } from './blockEditContext';
import { FROM, KIND, TO } from './markdownBlocks';

/** Kinds whose source is lined up by its characters. */
const MONO = new Set(['pre', 'table', 'html']);
const TEXT = 'col-start-1 row-start-1 m-0 w-full px-2 py-1 border border-transparent whitespace-pre-wrap [overflow-wrap:anywhere] [tab-size:4]';

interface Props {
  [FROM]?: number | string;
  [TO]?: number | string;
  [KIND]?: string;
  children?: ReactNode;
}

export const MarkdownBlock = memo(function MarkdownBlock(props: Props) {
  const edit = useContext(BlockEditContext);
  const from = Number(props[FROM]);
  const kind = props[KIND] ?? '';
  const open = edit?.box?.from === from ? edit.box : null;
  return (
    <>
      <div
        {...{ [FROM]: from, [TO]: Number(props[TO]), [KIND]: kind }}
        hidden={!!open}
        // -1: useBlockEdit makes one block at a time the Tab stop, not each of hundreds
        {...(edit?.hintId ? { tabIndex: -1, role: 'group', 'aria-describedby': edit.hintId } : {})}
        // the ring the app's other keyboard stops have: text-coloured, never blue
        className="md-block rounded-sm focus-visible:[outline:2px_solid_var(--color-text-muted)] focus-visible:[outline-offset:4px]"
      >
        {props.children}
      </div>
      {open && edit && <BlockBox box={open} mono={MONO.has(kind)} edit={edit} />}
    </>
  );
});

function BlockBox({ box, mono, edit }: { box: OpenBox; mono: boolean; edit: BlockEditValue }) {
  const { t } = useTranslation();
  const [text, setText] = useState(edit.draft);
  const area = useRef<HTMLTextAreaElement>(null);
  const copy = useRef<HTMLDivElement>(null);

  /** Where the caret is in the window, read off the copy of the text. */
  const caret = () => {
    const el = area.current;
    const node = copy.current?.firstChild;
    if (!el || !node) return null;
    const at = el.selectionDirection === 'backward' ? el.selectionStart : el.selectionEnd;
    const r = document.createRange();
    r.setStart(node, at);
    r.setEnd(node, at + 1); // the copy ends with one more character
    return r.getBoundingClientRect?.() ?? null;
  };
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.setSelectionRange(box.select[0], box.select[1]);
    edit.opened(el, caret());
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the box opens
  }, []);
  const typedOnce = useRef(false);
  useLayoutEffect(() => {
    if (typedOnce.current) edit.follow(caret());
    typedOnce.current = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- when the text changed
  }, [text]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    // A key that ends an input-method composition is the input method's (WebKit: only the
    // code says so): not the box's, and not the editor's round it, whose Escape closes the file.
    if (e.nativeEvent.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
    const mod = e.metaKey || e.ctrlKey;
    if (e.key === 'Escape') edit.giveUp();
    else if (mod && (e.key === 'Enter' || e.key.toLowerCase() === 's')) edit.leave('key');
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  // The caret goes by keys (held down too), by a click, by a drag: followed when it really
  // moved, so a key that moves nothing never pulls the view back from where it was scrolled.
  const last = useRef(box.select.join());
  const dragging = useRef(false);
  const onSelect = () => {
    const el = area.current;
    if (!el || dragging.current || last.current === `${el.selectionStart},${el.selectionEnd}`) return;
    last.current = `${el.selectionStart},${el.selectionEnd}`;
    const all = el.selectionStart === 0 && el.selectionEnd === el.value.length;
    edit.follow(all ? null : caret()); // everything selected: there is no one place to show
  };
  // the preview reads its own selection and clicks; these are the box's
  const own = (e: React.SyntheticEvent) => e.stopPropagation();

  return (
    <div className="my-2" data-testid="block-edit" onMouseUp={own} onKeyUp={own} onDoubleClick={own}>
      <div className={`grid leading-[1.6] ${mono ? 'font-mono text-[0.92rem]' : 'text-[1rem]'}`}>
        <div ref={copy} className={`${TEXT} invisible`} aria-hidden="true">{`${text}\u200b`}</div>
        <textarea
          ref={area}
          value={text}
          rows={1}
          onChange={(e) => { setText(e.target.value); edit.typed(e.target.value); }}
          onKeyDown={onKeyDown}
          onSelect={onSelect}
          onMouseDown={() => {
            dragging.current = true;
            // before the release reaches the box, which keeps it from the preview and from the window
            window.addEventListener('mouseup', () => { dragging.current = false; onSelect(); }, { capture: true, once: true });
          }}
          // still the focused element: the person went to another window, not out of the box
          onBlur={() => { if (document.activeElement !== area.current) edit.leave('blur'); }}
          aria-label={t('ui.BlockEdit.boxLabel')}
          aria-describedby={edit.boxHintId}
          spellCheck={false}
          autoCapitalize="off"
          autoCorrect="off"
          className={`${TEXT} block h-full resize-none overflow-hidden rounded-md bg-[var(--color-card)] text-[var(--color-text)] !border-[var(--color-text-muted)] outline-none`}
          data-testid="block-edit-input"
        />
      </div>
    </div>
  );
}
