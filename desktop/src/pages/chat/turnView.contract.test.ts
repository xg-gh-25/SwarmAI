/**
 * Layer-4 contract: the tool-call adapter vs the REAL backend summaries.
 *
 * `__fixtures__/tool-summaries.json` is generated FROM
 * `backend/core/tool_summarizer.py` and kept in lockstep by
 * `backend/tests/test_tool_summary_fixture.py` (red there when the backend
 * wording changes). Here every real summary must lose the summarizer's own words,
 * and a file tool must give the path it touched — so a backend rewording that the
 * adapter no longer understands goes red on one side or the other.
 */
import { describe, it, expect } from 'vitest';
import fixture from './__fixtures__/tool-summaries.json';
import { toolCall } from './turnView';

type Row = { name: string; category: string; summary: string };

const FILE_TOOLS = ['Read', 'Write', 'Edit'];
/** The words tool_summarizer.py puts in front of what the call was given. */
const SUMMARIZER_WORDS = /^(?:Running:|Reading |Writing |Searching |Fetching |Loading |Using skill|Listing |Agent[ :(]|MCP:)/;

describe('toolCall × real backend summaries', () => {
  it('the fixture is non-empty (an empty contract would pass vacuously)', () => {
    expect((fixture as Row[]).length).toBeGreaterThanOrEqual(15);
  });

  it.each((fixture as Row[]).map((r) => [r.name, r.summary, r.category] as const))(
    '%s — %s',
    (name, summary, category) => {
      const call = toolCall({ type: 'tool_use', id: 'x', name, summary, category });
      expect(call.tool).toBe(name);
      expect(call.text).not.toMatch(SUMMARIZER_WORDS);
      // No row may carry the leading `cd <path>` of a Bash command.
      expect(call.text).not.toMatch(/^cd\s/);
      expect(call.text).not.toContain('/Users/x/repo &&');
      // A file tool links the file it touched, unless the summary was cut through the path.
      const whole = FILE_TOOLS.includes(name) && summary.length < 200;
      expect(call.path).toBe(whole ? summary.slice(summary.indexOf('/')) : undefined);
    },
  );
});
