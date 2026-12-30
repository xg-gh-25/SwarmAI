/**
 * look — the parts the app's full pages are drawn from (docs/design/2026-12-28-page-look.md).
 * What a person can do is told by the part's shape while nothing is hovered:
 *
 *   `Act`       does something: a filled button with an icon; one `main` in a group at most
 *   `Go`        leads to another place in the app: ends in a chevron
 *   `Section`   a group's heading: its mark, name, count, and at most one `Go`
 *   `Tally`     what a total is made of, each part leading to its section; `on` given, a part
 *               chooses what is listed instead, and says whether it does
 *   `Open`      a row opened in place: a chevron that turns
 *   `DateTile`  a day as a calendar leaf; `Face`: a person, with the channel they wrote on
 *   `Tile`      what can wait: a name and a number, its list opened below
 *   `Tag`       a state in a word; never clickable
 *   `Find`      a search box
 *   `Setting`   a setting in an `lk-settings` card: name, note, its value or control
 *   `Fact`      label and value in an opened row, inside a `dl`; `Switch`: on or off
 *
 * The other shapes (lk-card, lk-focus, lk-rows, lk-row, lk-door, lk-seg) are classes of
 * ./look.css. A hue is a Bot's own number or what it says: error, soon, good; run, judge, off for
 * a run on its way.
 *
 * @exports Icon, Chevron, Act, Go, Section, Tally, Open, DateTile, Face, Tile, Tag, Find, Setting, Fact, Switch, Hue
 */
import './look.css';
import { forwardRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type Ref } from 'react';
import { initials } from '../inbox/parts';

export type Hue = number | 'error' | 'soon' | 'good' | 'run' | 'judge' | 'off';

const SIZED = { xs: 'material-symbols-outlined icon-xs', sm: 'material-symbols-outlined icon-sm', md: 'material-symbols-outlined icon-md' };
export function Icon({ n, size = 'sm' }: { n: string; size?: keyof typeof SIZED }) {
  return <span className={SIZED[size]} aria-hidden>{n}</span>;
}

/** `down`: it opens in place; else it leads somewhere. */
export function Chevron({ down }: { down?: boolean }) {
  return <span className="material-symbols-outlined icon-sm lk-chev" aria-hidden>{down ? 'expand_more' : 'chevron_right'}</span>;
}

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type'>;

/** `out`: it opens outside the app. `submit`: it sends the form it stands in. With no children it is its icon, named by `aria-label`. */
export const Act = forwardRef<HTMLButtonElement, ButtonProps & { icon?: string; main?: boolean; small?: boolean; out?: boolean; danger?: boolean; submit?: boolean }>(
  function Act({ icon, main, small, out, danger, submit, children, ...rest }, ref) {
  return (
    <button {...rest} ref={ref} type={submit ? 'submit' : 'button'} className="lk-act" data-danger={danger || undefined} data-main={main || undefined} data-small={small || undefined} data-bare={!children || undefined}>
      {icon && <Icon n={icon} size={small ? 'xs' : 'sm'} />}{children}{out && <Icon n="arrow_outward" size={small ? 'xs' : 'sm'} />}
    </button>
  );
});

export function Go({ children, down, ...rest }: ButtonProps & { down?: boolean }) {
  return <button {...rest} type="button" className="lk-go">{children}<Icon n={down ? 'expand_more' : 'chevron_right'} /></button>;
}

export function Section({ title, icon, hue, count, children }: {
  title: ReactNode; icon?: string; hue?: Hue; count?: number; children?: ReactNode;
}) {
  return (
    <div className="lk-sec" data-hue={hue}>
      {icon && <span className="lk-mark"><Icon n={icon} size="xs" /></span>}
      <h4>{title}</h4>
      {count !== undefined && <span className="lk-count">{count}</span>}
      {children}
    </div>
  );
}

export interface TallyPart { key: string; n: number; what: string; note?: string; hue: Hue; on?: boolean; onGo: () => void }
/** `lined`: all in one row, each number underlined. */
export function Tally({ parts, lined }: { parts: TallyPart[]; lined?: boolean }) {
  return (
    <div className="lk-tally" data-lined={lined || undefined} data-testid="look-tally">
      {parts.map((p) => (
        <button key={p.key} type="button" className="text-left" data-hue={p.hue} aria-pressed={p.on} onClick={p.onGo} data-testid={`look-tally-${p.key}`}>
          <b>{p.n}</b><span className="lk-tally-what">{p.what}{p.note && <small>{p.note}</small>}</span>{p.on === undefined && <Icon n="south" />}
        </button>
      ))}
    </div>
  );
}

/** A row opened in place. `row`: what it shows, `buttonRef` / `label`: its button's. */
export function Open({ open, onToggle, row, children, buttonRef, buttonTestid, title, className = '', ...rest }: {
  open: boolean; onToggle: () => void; row: ReactNode; children?: ReactNode; buttonRef?: Ref<HTMLButtonElement>;
  buttonTestid?: string; title?: string; className?: string;
} & { [data: `data-${string}`]: string | undefined }) {
  return (
    <div {...rest} className={`lk-open ${className}`} data-open={open || undefined}>
      <button ref={buttonRef} type="button" className="lk-row text-left" aria-expanded={open} onClick={onToggle} title={title} data-testid={buttonTestid}>
        {row}<Chevron down />
      </button>
      {open && <div className="lk-body">{children}</div>}
    </div>
  );
}

export function DateTile({ top, day, tone }: { top: string; day: string; tone?: 'soon' | 'late' }) {
  return <span className="lk-date" data-tone={tone}><i>{top}</i><b>{day}</b></span>;
}

const TINTS = 4;
/** The same person always has the same tint. */
export function Face({ name, small, badge }: { name: string; small?: boolean; badge?: string }) {
  let n = 0;
  for (const ch of name) n = (n * 31 + (ch.codePointAt(0) ?? 0)) % 9973;
  return (
    <span className="lk-face" data-tint={n % TINTS} data-small={small || undefined} aria-hidden>
      {initials(name)}{badge && <em><Icon n={badge} size="xs" /></em>}
    </span>
  );
}

/** `open` absent: it leads somewhere instead of opening a list below. */
export function Tile({ icon, hue, label, count, open, ...rest }: ButtonProps & {
  icon: string; hue?: Hue; label: ReactNode; count?: ReactNode; open?: boolean;
}) {
  return (
    <button {...rest} type="button" className="lk-tile text-left" aria-expanded={open}>
      <span className="lk-mark" data-hue={hue}><Icon n={icon} size="xs" /></span>
      <span className="lk-tile-what">{label}</span>{count != null && <b>{count}</b>}<Chevron down={open !== undefined} />
    </button>
  );
}

export function Tag({ icon, hue, children, ...rest }: { icon?: string; hue?: Hue; children: ReactNode; 'data-testid'?: string; role?: string }) {
  return <span {...rest} className="lk-tag" data-hue={hue}>{icon && <Icon n={icon} size="xs" />}{children}</span>;
}

/** `children`: what stands behind the words (a way to clear them). */
export function Find({ children, ref, ...props }: InputHTMLAttributes<HTMLInputElement> & { ref?: Ref<HTMLInputElement> }) {
  return <label className="lk-find"><Icon n="search" /><input {...props} ref={ref} />{children}</label>;
}

/** `below`: what the setting opens or says under it (an error, a note that it was saved). */
export function Setting({ name, note, children, below, ...rest }: {
  name: ReactNode; note?: ReactNode; children?: ReactNode; below?: ReactNode;
} & { [data: `data-${string}`]: string | undefined }) {
  return (
    <div {...rest} className="lk-set">
      <div className="lk-set-what"><b>{name}</b>{note && <small>{note}</small>}{below}</div>
      {children && <div className="lk-set-value">{children}</div>}
    </div>
  );
}

export function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return <div className="lk-fact"><dt>{label}</dt><dd>{children}</dd></div>;
}

/** Named by `aria-label` or `aria-labelledby`. */
export function Switch({ on, ...rest }: ButtonProps & { on: boolean }) {
  return <button {...rest} type="button" role="switch" aria-checked={on} className="lk-switch" />;
}
