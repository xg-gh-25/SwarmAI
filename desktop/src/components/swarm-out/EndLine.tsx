/**
 * How a run's session ended (its recorded ``end``) and, for an unsettled run that is not
 * running, what still keeps it from settling (``settle.why_not``), each its own line under a
 * finished row; nothing when neither is known. ``testId`` prefixes the lines' test ids.
 *
 * @exports EndLine
 */
import { useTranslation } from 'react-i18next';
import type { SwarmOutRun } from '../../services/swarmOut';
import { endWord, whyNotLine } from './stage';
import { TONE_VAR } from './tone';

export function EndLine({ r, testId, className = '' }: { r: SwarmOutRun; testId: string; className?: string }) {
  const { t } = useTranslation();
  const end = endWord(t, r);
  const held = whyNotLine(t, r);
  if (!end && !held) return null;
  return (
    <div className={`text-small text-[var(--color-text-muted)] ${className}`}>
      {end && <div className="truncate" data-testid={`${testId}-end`} data-reason={r.end?.reason}>{end}</div>}
      {held && <div className="truncate" style={{ color: TONE_VAR.attention }} data-testid={`${testId}-why-not`}>{held}</div>}
    </div>
  );
}
