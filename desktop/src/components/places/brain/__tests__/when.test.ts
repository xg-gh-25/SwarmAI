/** Times on the Brain page (../when): words for near days, nothing for a time nobody knows. */
import { describe, expect, it } from 'vitest';
import i18n from '../../../../i18n';
import { agoText, whenText } from '../when';

const t = i18n.t.bind(i18n);
const now = new Date(2026, 11, 27, 15, 0);
const at = (d: Date | string | null) => whenText(typeof d === 'string' || !d ? d : d.toISOString(), 'en', t, now);

describe('whenText', () => {
  it('today, yesterday, then a date; another year says so', () => {
    expect(at(new Date(2026, 11, 27, 9, 5))).toBe('today 09:05');
    expect(at(new Date(2026, 11, 26, 23, 59))).toBe('yesterday 23:59');
    expect(at(new Date(2026, 11, 20, 9, 0))).toBe('Dec 20');
    expect(at(new Date(2025, 11, 20, 9, 0))).toBe('Dec 20, 2025');
  });
  it('a day without a time is that day here, with no hour made up', () => {
    expect([at('2026-12-27'), at('2026-12-26'), at('2026-12-25')]).toEqual(['today', 'yesterday', 'Dec 25']);
  });
  it('nothing for no time or no date', () => { expect([at(null), at('soon')]).toEqual(['', '']); });
});

it("the backend's words in the UI's; its placeholder says nothing", () => {
  expect(['just now', '3m ago', '1h ago', '5d ago', '--', undefined].map((s) => agoText(s, t))).toEqual(['just now', '3 minutes ago', '1 hour ago', '5 days ago', '', '']);
});
