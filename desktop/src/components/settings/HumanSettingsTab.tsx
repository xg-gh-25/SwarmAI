/**
 * Human settings (zh: 只有你能改): the standing decisions only the person makes, in one
 * Settings tab (design Projects/SwarmAI/2-understanding/knowledge/designs/
 * 2026-12-14-human-settings.md, part B, narrowed on 2026-12-16 to the person's decisions).
 * The list and each value come from one read, GET /human-settings
 * (services/humanSettings.ts, backend core/human_settings.py).
 *
 * The decision each row answers: "is this what I want SwarmAI to be allowed to do?". So a
 * row says the setting in plain words, its value, and a muted note when it is the default
 * or comes from the internal toolkit; nothing else. Groups are separated by space, one
 * card each (as every Settings tab); rows inside a group are not boxed. The backend lists
 * a group only while its feature is in use (Bots, Inbox, Hives), so the tab shows the
 * groups that have rows.
 *
 * Delivery: the ship grant most repositories follow is one line (the reply's
 * `rules.ship_grant`: "21 repositories: SwarmAI delivers on its own, set by your internal
 * toolkit"), its repositories behind a disclosure; only the repositories whose grant
 * differs are listed under it. Each repository keeps its switch.
 *
 * Changing a setting:
 *  - inline, through the existing write route, where this tab is the setting's one
 *    editor: per repository the ship grant (PUT /ship/grant). A refusal shows the route's
 *    own text under the row;
 *  - through a link, where a richer editor already exists: Elastic Workers, resident Hives
 *    and SSH machines (Swarm Out settings), the AWS account (its Settings tab), a Bot's
 *    pause and the Inbox channels (the Bot's settings page).
 *
 * Approvals and answers that wait on the person (Needs You) are not settings and are not
 * here. Every write is a click; nothing is written on load.
 *
 * Exports: default HumanSettingsTab
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import {
  humanSettingsService, type HumanRule, type HumanSetting, type HumanSettings,
} from '../../services/humanSettings';
import { shipService } from '../../services/ship';
import { openBot, openSettings, openSwarmOutSettings } from '../common/settingsEvents';
import { closeOpenOverlays } from '../layout/useExclusiveOverlay';
import { markAnswered } from '../ship/shipState';

const muted = 'text-[var(--color-text-muted)]';
const warn = 'text-[var(--color-status-warning)]';

function errMessage(e: unknown): string {
  return extractErrorResponse(e).message;
}

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (typeof v === 'object' && v !== null ? v as Obj : {});
const str = (v: unknown): string => (typeof v === 'string' ? v : '');

/** One setting: its name, its value, a muted note, and what changes it on the right. */
function Row({ label, value, note, action, children, testId }: {
  label: ReactNode; value?: ReactNode; note?: ReactNode; action?: ReactNode; children?: ReactNode; testId: string;
}) {
  return (
    <div data-testid={testId} className="py-1.5">
      <div className="flex items-baseline gap-3">
        <span className="text-small flex-shrink-0 w-44 min-w-0 break-words">{label}</span>
        <span className="text-small font-medium min-w-0 flex-1 break-words" data-testid={`${testId}-value`}>{value}</span>
        {action && <span className="flex-shrink-0">{action}</span>}
      </div>
      {note && <div className={`text-meta ${muted} sm:pl-[11.75rem]`}>{note}</div>}
      {children && <div className="mt-1 sm:pl-[11.75rem]">{children}</div>}
    </div>
  );
}

function LinkButton({ onClick, children, testId }: { onClick: () => void; children: ReactNode; testId: string }) {
  return (
    <button type="button" onClick={onClick} data-testid={testId}
      className="text-meta text-[var(--color-primary)] hover:underline">
      {children}
    </button>
  );
}

/** The richer editor a row links to (the row's `change.editor`). */
function openEditor(s: HumanSetting): void {
  const c = s.change;
  if (c.kind !== 'editor') return;
  if (c.editor === 'swarm-out-settings') { closeOpenOverlays(); openSwarmOutSettings(); return; }
  if (c.editor === 'aws-account') { openSettings('aws-account'); return; }
  if (c.editor === 'bot-settings') { openBot(c.bot ?? str(s.scope.id), 'settings'); }
}

// ── delivery: the grant most repositories follow, and the ones that differ ─────

type Translate = (k: string, o?: Obj) => string;

/** A grant in words: what it does, and who set it. */
function grantText(t: Translate, value: unknown, source: string): string {
  const what = value === 'auto' ? t('settings.human.grant.ruleAuto') : t('settings.human.grant.ruleOff');
  const by = source === 'toolkit' ? t('settings.human.grant.byToolkit')
    : source === 'person' ? t('settings.human.grant.byPerson') : t('settings.human.grant.byDefault');
  return `${what}, ${by}`;
}

/** One repository's grant, with its switch. */
function GrantRow({ s, reload }: { s: HumanSetting; reload: () => void }) {
  const { t } = useTranslation();
  const path = str(s.scope.path);
  const name = s.scope.name ?? path;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const auto = s.value === 'auto';
  // where it sends: while granted, what the grant recorded (a person's grant with none recorded
  // asks them to grant again); while off, what a grant would record, sent back with the grant so
  // an origin changed since is refused. An older daemon sends no ship_url and shows nothing.
  const url = s.ship_url;
  const write = async (ship: 'auto' | 'off') => {
    setBusy(true); setError(null);
    try {
      await shipService.setGrant(path, ship, ship === 'auto' ? url : undefined);
      markAnswered(path);          // Brain Hub's one-time question is answered here
      reload();
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };
  const known = typeof url === 'string' && url !== '';
  // not granted and no URL a grant would record: the daemon refuses a grant naming none, so
  // the switch cannot turn it on (an older daemon sends no ship_url: the switch works as before)
  const noUrl = !auto && url === null;
  const sends = known ? t(auto ? 'settings.human.grant.sendsTo' : 'settings.human.grant.wouldSend', { url })
    : auto && s.source === 'person' && url === null ? t('settings.human.grant.confirmUrl')
    : noUrl ? t('settings.human.grant.noUrl') : null;
  return (
    <Row testId={`human-grant-${name}`}
      label={<span><span className="font-semibold">{name}</span>
        <span className={`block text-meta font-mono truncate ${muted}`} title={path}>{path}</span>
        {sends && <span className={`block text-meta truncate ${muted}`} title={url ?? undefined}
          data-testid={`human-grant-url-${name}`}>{sends}</span>}</span>}
      value={auto ? t('settings.human.grant.auto') : t('settings.human.grant.off')}
      note={s.source === 'toolkit' ? t('settings.human.grant.fromToolkit')
        : s.is_default ? t('settings.human.isDefault') : undefined}
      action={
        <button type="button" role="switch" aria-checked={auto} aria-label={t('settings.human.grant.switch', { name })}
          className="so-switch disabled:opacity-50" disabled={busy || noUrl} data-testid={`human-grant-switch-${name}`}
          onClick={() => { void write(auto ? 'off' : 'auto'); }} />
      }>
      {error && <div role="alert" className={`text-meta ${warn}`} data-testid={`human-repo-error-${name}`}>{error}</div>}
    </Row>
  );
}

function DeliveryRows({ rows, rule, reload }: { rows: HumanSetting[]; rule?: HumanRule; reload: () => void }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const grants = rows.filter((r) => r.key === 'ship_grant');
  if (!grants.length) return <p className={`text-small ${muted}`}>{t('settings.human.noRepositories')}</p>;
  // an older daemon sends no rule: every repository is listed as before
  if (!rule) return <div>{grants.map((s) => <GrantRow key={s.id} s={s} reload={reload} />)}</div>;
  const follows = grants.filter((r) => r.follows_rule === true);
  const differ = grants.filter((r) => r.follows_rule !== true);
  return (
    <div>
      <div className="flex items-baseline gap-3 py-1.5" data-testid="human-grant-rule">
        <span className="text-small font-medium min-w-0 flex-1" data-testid="human-grant-rule-text">
          {t('settings.human.grant.rule', { count: rule.count, grant: grantText(t as Translate, rule.value, rule.source) })}
        </span>
        <LinkButton testId="human-grant-rule-toggle" onClick={() => setOpen(!open)}>
          {open ? t('settings.human.grant.hideRule') : t('settings.human.grant.showRule', { count: follows.length })}
        </LinkButton>
      </div>
      {open && (
        <div className="pl-4" data-testid="human-grant-rule-list">
          {follows.map((s) => <GrantRow key={s.id} s={s} reload={reload} />)}
        </div>
      )}
      {differ.length > 0 && (
        <div className="mt-3" data-testid="human-grant-differ">
          <div className={`text-meta ${muted} mb-1`}>{t('settings.human.grant.differ', { count: differ.length })}</div>
          {differ.map((s) => <GrantRow key={s.id} s={s} reload={reload} />)}
        </div>
      )}
    </div>
  );
}

// ── the other rows: a value, and a link to the editor that changes it ─────────

function useValueText() {
  const { t } = useTranslation();
  return (s: HumanSetting): ReactNode => {
    const v = s.value;
    switch (s.key) {
      case 'hive_elastic_standby':
      case 'bot_paused':
      case 'inbox_source':
        return v === true
          ? t(`settings.human.on.${s.key}`) : t(`settings.human.off.${s.key}`);
      case 'hive_elastic_account':
        return str(v) ? <span className="font-mono">{str(v)}</span> : t('settings.human.elastic.noAccount');
      case 'hive_fleet': {
        // the size and region of a new resident Hive (there is no count of Hives to keep)
        const o = obj(v);
        return [str(o.instance_type), str(o.region)].filter(Boolean).join(' · ') || t('settings.human.fleet.none');
      }
      case 'ssh_machine': {
        const o = obj(v);
        return [o.general_tasks ? t('settings.human.ssh.anyTask') : t('settings.human.ssh.onlyNamed'),
          o.reaches_private ? t('settings.human.ssh.private') : null].filter(Boolean).join(' · ');
      }
      case 'aws_account': {
        if (v === null) return t('settings.human.aws.none');
        const o = obj(v);
        return <span><span className="font-mono">{str(o.account_id) || '—'}</span>{str(o.region) ? ` · ${str(o.region)}` : ''}</span>;
      }
      default:
        return typeof v === 'string' ? v : JSON.stringify(v);
    }
  };
}

function rowLabel(t: Translate, s: HumanSetting): string {
  const base = t(`settings.human.row.${s.key}`, { defaultValue: s.what });
  const named = ['ssh_machine', 'bot_paused', 'inbox_source'].includes(s.key);
  return named && s.scope.name ? `${s.scope.name} · ${base}` : base;
}

function OtherRow({ s }: { s: HumanSetting }) {
  const { t } = useTranslation();
  const text = useValueText();
  const c = s.change;
  const action = c.kind === 'editor'
    ? <LinkButton testId={`human-open-${s.id}`} onClick={() => openEditor(s)}>{t(`settings.human.open.${c.editor}`)}</LinkButton>
    : undefined;
  const note = s.source === 'toolkit' ? t('settings.human.fromToolkit')
    : s.is_default ? t('settings.human.isDefault') : undefined;
  return (
    <Row testId={`human-row-${s.id}`} label={rowLabel(t as Translate, s)} value={text(s)}
      note={note} action={action} />
  );
}

// ── the tab ──────────────────────────────────────────────────────────────────

export default function HumanSettingsTab() {
  const { t } = useTranslation();
  const [data, setData] = useState<HumanSettings | null>(null);
  const [loadError, setLoadError] = useState(false);

  const reload = useCallback(() => {
    humanSettingsService.get()
      .then((d) => { setData(d); setLoadError(false); })
      .catch(() => setLoadError(true));
  }, []);
  useEffect(() => { reload(); }, [reload]);

  if (loadError && !data) {
    return <p role="alert" className={`text-small ${warn}`} data-testid="human-load-error">{t('settings.human.loadError')}</p>;
  }
  if (!data) return <p className={`text-small ${muted}`}>{t('settings.human.loading')}</p>;

  const groups = data.groups.filter((g) => data.settings.some((s) => s.group === g)
    || data.problems.some((p) => p.group === g));
  return (
    <div className="space-y-6" data-testid="human-settings">
      <p className="text-small">{t('settings.human.intro')}</p>
      {groups.map((g) => {
        const rows = data.settings.filter((s) => s.group === g);
        const problems = data.problems.filter((p) => p.group === g);
        return (
          <section key={g} data-testid={`human-group-${g}`}
            className="bg-[var(--color-card)] rounded-lg p-6 border border-[var(--color-border)]">
            <h2 className="text-lg font-semibold text-[var(--color-text)] mb-1">{t(`settings.human.group.${g}.title`)}</h2>
            <p className={`text-sm ${muted} mb-3`}>{t(`settings.human.group.${g}.description`)}</p>
            {problems.map((p) => (
              <p key={p.why} role="alert" className={`text-meta ${warn}`}>{t('settings.human.groupProblem', { why: p.why })}</p>
            ))}
            {g === 'delivery'
              ? <DeliveryRows rows={rows} rule={data.rules.ship_grant} reload={reload} />
              : <GroupRows rows={rows} />}
          </section>
        );
      })}
    </div>
  );
}

function GroupRows({ rows }: { rows: HumanSetting[] }) {
  return (
    <div>
      {rows.map((s) => <OtherRow key={s.id} s={s} />)}
    </div>
  );
}
