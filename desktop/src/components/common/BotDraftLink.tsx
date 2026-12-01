/**
 * BotDraftLink — the "Bot draft · <name> · Open to enable" card a chat answer shows after
 * the skill s_bot-builder made a draft (design docs/design/2026-12-01-bots-entry.md §4A.2).
 *
 * The answer writes it as a markdown link `[<name>](#swarm-bot=<id>)`; MarkdownRenderer
 * renders such a link as this card (`botDraftTarget` reads the id: a Bot id, nothing
 * else). It only opens Bots on that Bot when the person clicks (`openBot`): the agent
 * cannot open the Bots page itself, and the draft does nothing until the person enables
 * it there. The name is the answer's text, shown as data.
 *
 * @exports BotDraftLink, botDraftTarget, BOT_DRAFT_HREF
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { openBot } from './settingsEvents';

/** The link target a chat answer uses for the card. */
export const BOT_DRAFT_HREF = '#swarm-bot=';
// a Bot id (backend core/bots/definition _ID_RE)
const BOT_ID = /^[a-z0-9][a-z0-9-]{0,40}$/;

/** The Bot id an href names (`#swarm-bot=<id>`), or null. */
export function botDraftTarget(href: string | undefined): string | null {
  if (!href || !href.startsWith(BOT_DRAFT_HREF)) return null;
  const id = href.slice(BOT_DRAFT_HREF.length);
  return BOT_ID.test(id) ? id : null;
}

export function BotDraftLink({ id, children }: { id: string; children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <span className="inline-flex items-center gap-3 rounded-lg border border-[var(--color-border)] px-3 py-2 my-1"
      data-testid={`bot-draft-link-${id}`}>
      <span className="material-symbols-outlined icon-sm text-[var(--color-text-muted)]" aria-hidden>smart_toy</span>
      <span className="text-body">{t('ui.BotDrafts.chatCard')} · <span className="font-semibold">{children}</span></span>
      <button type="button" className="btn-sm btn-primary" onClick={() => openBot(id)}>
        {t('ui.BotDrafts.chatCardOpen')}
      </button>
    </span>
  );
}
