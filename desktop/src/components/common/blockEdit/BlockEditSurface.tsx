/**
 * BlockEditSurface — round the Markdown preview of a file: its blocks get their source lines
 * and can become their own source text (useBlockEdit). Only what is inside it changes; every
 * other user of MarkdownRenderer, the chat first of all, draws as before.
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { MarkdownExtensionContext, type MarkdownExtension } from '../markdownExtension';
import { BlockEditContext } from './blockEditContext';
import { MarkdownBlock } from './MarkdownBlock';
import { BLOCK_TAGS, rehypeSourceBlocks } from './markdownBlocks';
import type { useBlockEdit } from './useBlockEdit';

// one object for good: a new one would draw every block again
const EXTENSION: MarkdownExtension = {
  rehypePlugins: [rehypeSourceBlocks],
  components: Object.fromEntries(BLOCK_TAGS.map((tag) => [tag, MarkdownBlock])),
};

export function BlockEditSurface({ edit, markdown, children }: {
  edit: ReturnType<typeof useBlockEdit>;
  /** The preview is the file's own Markdown (a notebook's cells are not: their lines are not the file's). */
  markdown: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  if (!markdown) return children;
  return (
    <MarkdownExtensionContext.Provider value={EXTENSION}>
      <BlockEditContext.Provider value={edit.value}>
        <span id={edit.hintId} hidden>{t('ui.BlockEdit.blockHint')}</span>
        {children}
      </BlockEditContext.Provider>
    </MarkdownExtensionContext.Provider>
  );
}
