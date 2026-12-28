/**
 * FoldersPart (Settings, Everyday) — the two folders of the person's repositories:
 * - where a Brain's repository is cloned to when a URL is given (`repos_dir`, backend
 *   core/repo_placement.py);
 * - where SwarmAI keeps its own working copies (`worktree_base`, core/worktree_base.py). A new
 *   one takes effect at the next start of SwarmAI, once the working copies in the old folder
 *   are gone, so the row says which folder is in use and, until the new one is, why not: the
 *   backend's reason, or the copies that are still there.
 * Each is a path to type in and, on the desktop, a button that chooses a folder. An empty field
 * sets the default again. The second one waits until the folder in use was read: an empty one
 * sent before that would reset it.
 */
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { isDesktop } from '../../../services/tauri';
import { worktreeBaseService, type WorktreeBaseStatus } from '../../../services/worktreeBase';
import { Act } from '../../look';
import { Part, ReadFailed, Row, SavedText, useSave } from '../kit';
import { worktreeQuery, type Config } from '../settingsData';

export default function FoldersPart({ settings: { config, put } }: { settings: Config }) {
  const { t } = useTranslation();
  const repos = useSave();
  const copies = useSave();
  const { data: status, isError, refetch } = useQuery({ ...worktreeQuery, refetchOnMount: 'always' });
  const saveCopies = async (folder: string) => {
    await worktreeBaseService.save(folder);
    await refetch();   // never rejects: the save stands, and what is in use is read at the next visit
  };
  return (
    <Part icon="folder" hue={3} title={t('ui.Settings.folders')}>
      <Row title={t('ui.Settings.reposDir')} note={t('ui.Settings.reposDirNote')} save={repos.save} testid="repos-dir">
        <Folder testid="repos-dir" label={t('ui.Settings.reposDir')} placeholder="~/SwarmAI-Repos" run={repos.run}
          value={config && (typeof config.reposDir === 'string' ? config.reposDir : '')} write={(reposDir) => put({ reposDir })} />
      </Row>
      <Row title={t('ui.Settings.copies')} save={copies.save} saved={t('ui.Settings.copiesSaved')} testid="worktree-base"
        note={<><p>{t('ui.Settings.copiesNote')}</p>{status && <InUse status={status} />}</>}>
        <Folder testid="worktree-base" label={t('ui.Settings.copies')} placeholder="~/SwarmAI" run={copies.run} value={status?.configured} write={saveCopies} />
      </Row>
      {isError && !status && <ReadFailed onRetry={() => { void refetch(); }} testid="worktree-base-failed">{t('ui.Settings.copiesFailed')}</ReadFailed>}
    </Part>
  );
}

function Folder({ value, label, placeholder, run, write, testid }: {
  value: string | undefined; label: string; placeholder: string; testid: string;
  run: (write: () => Promise<unknown>) => Promise<boolean>; write: (folder: string) => Promise<unknown>;
}) {
  const { t } = useTranslation();
  const save = (folder: string) => run(() => write(folder));
  const choose = async () => {
    let picked: string | string[] | null;
    try {
      const { open } = await import('@tauri-apps/plugin-dialog');
      picked = await open({ directory: true, multiple: false, title: label, ...(value?.startsWith('/') && { defaultPath: value }) });
    } catch (e) {
      // it did not open: why, on the row (the shell rejects with a plain text)
      void run(() => Promise.reject(e instanceof Error ? e : new Error(String(e))));
      return;
    }
    // also the one there was: what was typed before the click may have been saved meanwhile
    if (typeof picked === 'string') void save(picked);
  };
  return (
    <>
      <SavedText path testid={`${testid}-field`} label={label} placeholder={placeholder} value={value} onSave={save} />
      {isDesktop() && (
        <Act small icon="folder_open" disabled={value === undefined} onClick={() => { void choose(); }} aria-label={t('ui.Settings.folderChangeNamed', { name: label })} data-testid={`${testid}-choose`}>
          {t('ui.Settings.folderChange')}
        </Act>
      )}
    </>
  );
}

function InUse({ status }: { status: WorktreeBaseStatus }) {
  const { t } = useTranslation();
  const { active, problem, pending, effective } = status;
  return (
    <div data-testid="worktree-base-status">
      <p>{t('ui.Settings.copiesInUse', { folder: effective })}</p>
      {!active && problem && <p className="st-warn">{t('ui.Settings.copiesProblem', { reason: problem })}</p>}
      {!active && !problem && pending.length > 0 && (
        <>
          <p>{t('ui.Settings.copiesPending', { count: pending.length })}</p>
          <ul className="st-code">{pending.map((p) => <li key={p}>{p}</li>)}</ul>
        </>
      )}
      {!active && !problem && pending.length === 0 && <p>{t('ui.Settings.copiesNextStart')}</p>}
    </div>
  );
}
