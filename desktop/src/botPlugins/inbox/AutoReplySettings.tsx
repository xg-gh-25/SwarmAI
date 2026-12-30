/**
 * AutoReplySettings — whether the Inbox Bot may answer by itself, and what the person adds to its
 * rules (docs/design/2026-12-28-inbox-auto-reply.md). Off, Trial or On; who the leader rule holds
 * back now, looked up in the company's directory where there is one; the people the person is
 * always asked about; the assistants that write from a colleague's account; what colleagues may be
 * answered from; the sign under a reply.
 *
 * Each change is saved at once, one after the other. One the backend refuses is said under the
 * setting it is about, and nothing changed.
 *
 * @exports AutoReplySettings
 */
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { invalidateOverlay } from '../../components/layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../components/layout/OverlayState';
import { inboxAutoService, type AutoMode, type AutoSettings } from './auto';
import { brainsWithPinnedQuery } from '../../services/ddd';
import { isApiError } from '../../services/api';
import { MenuButton, relTime } from '../../components/inbox/parts';
import { Act, Section, Setting, Switch, Tag } from '../../components/look';
import { reasonOf } from '../../components/bots/kit';
import { useAuto } from './AutoReply';
import { autoQuery, heldBackQuery } from './queries';
import './inbox.css';

const FIELD = 'w-56 rounded-md border border-dashed border-[var(--color-border)] bg-transparent px-2 py-px text-small';
const MODES: AutoMode[] = ['off', 'trial', 'on'];
type Changes = Parameters<typeof inboxAutoService.save>[0];
type Field = keyof Changes;

/** The code of a refusal (`{detail: {code}}`), "" when it gives none. */
const refusalOf = (e: unknown) => {
  const body = isApiError(e) ? e.response.data as { detail?: { code?: string } } | undefined : undefined;
  return body?.detail?.code ?? '';
};

export function AutoReplySettings() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const auto = useAuto();
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<{ field: Field; text: string } | null>(null);
  if (auto.isPending) return <OverlayLoading />;
  if (!auto.data) return <OverlayError compact message={t('ui.AutoReply.loadError')} onRetry={() => { void auto.refetch(); }} />;
  const { settings: s, marks, has_directory: directory, mode_now: holds, outside } = auto.data;

  const save = async (field: Field, changes: Changes): Promise<boolean> => {
    setBusy(true);
    setRefused(null);
    try {
      qc.setQueryData(autoQuery().queryKey, await inboxAutoService.save(changes));
      return true;
    } catch (e) {
      setRefused({ field, text: t(`ui.AutoReply.refused_${refusalOf(e)}`, { defaultValue: `${t('ui.InboxOverlay.actionError')} ${reasonOf(e)}`.trim() }) });
      return false;
    } finally {
      await invalidateOverlay(qc, 'messages');
      setBusy(false);
    }
  };
  const said = (field: Field) => refused?.field === field && <p className="bt-note" data-tone="error" role="alert" data-testid="auto-refused">{refused.text}</p>;
  const names = (field: 'ask_for' | 'only_for' | 'files', placeholder: string) => (
    <NameList names={s[field]} busy={busy} placeholder={placeholder} testid={`auto-${field}`} onSave={(next) => save(field, { [field]: next })} />);
  const mode = (to: AutoMode) => { if (to !== s.mode) void save('mode', { mode: to }); };
  const judged = marks.right + marks.wrong > 0;

  return (
    <section className="bt-part" data-testid="auto-reply-settings">
      <Section title={t('ui.AutoReply.title')} icon="smart_toy" hue="good" />
      <p className="bt-note">{t('ui.AutoReply.intro')}</p>
      <div className="lk-card lk-settings mt-2">
        <Setting name={t('ui.AutoReply.mode')} note={t(`ui.AutoReply.modeNote_${s.mode}`)} below={<>
          {judged && <p className="bt-note" data-testid="auto-marks">{t('ui.AutoReply.marks', marks)}</p>}
          {s.mode !== 'off' && holds === 'off' && <p className="bt-note" data-tone="error">{t('ui.AutoReply.heldOff')}</p>}
          {outside && <p className="bt-note" data-tone="error" role="alert" data-testid="auto-outside">{t(`ui.AutoReply.outside_${outside}`)}</p>}
          {said('mode')}</>}>
          <div className="lk-seg" role="group" aria-label={t('ui.AutoReply.mode')}>
            {MODES.map((m) => (
              <button key={m} type="button" aria-pressed={s.mode === m} disabled={busy} onClick={() => mode(m)} data-testid={`auto-mode-${m}`}>
                {t(`ui.AutoReply.mode_${m}`)}</button>
            ))}
          </div>
        </Setting>
        <Setting name={t('ui.AutoReply.leaders')} note={t(directory ? 'ui.AutoReply.leadersNote' : 'ui.AutoReply.noDirectoryNote')}
          below={directory && <HeldBack />} />
        <Setting name={t('ui.AutoReply.askFor')} note={t('ui.AutoReply.askForNote')} below={<>{names('ask_for', t('ui.AutoReply.addUser'))}{said('ask_for')}</>} />
        <Setting name={t('ui.AutoReply.onlyFor')} note={t(directory ? 'ui.AutoReply.onlyForNote' : 'ui.AutoReply.onlyForNeeded')}
          below={<>{s.only_some && names('only_for', t('ui.AutoReply.addUser'))}{said('only_some')}{said('only_for')}</>}>
          <Switch on={s.only_some} disabled={busy} aria-label={t('ui.AutoReply.onlyFor')} data-testid="auto-only-some"
            onClick={() => { void save('only_some', { only_some: !s.only_some }); }} />
        </Setting>
        <Setting name={t('ui.AutoReply.assistants')} note={t('ui.AutoReply.assistantsNote')}
          below={<><Assistants of={s.assistants} busy={busy} onSave={(next) => save('assistants', { assistants: next })} />{said('assistants')}</>} />
        <Setting name={t('ui.AutoReply.answerFrom')} note={t('ui.AutoReply.answerFromNote')} below={<>
          <Brains of={s.brains} busy={busy} onSave={(next) => { void save('brains', { brains: next }); }} />{said('brains')}
          {names('files', t('ui.AutoReply.addFile'))}{said('files')}</>} />
        <Setting name={t('ui.AutoReply.sign')} note={t('ui.AutoReply.signNote')} below={said('sign')}>
          <Switch on={s.sign} disabled={busy} aria-label={t('ui.AutoReply.sign')} data-testid="auto-sign" onClick={() => { void save('sign', { sign: !s.sign }); }} />
        </Setting>
      </div>
    </section>
  );
}

/** Who gets only a draft now, and since when that is known. */
function HeldBack() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const held = useQuery(heldBackQuery());
  const [busy, setBusy] = useState(false);
  const again = async () => {
    setBusy(true);
    try { qc.setQueryData(heldBackQuery().queryKey, await inboxAutoService.heldBack(true)); }
    catch { await held.refetch(); }
    finally { setBusy(false); }
  };
  const got = held.data;
  return (
    <div className="mt-2 flex flex-col gap-2" data-testid="auto-held-back">
      {got && !got.problem && (
        <div className="flex flex-wrap items-center gap-2">
          {got.people.map((p) => (
            <Tag key={p.name}>{p.name} · {p.rule !== 'chain' ? t(`ui.AutoReply.rule_${p.rule}`) : t(`ui.AutoReply.rule_chain_${p.height > 2 ? 'up' : p.height}`)}</Tag>
          ))}
        </div>
      )}
      <div className="bt-beside">
        <span className="bt-note" data-tone={held.isError || got?.problem ? 'error' : undefined}>
          {held.isPending || busy ? t('ui.AutoReply.lookingUp') : held.isError ? t('ui.AutoReply.problem_directory_silent')
            : got?.problem ? t(`ui.AutoReply.problem_${got.problem}`) : t('ui.AutoReply.lookedUp', { when: relTime(got?.at, t) })}</span>
        <Act small icon="refresh" disabled={busy || held.isPending} onClick={() => { void again(); }} data-testid="auto-look-again">{t('ui.AutoReply.lookAgain')}</Act>
      </div>
    </div>
  );
}

/** A name with its way out; the lists below are made of these. */
function Name({ children, busy, onRemove, label }: { children: ReactNode; busy: boolean; onRemove: () => void; label: string }) {
  const { t } = useTranslation();
  return (
    <Tag>{children}
      <button type="button" className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]" disabled={busy}
        aria-label={t('ui.BotSettings.removeName', { name: label })} onClick={onRemove}>×</button>
    </Tag>
  );
}

function NameList({ names, busy, placeholder, testid, onSave }: {
  names: string[]; busy: boolean; placeholder: string; testid: string; onSave: (next: string[]) => Promise<boolean>;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState('');
  const add = async () => {
    const more = text.split(/[,，\n]/).map((x) => x.trim()).filter((x) => x && !names.includes(x));
    if (more.length && await onSave([...names, ...more])) setText('');
  };
  return (
    <form className="mt-2 flex flex-wrap items-center gap-2" data-testid={testid} onSubmit={(e) => { e.preventDefault(); void add(); }}>
      {names.map((n) => <Name key={n} label={n} busy={busy} onRemove={() => { void onSave(names.filter((x) => x !== n)); }}>{n}</Name>)}
      <input className={FIELD} value={text} onChange={(e) => setText(e.target.value)} aria-label={placeholder} placeholder={placeholder} data-testid={`${testid}-add`} />
      {text.trim() && <Act small submit icon="add" disabled={busy}>{t('ui.BotSettings.add')}</Act>}
    </form>
  );
}

function Assistants({ of, busy, onSave }: { of: AutoSettings['assistants']; busy: boolean; onSave: (next: AutoSettings['assistants']) => Promise<boolean> }) {
  const { t } = useTranslation();
  const [account, setAccount] = useState('');
  const [name, setName] = useState('');
  const add = async () => {
    if (account.trim() && name.trim() && await onSave([...of, { account: account.trim(), name: name.trim() }])) { setAccount(''); setName(''); }
  };
  return (
    <form className="mt-2 flex flex-wrap items-center gap-2" data-testid="auto-assistants" onSubmit={(e) => { e.preventDefault(); void add(); }}>
      {of.map((a, i) => (
        <Name key={`${a.account}/${a.name}`} label={a.name} busy={busy} onRemove={() => { void onSave(of.filter((_, n) => n !== i)); }}>
          {t('ui.AutoReply.assistantOf', { name: a.name, account: a.account })}</Name>
      ))}
      <input className={FIELD} value={name} onChange={(e) => setName(e.target.value)} aria-label={t('ui.AutoReply.assistantName')} placeholder={t('ui.AutoReply.assistantName')} data-testid="auto-assistant-name" />
      <input className={FIELD} value={account} onChange={(e) => setAccount(e.target.value)} aria-label={t('ui.AutoReply.assistantAccount')} placeholder={t('ui.AutoReply.assistantAccount')} data-testid="auto-assistant-account" />
      {account.trim() && name.trim() && <Act small submit icon="add" disabled={busy}>{t('ui.BotSettings.add')}</Act>}
    </form>
  );
}

/** The Brains opened for answers, and the ones that can be. */
function Brains({ of, busy, onSave }: { of: string[]; busy: boolean; onSave: (next: string[]) => void }) {
  const { t } = useTranslation();
  const all = useQuery(brainsWithPinnedQuery());
  const more = (all.data?.brains ?? []).map((b) => b.name).filter((n) => !of.includes(n));
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2" data-testid="auto-brains">
      {of.map((n) => <Name key={n} label={n} busy={busy} onRemove={() => onSave(of.filter((x) => x !== n))}>{n}</Name>)}
      {more.length > 0 && <MenuButton label={t('ui.AutoReply.brain')} testid="auto-brain-add" disabled={busy}
        items={more.map((n) => ({ key: n, testid: `auto-brain-${n}`, label: n, onSelect: () => onSave([...of, n]) }))} />}
    </div>
  );
}
