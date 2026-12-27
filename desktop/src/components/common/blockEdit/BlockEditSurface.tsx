/**
 * BlockEditSurface — round the Markdown preview of a file: its blocks get their source lines
 * and can become their own source text (useBlockEdit). With `changes`, what the last turn
 * changed is drawn into it (../changes). Only what is inside it changes; every other user of
 * MarkdownRenderer, the chat first of all, draws as before.
 */
import { useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { MarkdownExtensionContext, type MarkdownExtension } from '../markdownExtension';
import { BlockEditContext } from './blockEditContext';
import { MarkdownBlock } from './MarkdownBlock';
import { BLOCK_TAGS, rehypeSourceBlocks } from './markdownBlocks';
import type { useBlockEdit } from './useBlockEdit';
import { CHANGE_COMPONENTS, ChangesContext, type ChangesView } from '../changes/ChangeParts';
import { rehypeChanges } from '../changes/rehypeChanges';

// one map for good: a new one would draw every block again
const components = { ...Object.fromEntries(BLOCK_TAGS.map((tag) => [tag, MarkdownBlock])), ...CHANGE_COMPONENTS };
const EXTENSION: MarkdownExtension = { rehypePlugins: [rehypeSourceBlocks], components };

export function BlockEditSurface({ edit, changes, markdown, children }: {
  edit: ReturnType<typeof useBlockEdit>;
  /** The changes to draw, of the text that is drawn; null: none. */
  changes?: ChangesView | null;
  /** The preview is the file's own Markdown (a notebook's cells are not: their lines are not the file's). */
  markdown: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const drawn = changes?.of;
  const extension = useMemo<MarkdownExtension>(() => (drawn
    ? { rehypePlugins: [rehypeSourceBlocks, [rehypeChanges, drawn]], components } : EXTENSION), [drawn]);
  if (!markdown) return children;
  return (
    <MarkdownExtensionContext.Provider value={extension}>
      <BlockEditContext.Provider value={edit.value}>
        <ChangesContext.Provider value={changes ?? null}>
          <span id={edit.hintId} hidden>{t('ui.BlockEdit.blockHint')}</span>
          {children}
        </ChangesContext.Provider>
      </BlockEditContext.Provider>
    </MarkdownExtensionContext.Provider>
  );
}
