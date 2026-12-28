/**
 * SeesText — a part's text as it is read: Markdown laid out, and nothing in it that acts
 * (./seesFind). `words` are marked wherever they stand; `line` (1-based, in `text`) marks the
 * block that holds that line, for the reader to scroll to.
 *
 * @exports SeesText
 */
import { memo, useMemo } from 'react';
import ReactMarkdown from 'react-markdown';
import { asWritten, REMARK, rehypeSees } from './seesFind';

export const SeesText = memo(function SeesText({ text, words = '', line }: { text: string; words?: string; line?: number }) {
  const steps = useMemo(() => [[rehypeSees, { words, line }]] as never[], [words, line]);
  return <ReactMarkdown remarkPlugins={REMARK} rehypePlugins={steps} urlTransform={asWritten}>{text}</ReactMarkdown>;
});
