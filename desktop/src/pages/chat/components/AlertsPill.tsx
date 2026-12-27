/**
 * AlertsPill — the "Needs You" entry in the left-sidebar top slot.
 *
 * The first row of the left nav's shared key (index.css .nav-row, like All Chats and
 * Outputs), rendered here because ChatPage owns the count. Clicking opens the Needs You
 * page; clicking it while that page (also at the person's own list) is shown closes it.
 *
 * The badge is how many items wait on the person (GET /api/attention counts, the single
 * backend authority), in the shell's one amber; nothing waits: no badge.
 */
import { dispatchUiCommand } from '../../../utils/uiCommands';
import { useOverlay } from '../../../contexts/OverlayContext';
import { placeOf } from '../../../components/layout/navTable';
import { useTranslation } from 'react-i18next';
import { tf } from '../tf';

interface AlertsPillProps {
  /** The Need You items that wait on the person (counts.person). */
  count: number;
  /** Warm the Need You overlay's code + data on hover/focus (prefetchNav). */
  onPrefetch?: () => void;
}

export function AlertsPill({ count, onPrefetch }: AlertsPillProps) {
  const { t } = useTranslation();
  const calm = count === 0;
  const { activeOverlay, closeOverlay } = useOverlay();
  const open = placeOf(activeOverlay) === 'needs-you';

  return (
    <button
      type="button"
      onClick={() => { if (open) closeOverlay(); else dispatchUiCommand('show-needs-you'); }}
      onMouseEnter={onPrefetch}
      onFocus={onPrefetch}
      aria-pressed={open}
      aria-label={calm
        ? tf(t, 'chat.alerts.ariaCalm', 'Alerts — nothing needs you')
        : tf(t, 'chat.alerts.aria', 'Alerts — {{n}} item(s) need you', { n: count })}
      title={calm
        ? tf(t, 'chat.alerts.titleCalm', 'Nothing needs you')
        : tf(t, 'chat.alerts.title', '{{n}} item(s) need you — open Need You', { n: count })}
      data-testid="alerts-pill"
      className="nav-row"
    >
      <span className="nav-row-icon"><span className="material-symbols-outlined icon-md" aria-hidden>notifications</span></span>
      <span className="nav-row-label">{tf(t, 'chat.alerts.label', 'Needs You')}</span>
      {!calm && <span className="nav-badge" data-testid="alerts-count">{count > 99 ? '99+' : count}</span>}
    </button>
  );
}
