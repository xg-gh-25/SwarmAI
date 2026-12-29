import { createContext, type ComponentType } from 'react';
import type { PluggableList } from 'unified';

/**
 * What a surface adds to the MarkdownRenderer under it: rehype steps (run before the
 * renderer's own), steps on the Markdown tree, and the components of the elements those steps make. Null everywhere
 * but where a surface provides one (the chat's assistant text: pages/chat/refNames.ts), so
 * every other user of MarkdownRenderer renders exactly as without it. The value must be
 * stable between renders: a new `components` object remounts what it draws.
 */
export interface MarkdownExtension {
  /** Steps on the Markdown tree, after the renderer's own. */
  remarkPlugins?: PluggableList;
  rehypePlugins: PluggableList;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- react-markdown's component props, as MarkdownRenderer's own map
  components: Record<string, ComponentType<any>>;
}

export const MarkdownExtensionContext = createContext<MarkdownExtension | null>(null);
