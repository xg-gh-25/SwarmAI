/**
 * Fold — a row that opens what is asked for less often, in place. What is in it is made, and
 * read, only while it is open.
 *
 * @exports Fold
 */
import { useState, type ReactNode } from 'react';
import { Icon, Open, type Hue } from '../../look';

export function Fold({ title, side, icon, hue, start = false, testid, children }: {
  title: ReactNode; side?: ReactNode; icon?: string; hue?: Hue;
  /** open from the start */
  start?: boolean;
  /** its button's is `<testid>-toggle` */
  testid: string; children: () => ReactNode;
}) {
  const [open, setOpen] = useState(start);
  return (
    <Open className="br-fold" open={open} onToggle={() => setOpen(!open)} data-testid={testid} buttonTestid={`${testid}-toggle`}
      row={<>{icon && <span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span>}<span className="lk-say"><b>{title}</b>{side && <small>{side}</small>}</span></>}>
      {open && children()}
    </Open>
  );
}
