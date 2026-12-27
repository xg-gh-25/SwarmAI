/**
 * A Hive's final reply as the run pop-up shows it: the opening paragraph as the result, the
 * whole reply behind it, and what it said is still open. Pure.
 *
 * The reply's own trailing ```left and ```next-steps blocks are taken off with the chat's
 * parsers (pages/chat/turnView): ``left`` is a part of its own, a next step on a Hive is
 * nothing to click here.
 *
 * @exports splitReport, acceptanceClauses
 */
import { extractLeft, extractNextSteps } from '../../pages/chat/turnView';

export interface ReportParts {
  /** the opening paragraph; '' when the reply opens with something else */
  lead: string;
  /** the whole reply, without its trailing blocks */
  full: string;
  /** the full reply says more than the opening */
  more: boolean;
  left: string[];
}

/** A line that opens a heading, a list, a quote, a table row or a code block. */
const BLOCK_START = /^\s{0,3}(?:#{1,6}\s|[-*+]\s|\d{1,9}[.)]\s|>|\||```|~~~)/;
/** The line under a table's header: dashes, colons and at least one bar. */
const TABLE_RULE = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$/;

export function splitReport(report: string): ReportParts {
  const l = extractLeft(extractNextSteps(report, false).text, false);
  const full = l.text.trim();
  const lead: string[] = [];
  const lines = full.split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    if (!lines[i].trim() || BLOCK_START.test(lines[i]) || TABLE_RULE.test(lines[i + 1] ?? '')) break;
    lead.push(lines[i]);
  }
  const text = lead.join('\n').trim();
  return { lead: text, full, more: text !== full, left: l.left };
}

/** The acceptance's clauses, one per row: split on semicolons (either width) and line
 *  breaks, never on commas; each trimmed and otherwise unchanged, empty pieces dropped. */
export function acceptanceClauses(text: string | null | undefined): string[] {
  if (typeof text !== 'string') return [];
  return text.split(/[;；\n]/).map((x) => x.trim()).filter(Boolean);
}
