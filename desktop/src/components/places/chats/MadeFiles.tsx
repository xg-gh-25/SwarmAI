/**
 * MadeFiles — what a chat made: a small picture and a name each, the rest counted. A click
 * opens the file beside the page; the one that is open is lit.
 *
 * `unfold` makes the count a button that shows the others (the open chat); in a row of the
 * list it is only said.
 *
 * @exports MadeFiles, outputName
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatOutput, ChatSummary } from '../../../services/chat';
import { baseName, fileTitle } from '../../layout/outcomes';
import { usePageCanvas } from '../PageCanvas';
import { Picture } from './Picture';

/** What the document calls itself, else its file name made readable. */
export const outputName = (o: ChatOutput) => fileTitle({ path: o.path, title: o.title === baseName(o.path) ? null : o.title });

export function MadeFiles({ summary, stamp, show, unfold, onOpen }: {
  summary: ChatSummary; /** when the chat last did something: its files may have changed then */ stamp: string; show: number; unfold?: boolean; onOpen: (o: ChatOutput) => void;
}) {
  const { t } = useTranslation();
  const { file } = usePageCanvas();
  const [all, setAll] = useState(false);
  const shown = all ? summary.outputs : summary.outputs.slice(0, show);
  const rest = summary.outputsTotal - shown.length;
  if (!shown.length) return null;
  const more = t('ui.ChatsPage.moreFiles', { count: rest });
  return (
    <div className="ch-made" data-testid="chat-made">
      {shown.map((o) => (
        <button key={o.path} type="button" className="ch-file" aria-pressed={file?.path === o.path} data-open={file?.path === o.path || undefined}
          title={`${outputName(o)}\n${o.path}`} onClick={() => onOpen(o)} data-testid="chat-file">
          <Picture path={o.path} stamp={stamp} /><span>{outputName(o)}</span>
        </button>
      ))}
      {rest > 0 && (unfold && !all && summary.outputs.length > show
        ? <button type="button" className="ch-more-files" onClick={() => setAll(true)} data-testid="chat-more-files">{more}</button>
        : <span className="ch-more-files">{more}</span>)}
    </div>
  );
}
