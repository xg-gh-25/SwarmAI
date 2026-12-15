/**
 * Human settings (zh: 只有你能改): every standing setting only the person may change, in
 * one Settings tab (design Projects/SwarmAI/2-understanding/knowledge/designs/
 * 2026-12-14-human-settings.md, part B). The list and each value come from one read,
 * GET /human-settings (services/humanSettings.ts, backend core/human_settings.py).
 *
 * The decision each row answers: "is this what I want SwarmAI to be allowed to do?". So a
 * row says the setting in plain words, its value, and a muted note when it is the default
 * or comes from the internal toolkit; nothing else. Groups are separated by space, one
 * card each (as every Settings tab); rows inside a group are not boxed.
 *
 * Changing a setting:
 *  - inline, through the existing write route, where this tab is now the setting's one
 *    editor: per repository the ship grant (PUT /ship/grant), the CI reader command
 *    (PUT /ship/ci-command) and, where the person's own delivery setting hides the internal
 *    toolkit's, clearing it (PUT /ship/delivery, method default), the in-place markers (PUT /settings,
 *    InplaceMarkersEditor), and per Brain its visibility to Bots (PUT
 *    /bots/brain-visibility/<brain>) and, beside it, whether SwarmAI is hidden from the
 *    repositories it binds (PUT /bots/brain-harness/<brain>, design
 *    2026-12-15-brain-publication D2). Brain Hub shows the visibility read-only with a link
 *    here. A refusal shows the route's own text under the row;
 *  - through a link, where a richer editor already exists: Elastic Workers, resident Hives
 *    and SSH machines (Swarm Out settings), the AWS account (its Settings tab), a Bot's
 *    policy and pause and the Inbox channels (the Bot's settings page);
 *  - by the person's own file edit, for a value no route sets (the internal toolkit
 *    folder, the Elastic Workers image): the row names the file and the key.
 *
 * Approvals and answers that wait on the person (Needs You) are not settings and are not
 * here. Every write is a click; nothing is written on load.
 *
 * Exports: default HumanSettingsTab
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { extractErrorResponse } from '../../services/api';
import { humanSettingsService, type HumanSetting, type HumanSettings } from '../../services/humanSettings';
import { shipService } from '../../services/ship';
import { botsService, type Harness, type Visibility } from '../../services/bots';
import { openBot, openSettings, openSwarmOutSettings } from '../common/settingsEvents';
import { closeOpenOverlays } from '../layout/useExclusiveOverlay';
import { markAnswered } from '../ship/shipState';
import { InplaceMarkersEditor } from './InplaceMarkersEditor';

const muted = 'text-[var(--color-text-muted)]';
const warn = 'text-[var(--color-status-warning)]';
const inputClass = 'flex-1 min-w-0 rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 py-0.5 text-meta font-mono';

function errMessage(e: unknown): string {
  return extractErrorResponse(e).message;
}

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => (typeof v === 'object' && v !== null ? v as Obj : {});
const str = (v: unknown): string => (typeof v === 'string' ? v : '');

/** One setting: its name, its value, a muted note, and what changes it on the right. */
function Row({ label, value, note, action, children, testId }: {
  label: string; value?: ReactNode; note?: ReactNode; action?: ReactNode; children?: ReactNode; testId: string;
}) {
  return (
    <div data-testid={testId} className="py-1.5">
      <div className="flex items-baseline gap-3">
        <span className="text-small flex-shrink-0 w-44">{label}</span>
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

// ── one repository: its grant, CI reader and delivery ──────────────────────────

function RepositoryRows({ path, rows, reload }: { path: string; rows: HumanSetting[]; reload: () => void }) {
  const { t } = useTranslation();
  const grant = rows.find((r) => r.key === 'ship_grant');
  const ci = rows.find((r) => r.key === 'ci_command');
  const delivery = rows.find((r) => r.key === 'delivery');
  const scope = (grant ?? ci ?? delivery)?.scope;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editingCi, setEditingCi] = useState(false);
  const [command, setCommand] = useState('');

  const writeGrant = async (ship: 'auto' | 'off') => {
    setBusy(true); setError(null);
    try {
      await shipService.setGrant(path, ship);
      markAnswered(path);          // Brain Hub's one-time question is answered here
      reload();
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };
  const backToToolkit = async () => {
    setBusy(true); setError(null);
    try {
      await shipService.clearDelivery(path);
      reload();
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };
  const saveCi = async () => {
    setBusy(true); setError(null);
    try {
      await shipService.setCiCommand(path, command.trim() || null);
      setEditingCi(false);
      reload();
    } catch (e) {
      setError(errMessage(e));
    } finally { setBusy(false); }
  };

  const auto = grant?.value === 'auto';
  const d = obj(delivery?.value);
  const deliveryText = d.method === 'push' ? t('settings.human.delivery.push')
    : d.method === 'command' ? t('settings.human.delivery.command') : t('settings.human.delivery.invalid');
  const name = scope?.name ?? path;
  return (
    <div className="py-2" data-testid={`human-repo-${name}`}>
      <div className="flex items-baseline gap-2">
        <span className="text-small font-semibold">{name}</span>
        <span className={`text-meta font-mono truncate ${muted}`} title={path}>{path}</span>
      </div>
      {grant && (
        <Row testId={`human-grant-${name}`} label={t('settings.human.row.ship_grant')}
          value={auto ? t('settings.human.grant.auto') : t('settings.human.grant.off')}
          note={grant.source === 'toolkit' ? t('settings.human.grant.fromToolkit')
            : grant.is_default ? t('settings.human.isDefault') : undefined}
          action={
            <button type="button" role="switch" aria-checked={auto} aria-label={t('settings.human.grant.switch', { name })}
              className="so-switch disabled:opacity-50" disabled={busy} data-testid={`human-grant-switch-${name}`}
              onClick={() => { void writeGrant(auto ? 'off' : 'auto'); }} />
          } />
      )}
      {ci && (
        <Row testId={`human-ci-${name}`} label={t('settings.human.row.ci_command')}
          value={editingCi ? undefined : (str(ci.value)
            ? <span className="font-mono">{str(ci.value)}</span> : t('settings.human.ci.githubActions'))}
          note={!editingCi && ci.is_default ? t('settings.human.isDefault') : undefined}
          action={!editingCi && (
            <LinkButton testId={`human-ci-edit-${name}`}
              onClick={() => { setCommand(str(ci.value)); setError(null); setEditingCi(true); }}>
              {t('settings.human.change')}
            </LinkButton>
          )}>
          {editingCi && (
            <div className="flex items-center gap-1.5">
              <input value={command} onChange={(e) => setCommand(e.target.value)} maxLength={1000} disabled={busy}
                placeholder={t('settings.human.ci.placeholder')} aria-label={t('settings.human.row.ci_command')}
                data-testid={`human-ci-input-${name}`} className={inputClass} />
              <button type="button" className="btn-sm btn-primary disabled:opacity-50" disabled={busy}
                onClick={() => { void saveCi(); }} data-testid={`human-ci-save-${name}`}>{t('settings.human.save')}</button>
              <button type="button" className="btn-sm btn-soft" disabled={busy}
                onClick={() => { setEditingCi(false); setError(null); }}>{t('settings.human.cancel')}</button>
            </div>
          )}
        </Row>
      )}
      {delivery && (
        <Row testId={`human-delivery-${name}`} label={t('settings.human.row.delivery')} value={deliveryText}
          action={delivery.source === 'person' && delivery.toolkit_available && (
            <LinkButton testId={`human-delivery-toolkit-${name}`} onClick={() => { if (!busy) void backToToolkit(); }}>
              {t('settings.human.delivery.useToolkit')}
            </LinkButton>
          )}
          note={d.method === 'invalid'
            ? <span className={warn}>{t('settings.human.delivery.invalidWhy', { why: str(d.why) || '—' })}</span>
            : delivery.source === 'toolkit' ? t('settings.human.delivery.fromToolkit')
            : delivery.source === 'person' && delivery.toolkit_available ? t('settings.human.delivery.person') : undefined} />
      )}
      {error && <div role="alert" className={`text-meta ${warn}`} data-testid={`human-repo-error-${name}`}>{error}</div>}
    </div>
  );
}

// ── one Brain: its visibility to Bots, and whether SwarmAI shows in its repositories ──

function BrainRow({ brain, vis, harness, reload }: {
  brain: string; vis?: HumanSetting; harness?: HumanSetting; reload: () => void;
}) {
  const { t } = useTranslation();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [harnessError, setHarnessError] = useState<string | null>(null);
  const change = async (next: Visibility) => {
    setSaving(true); setError(null);
    try {
      await botsService.setBrainVisibility(brain, next);
      reload();
    } catch (e) {
      setError(errMessage(e));
    } finally { setSaving(false); }
  };
  const hidden = harness ? str(harness.value) !== 'shown' : false;   // an unknown value reads hidden
  const changeHarness = async (next: Harness) => {
    setSaving(true); setHarnessError(null);
    try {
      await botsService.setBrainHarness(brain, next);
      reload();
    } catch (e) {
      setHarnessError(errMessage(e));
    } finally { setSaving(false); }
  };
  return (
    <Row testId={`human-visibility-${brain}`} label={brain}
      value={vis &&
        <select value={str(vis.value) || 'owner-only'} disabled={saving} aria-label={t('settings.human.visibility.label', { brain })}
          onChange={(e) => { void change(e.target.value as Visibility); }} data-testid={`human-visibility-select-${brain}`}
          className="h-7 rounded-md border border-[var(--color-border)] bg-[var(--color-input-bg)] px-2 text-small text-[var(--color-text)]">
          <option value="owner-only">{t('settings.human.visibility.ownerOnly')}</option>
          <option value="internal-ok">{t('settings.human.visibility.internalOk')}</option>
        </select>
      }
      note={vis?.is_default ? t('settings.human.isDefault') : undefined}>
      {error && <div role="alert" className={`text-meta ${warn}`} data-testid={`human-visibility-error-${brain}`}>{error}</div>}
      {harness && (
        <div className="flex items-center gap-2" data-testid={`human-harness-${brain}`}>
          <button type="button" role="switch" aria-checked={hidden}
            aria-label={t('settings.human.harness.switch', { brain })}
            className="so-switch disabled:opacity-50" disabled={saving} data-testid={`human-harness-switch-${brain}`}
            onClick={() => { void changeHarness(hidden ? 'shown' : 'hidden'); }} />
          <span className="text-small">{t('settings.human.harness.hide')}</span>
        </div>
      )}
      {harnessError && <div role="alert" className={`text-meta ${warn}`} data-testid={`human-harness-error-${brain}`}>{harnessError}</div>}
    </Row>
  );
}

// ── the other rows: a value, and a link or the file that sets it ─────────────

function useValueText() {
  const { t } = useTranslation();
  return (s: HumanSetting): ReactNode => {
    const v = s.value;
    switch (s.key) {
      case 'internal_toolkit_dir': {
        const o = obj(v);
        return <span><span className="font-mono">{str(o.path)}</span>{' · '}
          {o.installed ? t('settings.human.toolkit.installed') : t('settings.human.toolkit.notInstalled')}</span>;
      }
      case 'toolkit_profiles': {
        const list = Array.isArray(v) ? v.map(obj) : [];
        if (!list.length) return t('settings.human.toolkit.noProfiles');
        return (
          <ul className="space-y-0.5">
            {list.map((p) => (
              <li key={str(p.name)}>
                <span className="font-mono">{(Array.isArray(p.hosts) ? p.hosts : []).join(', ')}</span>
                <span className={muted}>{' · '}{[
                  p.delivers ? t('settings.human.toolkit.delivers') : t('settings.human.toolkit.noDelivery'),
                  Array.isArray(p.inplace_markers) && p.inplace_markers.length
                    ? t('settings.human.toolkit.inPlace') : null,
                ].filter(Boolean).join(' · ')}</span>
              </li>
            ))}
          </ul>
        );
      }
      case 'hive_elastic_standby':
      case 'bot_paused':
      case 'inbox_source':
        return v === true
          ? t(`settings.human.on.${s.key}`) : t(`settings.human.off.${s.key}`);
      case 'hive_elastic_account':
        return str(v) ? <span className="font-mono">{str(v)}</span> : t('settings.human.elastic.noAccount');
      case 'hive_agentcore_image':
        return str(v) ? <span className="font-mono">{str(v)}</span> : t('settings.human.elastic.releasedImage');
      case 'hive_fleet': {
        const o = obj(v);
        return typeof o.desired_count === 'number'
          ? t('settings.human.fleet.count', { count: o.desired_count })
          : t('settings.human.fleet.none');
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
      case 'bot_policy': {
        if (v === null) return t('settings.human.bot.noPolicy');
        const auto = Array.isArray(obj(v).automatic) ? (obj(v).automatic as unknown[]).map(String) : [];
        return auto.length
          ? <span>{t('settings.human.bot.automatic')}{' '}<span className="font-mono">{auto.join(', ')}</span></span>
          : t('settings.human.bot.nothingAutomatic');
      }
      default:
        return typeof v === 'string' ? v : JSON.stringify(v);
    }
  };
}

function rowLabel(t: (k: string, o?: Obj) => string, s: HumanSetting): string {
  const base = t(`settings.human.row.${s.key}`, { defaultValue: s.what });
  const named = ['ssh_machine', 'bot_policy', 'bot_paused', 'inbox_source'].includes(s.key);
  return named && s.scope.name ? `${s.scope.name} · ${base}` : base;
}

function OtherRow({ s }: { s: HumanSetting }) {
  const { t } = useTranslation();
  const text = useValueText();
  const c = s.change;
  const action = c.kind === 'editor'
    ? <LinkButton testId={`human-open-${s.id}`} onClick={() => openEditor(s)}>{t(`settings.human.open.${c.editor}`)}</LinkButton>
    : undefined;
  const note = c.kind === 'file'
    ? (s.key === 'toolkit_profiles' ? t('settings.human.toolkit.filesNote', { file: c.file })
      : t('settings.human.fileNote', { key: c.key, file: c.file }))
    : s.source === 'toolkit' ? t('settings.human.fromToolkit')
    : s.is_default ? t('settings.human.isDefault') : undefined;
  return (
    <Row testId={`human-row-${s.id}`} label={rowLabel(t as (k: string, o?: Obj) => string, s)} value={text(s)}
      note={note} action={action}>
      {s.problem && <div role="alert" className={`text-meta ${warn}`}>{s.problem}</div>}
    </Row>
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
            <GroupRows group={g} rows={rows} reload={reload} />
          </section>
        );
      })}
    </div>
  );
}

function GroupRows({ group, rows, reload }: { group: string; rows: HumanSetting[]; reload: () => void }) {
  const { t } = useTranslation();
  if (group === 'delivery') {
    const paths = [...new Set(rows.map((r) => str(r.scope.path)).filter(Boolean))];
    if (!paths.length) return <p className={`text-small ${muted}`}>{t('settings.human.noRepositories')}</p>;
    return (
      <div className="space-y-2">
        {paths.map((p) => <RepositoryRows key={p} path={p} rows={rows.filter((r) => r.scope.path === p)} reload={reload} />)}
      </div>
    );
  }
  const perBrain = new Set(['brain_visibility', 'brain_harness']);
  const brainRows = rows.filter((r) => perBrain.has(r.key));
  const brains = [...new Set(brainRows.map((r) => str(r.scope.id) || str(r.scope.name)))].filter(Boolean);
  const of = (brain: string, key: string) =>
    brainRows.find((r) => r.key === key && (str(r.scope.id) || str(r.scope.name)) === brain);
  return (
    <div>
      {rows.filter((r) => !perBrain.has(r.key)).map((s) => (
        s.key === 'worktree_inplace_markers' ? (
          <Row key={s.id} testId={`human-row-${s.id}`} label={t('settings.human.row.worktree_inplace_markers')}
            note={t('settings.human.markers.note')}>
            <InplaceMarkersEditor initial={s.value} onSaved={reload} />
          </Row>
        ) : <OtherRow key={s.id} s={s} />
      ))}
      {brains.length > 0 && (
        <div className="mt-3" data-testid="human-visibility">
          <div className="text-small font-semibold">{t('settings.human.brains.title')}</div>
          <div className={`text-meta ${muted}`}>{t('settings.human.visibility.description')}</div>
          <div className={`text-meta ${muted} mb-1`}>{t('settings.human.harness.description')}</div>
          {brains.map((b) => (
            <BrainRow key={b} brain={b} vis={of(b, 'brain_visibility')} harness={of(b, 'brain_harness')} reload={reload} />
          ))}
        </div>
      )}
    </div>
  );
}
