/**
 * Pure bridge utility: TreeNode → FileTreeItem conversion.
 *
 * This is the single conversion point from the canonical `TreeNode` type
 * (used by the workspace explorer) to the deprecated `FileTreeItem` type
 * (retained for backward compatibility with chat and layout components).
 */

import type { TreeNode } from '../../types';
import type { FileTreeItem } from './FileTreeNode';

export function toFileTreeItem(node: TreeNode): FileTreeItem {
  return {
    name: node.name,
    type: node.type,
    path: node.path,
  };
}
