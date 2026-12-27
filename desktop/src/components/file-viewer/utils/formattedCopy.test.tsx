/**
 * What the send-out menu's "Copy with formatting" puts on the clipboard: the document's
 * headings, lists, tables, links and bold, and nothing that belongs to this app or to the
 * page it came from (script, class, colour, style sheet, app-only links).
 */
import { describe, expect, it } from 'vitest';
import { markdownCopy, pageCopy } from './formattedCopy';

const dom = (html: string) => new DOMParser().parseFromString(html, 'text/html').body;

describe('markdownCopy', () => {
  const source = [
    '# Plan', '', 'Read **this** at [the site](https://example.com/a?b=1) or [next door](./other.md).', '',
    '| Part | Cost |', '|---|---:|', '| Bar | 3 |', '',
    '- [x] done', '- [ ] open', '', '3. third', '', '![a chart](./chart.png)', '',
    '```js', 'const x = 1;', '```', '', '<script>alert(1)</script>', '', '[bad](javascript:alert(1))',
  ].join('\n');
  const { html, text } = markdownCopy(source);
  const body = dom(html);

  it('keeps the heading, table, link, bold, list and code', () => {
    expect(body.querySelector('h1')?.textContent).toBe('Plan');
    expect([...body.querySelectorAll('table th')].map((c) => c.textContent)).toEqual(['Part', 'Cost']);
    expect((body.querySelectorAll('table td')[1] as HTMLElement).style.textAlign).toBe('right');
    expect(body.querySelector('table')?.getAttribute('border')).toBe('1');
    expect(body.querySelector('a')?.getAttribute('href')).toBe('https://example.com/a?b=1');
    expect(body.querySelector('strong')?.textContent).toBe('this');
    expect([...body.querySelectorAll('ul > li')].map((li) => li.textContent?.trim().replace(/\s+/g, ' '))).toEqual(['☑ done', '☐ open']);
    expect(body.querySelector('ol')?.getAttribute('start')).toBe('3');
    expect(body.querySelector('pre code')?.textContent).toBe('const x = 1;\n');
  });

  it('has no script, class or app style, and only links another program can open', () => {
    expect(body.querySelector('script, style, [class], [id], [data-testid]')).toBeNull();
    expect(html).not.toMatch(/color|var\(|javascript:/);
    expect([...body.querySelectorAll('a')].map((a) => a.textContent)).toEqual(['the site']);
    expect(body.textContent).toContain('next door');
  });

  it('a picture is its description, and the plain form is the source', () => {
    expect(body.querySelector('img')).toBeNull();
    expect(body.textContent).toContain('a chart');
    expect(text).toBe(source);
  });
});

describe('pageCopy', () => {
  const page = `<!doctype html><html><head><title>T</title><style>.x{color:red}</style></head><body class="deck">
    <script>document.write('drawn')</script>
    <main class="x" style="color:#fff;background:url(https://evil.example/p.png)" onclick="steal()"><h2 class="big" style="text-align:center;font-weight:var(--w)">Results</h2>
    <p>Up <b>12%</b> &amp; more, <a href="https://example.com" class="x" onmouseover="steal()">source</a> <a href="#top">top</a></p>
    <table class="x"><tr><th>Q</th><th>Sum</th></tr><tr><td colspan="2">4</td></tr></table>
    <ol><li>one</li><li>two</li></ol>
    <button>Export</button><svg><text>axis</text></svg><iframe src="https://evil.example"></iframe>
    <img src="data:image/png;base64,AAAA" alt="dot"><img src="img/local.png" alt="a local picture">
    <img src="https://evil.example/p.png?doc=plan" width="1" height="1" alt="far"><constructor>odd</constructor>
    <pre><code>def f():
    if x:
\t\treturn 1</code></pre><pre>a = 1<br>b = 2</pre></main></body></html>`;
  const { html, text } = pageCopy(page);
  const body = dom(html);

  it('keeps the heading, table, link and bold of the body', () => {
    expect(body.querySelector('h2')?.textContent).toBe('Results');
    expect(body.querySelector('h2')?.getAttribute('style')).toBe('text-align:center');
    expect(body.querySelector('td')?.getAttribute('colspan')).toBe('2');
    expect(body.querySelector('b')?.textContent).toBe('12%');
    expect(body.querySelector('a')?.getAttribute('href')).toBe('https://example.com');
    expect(body.querySelector('img')?.getAttribute('src')).toBe('data:image/png;base64,AAAA');
    expect(body.textContent).toContain('a local picture');
  });

  it('carries no picture that a reader of the paste would fetch, and copes with any element name', () => {
    expect([...body.querySelectorAll('img')].map((i) => i.getAttribute('src'))).toEqual(['data:image/png;base64,AAAA']);
    expect(body.textContent).toContain('far');
    expect(body.textContent).toContain('odd');
  });

  it('holds no script, handler, class, colour, frame or control', () => {
    expect(html).not.toMatch(/<script|<style|class=|\son\w+=|color|url\(|var\(|<svg|<iframe|<button|drawn|steal|evil/);
    expect(body.textContent).not.toMatch(/axis|Export/);
  });

  it('the plain form reads as text: cells apart, items marked', () => {
    expect(text).toContain('Results\n\nUp 12% & more, source top');
    expect(text).toContain('Q\tSum');
    expect(text).toContain('a = 1\nb = 2');
    expect(text).toContain('def f():\n    if x:\n\t\treturn 1');
    expect(text).toMatch(/1\. one\n+2\. two/);
  });
});
