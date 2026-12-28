/**
 * PageLooks: the line about the look at a delivery's pages, and what opens under it.
 *
 * What is tested: each form of the line in both languages (counts, fixed, changed since, not
 * looked at and why, no reader named); it opens to the findings, serious first, with the picture
 * (asked of the backend, or carried by a Hive's result, or left out when it is gone); a page's
 * words stay text; nothing is drawn without a page. Where it stands: a reply's output card, also
 * one with only the line.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import i18n from '../../../i18n';
import api from '../../../services/api';
import { deriveTurnView } from '../../../pages/chat/turnView';
import { OutputCard } from '../../../pages/chat/components/TurnCards';
import type { ContentBlock } from '../../../types';
import { PageLooks, type LookFinding, type PageLook } from '../PageLooks';

const finding = (check: string, over: Partial<LookFinding> = {}): LookFinding => ({
  check, severity: 'HIGH', place: 'the three columns', what: `${check} fails`, fix: 'one list', ...over,
});
const page = (over: Partial<PageLook> = {}): PageLook => ({ page: 'mock.html', looked: true, serious: 0, fixed: 0, findings: [], ...over });
const line = () => screen.getByTestId('page-look-line').textContent;

beforeEach(async () => { await i18n.changeLanguage('en'); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('the line', () => {
  it.each<[string, PageLook[], boolean | null, string, string]>([
    ['nothing serious', [page(), page({ page: 'b' }), page({ page: 'c' })], null,
      'Interface review: looked at 3 pages · 0 serious', '界面评审：看了 3 页 · 0 个严重问题'],
    ['all fixed', [page({ serious: 2, fixed: 2 })], null,
      'Interface review: looked at 1 page · 2 serious · all fixed', '界面评审：看了 1 页 · 2 个严重问题 · 都已改好'],
    ['some fixed, changed since', [page({ serious: 3, fixed: 1, changed_since: true })], null,
      'Interface review: looked at 1 page · 3 serious · 1 fixed · 1 page changed after the look',
      '界面评审：看了 1 页 · 3 个严重问题 · 改好 1 个 · 1 页看过之后又改了'],
    ['not looked at', [page({ looked: false, reason: 'no_walk' })], null,
      'Interface review: not looked at: no walk shows this page', '界面评审：没看：没有走查会打开这个页面'],
    ['one of two, for nobody', [page({ serious: 1 }), page({ page: 'b', looked: false, reason: 'network' })], false,
      'Interface review: looked at 1 page · 1 serious · none fixed · 1 not looked at: it loads scripts, styles or data from the network · the task did not say who the page is for',
      '界面评审：看了 1 页 · 1 个严重问题 · 都还没改 · 1 页没看：页面要从网络加载脚本、样式或数据 · 任务没写这个页面给谁看'],
    ['files no walk shows beside a page', [page(), page({ page: 'x.css', more: 2, looked: false, reason: 'no_walk' })], null,
      'Interface review: looked at 1 page · 0 serious · 3 not looked at: no walk shows this page',
      '界面评审：看了 1 页 · 0 个严重问题 · 3 页没看：没有走查会打开这个页面'],
    ['a reason this version does not know', [page({ looked: false, reason: 'later' })], null,
      'Interface review: not looked at: the look failed', '界面评审：没看：评审没有成功'],
  ])('%s', async (_name, pages, pageFor, en, zh) => {
    const { rerender } = render(<PageLooks look={{ pages, page_for: pageFor }} />);
    expect(line()).toBe(`chevron_right${en}`);
    await i18n.changeLanguage('zh');
    rerender(<PageLooks look={{ pages, page_for: pageFor }} />);
    expect(line()).toBe(`chevron_right${zh}`);
  });

  it('is not there without a page', () => {
    const { container } = render(<><PageLooks look={{ pages: [] }} /><PageLooks look={null} /><PageLooks /></>);
    expect(container.innerHTML).toBe('');
  });
});

describe('what opens under it', () => {
  it('shows the picture and the findings, serious first, as text', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue({ data: new Blob(['x']) } as never);
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:a', revokeObjectURL: () => undefined }));
    render(<PageLooks look={{ pages: [page({
      serious: 2, fixed: 1, key: 'k', pictures: [{ name: 'before-0.webp', label: 'l', before: true }, { name: 'now-0.webp', label: 'l', before: false }],
      findings: [finding('FL1', { fixed: true }), finding('FL5', { severity: 'MEDIUM' }), finding('FL2', { what: '<b>x</b> [a](http://x)' })],
    })] }} />);
    expect(screen.queryByTestId('page-look-finding')).toBeNull();
    fireEvent.click(screen.getByTestId('page-look-line'));
    expect(screen.getAllByTestId('page-look-finding').map((f) => f.dataset.level)).toEqual(['serious', 'minor', 'fixed']);
    expect(screen.getAllByTestId('page-look-finding')[0].textContent).toContain('Where to look first · the three columns<b>x</b> [a](http://x)');
    await waitFor(() => expect(screen.getByTestId('page-look-picture').getAttribute('src')).toBe('blob:a'));
    expect(get).toHaveBeenCalledWith('/artifacts/look', { params: { key: 'k', name: 'now-0.webp' }, responseType: 'blob' });
    fireEvent.click(screen.getByTestId('page-look-line'));
    expect(screen.queryByTestId('page-look-finding')).toBeNull();
  });

  it('reads the page that still has something serious first', () => {
    render(<PageLooks look={{ pages: [page({ page: 'a' }), page({ page: 'b', serious: 2, fixed: 2 }), page({ page: 'c', serious: 1 })] }} />);
    fireEvent.click(screen.getByTestId('page-look-line'));
    expect(screen.getAllByTestId('page-look-page').map((p) => p.textContent?.[0])).toEqual(['c', 'a', 'b']);
  });

  it('takes the picture a Hive sent, asks for none, and does without one that is gone', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('404'));
    render(<PageLooks look={{ pages: [page({ thumb: 'QUJD', findings: [finding('FL2')] }), page({ page: 'b', key: 'k', pictures: [{ name: 'now-0.webp', label: '', before: false }] })] }} />);
    fireEvent.click(screen.getByTestId('page-look-line'));
    expect(screen.getAllByTestId('page-look-picture').map((i) => i.getAttribute('src'))).toEqual(['data:image/webp;base64,QUJD']);
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    expect(screen.getByText('Nothing found')).toBeTruthy();
  });
});

describe('on a reply', () => {
  const block = (pages: PageLook[]) => ({ type: 'turn_look', pages, page_for: null }) as ContentBlock;

  it('stands under what the turn delivered, each page once', () => {
    const view = deriveTurnView([{ type: 'text', text: 'Done.' }, block([page({ serious: 1 }), page({ page: 'b' })]),
      block([page({ serious: 1, fixed: 1 })])], false);
    expect(view.look?.pages.map((p) => [p.page, p.fixed])).toEqual([['b', 0], ['mock.html', 1]]);
    expect(view.units).toHaveLength(1);
    render(<OutputCard deliverables={[]} look={view.look} />);
    expect(screen.getByTestId('output-card').contains(screen.getByTestId('page-looks'))).toBe(true);
  });

  it('is no card of its own without a look', () => {
    const { container } = render(<OutputCard deliverables={[]} />);
    expect(container.innerHTML).toBe('');
  });
});
