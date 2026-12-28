/**
 * PageLooks — what was seen of the pages a piece of work made, as one line under what it
 * delivered: "Interface review: looked at 3 pages, 0 serious". The same line on a reply's
 * output card, a pipeline run's card and a Hive's result (backend core/look_facts, whose
 * fields these are).
 *
 * With something to show it opens, in its place: each page with its picture and its findings,
 * the page and the findings that are serious first, one that a later look no longer had marked as fixed. A finding is a
 * model's words about a page: plain text, never a link. A page that was not looked at says why.
 *
 * The picture is the one the page was looked at with: asked of the backend that made it, or
 * inside the entry when it came from a Hive that may be gone (`thumb`). One that is no longer
 * kept is left out.
 *
 * @exports PageLooks, lookLine, PageLook, LookFacts
 */
/* eslint-disable react-refresh/only-export-components */
import { useEffect, useId, useState } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import api from '../../services/api';
import { remotePath } from '../../services/remoteSession';

export interface LookFinding {
  check: string; severity: 'HIGH' | 'MEDIUM' | string; place: string; what: string; fix: string; fixed?: boolean;
}

export interface PageLook {
  page: string;
  looked: boolean;
  /** files the entry stands for besides `page` */
  more?: number;
  reason?: string;
  serious?: number;
  fixed?: number;
  changed_since?: boolean;
  findings?: LookFinding[];
  key?: string;
  pictures?: { name: string; label: string; before: boolean }[];
  thumb?: string;
}

export interface LookFacts {
  pages: PageLook[];
  /** false: a dispatched task that did not say who its page is for; null: not a dispatched one */
  page_for?: boolean | null;
}

const sum = (pages: PageLook[], of: (p: PageLook) => number | undefined) => pages.reduce((n, p) => n + (of(p) ?? 0), 0);

/** The line's parts; `open`: serious findings that still stand. */
export function lookLine(t: TFunction, { pages, page_for }: LookFacts): { parts: string[]; open: number } {
  const looked = pages.filter((p) => p.looked);
  const serious = sum(looked, (p) => p.serious);
  const fixed = sum(looked, (p) => p.fixed);
  const parts: string[] = [];
  if (looked.length) {
    parts.push(t('pageLook.looked', { count: looked.length }), t('pageLook.serious', { count: serious }));
    if (serious) {
      parts.push(fixed === 0 ? t('pageLook.fixedNone') : fixed < serious ? t('pageLook.fixedSome', { count: fixed })
        : t(serious === 1 ? 'pageLook.fixedOne' : 'pageLook.fixedAll'));
    }
    const again = looked.filter((p) => p.changed_since).length;
    if (again) parts.push(t('pageLook.changedSince', { count: again }));
  }
  const why = new Map<string, number>();
  for (const p of pages) {
    if (!p.looked) why.set(p.reason ?? 'error', (why.get(p.reason ?? 'error') ?? 0) + 1 + (p.more ?? 0));
  }
  for (const [reason, count] of why) {
    const said = t(`pageLook.why.${reason}`, { defaultValue: t('pageLook.why.error') });
    parts.push(looked.length || why.size > 1 ? t('pageLook.notLookedSome', { count, reason: said })
      : t('pageLook.notLooked', { reason: said }));
  }
  if (page_for === false) parts.push(t('pageLook.noPageFor'));
  return { parts, open: serious - fixed };
}

function Shot({ page, sessionId }: { page: PageLook; sessionId?: string }) {
  const { t } = useTranslation();
  const inline = page.thumb ? `data:image/webp;base64,${page.thumb}` : null;
  const name = page.pictures?.find((p) => !p.before)?.name;
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (inline || !page.key || !name) return undefined;
    let made: string | null = null;
    let gone = false;
    api.get<Blob>(remotePath(sessionId, '/artifacts/look'), { params: { key: page.key, name }, responseType: 'blob' })
      .then(({ data }) => {
        if (gone || !(data instanceof Blob) || !data.size) return;
        made = URL.createObjectURL(data);
        setUrl(made);
      })
      .catch(() => undefined);          // no longer kept: the findings are read without it
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [inline, page.key, name, sessionId]);
  const src = inline ?? url;
  return src && (
    <img src={src} alt={t('pageLook.picture', { page: page.page })} data-testid="page-look-picture"
      className="w-full max-w-[360px] rounded border border-[var(--color-border)]" />
  );
}

function Finding({ f }: { f: LookFinding }) {
  const { t } = useTranslation();
  const level = f.fixed ? 'fixed' : f.severity === 'HIGH' ? 'serious' : 'minor';
  return (
    <li data-testid="page-look-finding" data-level={level} className="space-y-0.5">
      <div className="text-small text-[var(--color-text)]">
        <span className={`mr-1.5 font-semibold ${level === 'serious' ? 'text-[var(--color-status-error)]'
          : level === 'fixed' ? 'text-[var(--color-status-success)]' : 'text-[var(--color-text-muted)]'}`}>
          {t(`pageLook.level.${level}`)}
        </span>
        {t(`pageLook.check.${f.check}`, { defaultValue: f.check })}
        {f.place && <span className="text-[var(--color-text-muted)]"> · {f.place}</span>}
      </div>
      <p className="text-small text-[var(--color-text-secondary)] break-words">{f.what}</p>
      {f.fix && level !== 'fixed' && <p className="text-small text-[var(--color-text-muted)] break-words">→ {f.fix}</p>}
    </li>
  );
}

/** Serious findings of a page that still stand: such a page is read first. */
const standsOf = (p: PageLook) => (p.serious ?? 0) - (p.fixed ?? 0);
const rank = (f: LookFinding) => (f.fixed ? 2 : f.severity === 'HIGH' ? 0 : 1);

/** `sessionId`: the session of the message the line is on (a Hive's keeps its pictures there). */
export function PageLooks({ look, sessionId }: { look?: LookFacts | null; sessionId?: string }) {
  const { t } = useTranslation();
  const id = useId();
  const [open, setOpen] = useState(false);
  if (!look?.pages?.length) return null;
  const { parts, open: standing } = lookLine(t, look);
  return (
    <div data-testid="page-looks" className="text-small">
      <button type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)} data-testid="page-look-line"
        className="flex max-w-full items-start gap-1 rounded text-left text-[var(--color-text-muted)] hover:text-[var(--color-text)] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary/50">
        <span aria-hidden="true" className={`material-symbols-outlined icon-sm shrink-0 transition-transform ${open ? 'rotate-90' : ''}`}>chevron_right</span>
        <span className="min-w-0">
          {t('pageLook.title')}
          <span className={standing > 0 ? 'font-semibold text-[var(--color-text)]' : undefined}>{parts.join(' · ')}</span>
        </span>
      </button>
      {open && (
        <ul id={id} className="ml-5 mt-2 space-y-4">
          {[...look.pages].sort((a, b) => standsOf(b) - standsOf(a)).map((p, i) => (
            <li key={`${p.page}-${i}`} data-testid="page-look-page" className="space-y-2">
              <div className="font-semibold text-[var(--color-text)] break-words">
                {p.more ? t('pageLook.more', { page: p.page, count: p.more }) : p.page}
              </div>
              {p.looked && <Shot page={p} sessionId={sessionId} />}
              {!p.looked && <p className="text-[var(--color-text-secondary)]">{t('pageLook.notLooked', { reason: t(`pageLook.why.${p.reason}`, { defaultValue: t('pageLook.why.error') }) })}</p>}
              {p.looked && !p.findings?.length && <p className="text-[var(--color-text-secondary)]">{t('pageLook.clear')}</p>}
              {!!p.findings?.length && (
                <ul className="space-y-2">
                  {[...p.findings].sort((a, b) => rank(a) - rank(b)).map((f) => <Finding key={`${f.check}-${f.fixed}`} f={f} />)}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
