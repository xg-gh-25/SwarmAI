/** Types of scripts/startup-budget.mjs (plain ESM, so the build needs no compile step). */
import type { Plugin } from 'vite';

export interface BundleChunk {
  type: 'chunk';
  fileName: string;
  isEntry?: boolean;
  imports?: string[];
  code?: string;
  modules?: Record<string, { renderedLength?: number }>;
}
export const STARTUP_LIBRARIES: Record<string, string>;
export const LIBRARY_FREE_BYTES: number;
export const STARTUP_CEILING_BYTES: number;
export function packageOf(id: string): string | null;
export function startupChunks(bundle: Record<string, BundleChunk | { type: 'asset' }>): BundleChunk[];
export function judge(chunks: BundleChunk[], opts?: {
  libraries?: Record<string, string>; freeBytes?: number; ceiling?: number;
}): { total: number; byPackage: Map<string, { bytes: number; example: string }>; problems: string[];
  unneeded: string[] };
export function startupBudget(): Plugin;
