/**
 * HourlyBackup, GetBack, GoBack (Settings, This app): what is said about the backups of the files
 * and the databases; that a file is got back in three steps, saying first what stays beside it,
 * with nothing written before the last click; and that chats and ToDos go back at the next start. Answers in the shape of backend core/store_restore.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import HourlyBackup from '../app/HourlyBackup';
import { ApiError } from '../../../services/api';
import type { BackupEntry, DatabaseBackup, GoingBack, StoreBackup } from '../../../services/storeBackup';
import { show } from './harness';

const m = vi.hoisted(() => ({ overview: vi.fn(), files: vi.fn(), restore: vi.fn(), goBack: vi.fn(), stay: vi.fn() }));
vi.mock('../../../services/storeBackup', async (real) => ({ ...(await real<object>()), storeBackupService: m }));

const at = (day: number, hour: number) => new Date(2026, 11, day, hour).toISOString();
const SNAPS = [{ name: 's3', at: at(28, 10) }, { name: 's2', at: at(28, 9) }, { name: 's1', at: at(20, 23) }];
const db = (store: DatabaseBackup['store'], over: Partial<DatabaseBackup> = {}): DatabaseBackup => ({
  store, last_error: null, last_at: at(28, 8), count: 2, oldest_at: at(2, 8),
  copies: [{ name: `${store}-2`, at: at(28, 8), why: '', bytes: 9 }, { name: `${store}-1`, at: at(2, 8), why: 'a change', bytes: 9 }], ...over });
const NO_DB = { last_at: null, oldest_at: null, count: 0, copies: [] };
const kept = (over: Partial<StoreBackup> = {}): StoreBackup => ({ enabled: true, last_at: SNAPS[0].at, last_error: null, count: 3, oldest_at: SNAPS[2].at, path: '/data/backups', snapshots: SNAPS,
  databases: [db('data.db'), db('ingestion.db')], used_bytes: 4 * 1024 ** 3, not_covered: [{ path: 'Knowledge/Pollinate', media: true }, { path: 'Outputs', media: false }], going_back: null, ...over });
const e = (path: string, kind: BackupEntry['kind'], exists = true): BackupEntry => ({ name: path.split('/').pop()!, path, kind, size: kind === 'file' ? 10 : null, exists });
const folder = (path: string, entries: BackupEntry[], total = entries.length) => ({ snapshot: 's2', path, entries, total, cut: total > entries.length });
const click = async (id: string) => fireEvent.click(await screen.findByTestId(id));
const refusal = (code: string) => new ApiError({ code: 'x', message: 'english', data: { detail: { code, message: 'english' } } }, 409);
const toFile = async () => { await click('hourly-backup-open'); await click('backup-s2'); await click('backup-enter-.context'); await click('backup-choose-.context/MEMORY.md'); };

beforeEach(() => {
  for (const f of Object.values(m)) f.mockReset();
  m.overview.mockResolvedValue(kept());
  m.files.mockImplementation(async (_s: string, path: string) => (!path ? folder('', [e('.context', 'folder'), { ...e('Knowledge/Library', 'folder'), name: 'Knowledge/Library' }])
    : path === '.context' ? folder(path, [e('.context/MEMORY.md', 'file'), e('.context/OLD.md', 'file', false)], 900) : folder(path, [])));
  m.restore.mockResolvedValue({ snapshot: 's2', restored: '.context/MEMORY.md', kept_as: ['.context/MEMORY.md.before-restore-20261228T100000Z'] });
});

describe('what is said about them', () => {
  const says = async (over: Partial<StoreBackup>) => { m.overview.mockResolvedValue(kept(over)); show(<HourlyBackup />); return (await screen.findByTestId('hourly-backup-kept')).textContent; };
  const none = { last_at: null, oldest_at: null, count: 0, snapshots: [], databases: [db('data.db', NO_DB), db('ingestion.db', NO_DB)] };

  it('of the files and of each database: how often, the last one, how many, since when', async () => {
    expect(await says({})).toMatch(/Every hour · last one .*, 3 kept, since .*20/);
    expect(screen.getByTestId('kept-data.db').textContent).toMatch(/^Every day · last one .*, 2 kept, since .*2$/);
    expect(screen.getByTestId('kept-ingestion.db')).toBeTruthy();
  });
  it('how much disk they take, and what is in none of them', async () => {
    await says({});
    expect(screen.getByTestId('kept-disk').textContent).toBe('4 GB for all backups');
    const not = screen.getByTestId('kept-not').textContent;
    expect(not).toContain('Decks and videos it made: Knowledge/Pollinate');
    expect(not).toContain('config.json, secrets.json');
    expect(not).toContain('Other folders: Outputs');
  });
  it('no size before it was measured', async () => { await says({ used_bytes: null }); expect(screen.queryByTestId('kept-disk')).toBeNull(); });
  it('a database whose last copy failed: said, with the older ones kept', async () => {
    const text = await says({ databases: [db('data.db', { last_error: 'low_disk' }), db('ingestion.db')] });
    expect(text).toContain('this disk is nearly full. The older ones are kept.');
  });
  it('none yet, and nothing to get back', async () => {
    expect(await says(none)).toContain('none yet');
    expect(screen.queryByTestId('hourly-backup-open')).toBeNull();
    expect(screen.queryByTestId('hourly-backup-chats')).toBeNull();
  });
  it('this SwarmAI makes none', async () => { 
    expect(await says({ ...none, enabled: false })).not.toContain('Every hour');
    expect(screen.getByTestId('hourly-backup').textContent).toContain('This SwarmAI makes none now.');
  });
  it('the last run failed', async () => { expect(await says({ last_error: 'low_disk' })).toContain('this disk is nearly full'); });
  it.each([['one that failed', { last_error: 'failed' }, 'error'], ['a database that failed', { databases: [db('data.db', { last_error: 'failed' })] }, 'error'],
    ['chats not copied yet', { databases: [db('data.db', NO_DB)] }, 'soon'], ['none made', { ...none, enabled: false }, 'soon'], ['none yet', none, 'soon'], ['all well', {}, 'good']] as const)(
    'the card is tinted by how it is: %s', async (_what, over, hue) => {
      await says(over as Partial<StoreBackup>);
      expect(screen.getByTestId('hourly-backup').dataset.hue).toBe(hue);
      // only when all of it is there is it said to be backed up
      expect(!!screen.queryByText('Your chats, ToDos and files are backed up')).toBe(hue === 'good');
    });
  it('cannot be read: said, and tried again', async () => {
    m.overview.mockRejectedValueOnce(new Error('down'));
    show(<HourlyBackup />);
    await screen.findByTestId('hourly-backup-failed');
    expect(screen.getByTestId('hourly-backup').dataset.hue).toBe('error');
    await click('hourly-backup-failed-retry');
    expect(await screen.findByTestId('hourly-backup-kept')).toBeTruthy();
  });
});

describe('getting one back', () => {
  it('when, by day; what, by folder, with what is gone marked and a cut list said; then what stays beside it', async () => {
    show(<HourlyBackup />);
    await click('hourly-backup-open');
    expect(screen.getAllByRole('group').map((d) => d.querySelectorAll('button').length)).toEqual([2, 1]);
    await click('backup-s2');
    await waitFor(() => expect(m.files).toHaveBeenCalledWith('s2', ''));
    // a store as a whole is only opened
    await screen.findByTestId('backup-enter-.context');
    expect(screen.queryByTestId('backup-choose-.context')).toBeNull();
    await click('backup-enter-.context');
    expect((await screen.findByTestId('backup-files')).textContent).toContain('OLD.mdgone now');
    expect(screen.getByTestId('backup-files-cut').textContent).toBe('2 of 900 are shown.');
    await click('backup-choose-.context/MEMORY.md');
    expect(screen.getByTestId('backup-confirm').textContent).toContain('MEMORY.md.before-restore-');
    expect(m.restore).not.toHaveBeenCalled();
    await click('backup-go');
    const done = await screen.findByTestId('backup-done');
    expect(m.restore.mock.calls).toEqual([['s2', '.context/MEMORY.md']]);
    expect(done.textContent).toContain('.context/MEMORY.md.before-restore-20261228T100000Z');
    await waitFor(() => expect(document.activeElement?.textContent).toBe('It is back'));
  });

  it('one that is gone: nothing stays beside it, and that is said', async () => {
    show(<HourlyBackup />);
    await click('hourly-backup-open'); await click('backup-s2'); await click('backup-enter-.context'); await click('backup-choose-.context/OLD.md');
    expect(screen.getByTestId('backup-confirm').textContent).toContain('There nowNothing');
  });

  it('refused: says what to do in the page\'s own words, and can be left', async () => {
    m.restore.mockRejectedValue(refusal('in_the_way'));
    show(<HourlyBackup />);
    await toFile();
    await click('backup-go');
    expect((await screen.findByTestId('backup-refused')).textContent).toContain('Move that away first');
    await click('backup-cancel');
    expect(await screen.findByTestId('backup-files')).toBeTruthy();
  });

  it('a folder that cannot be listed says why and is read again', async () => {
    m.files.mockRejectedValueOnce(refusal('no_backup'));
    show(<HourlyBackup />);
    await click('hourly-backup-open');
    await click('backup-s2');
    expect((await screen.findByTestId('backup-files-failed')).textContent).toContain('This backup is not there any more');
    await click('backup-files-failed-retry');
    expect(await screen.findByTestId('backup-files')).toBeTruthy();
  });

  it('Escape closes it, and the button that opened it has the focus', async () => {
    show(<HourlyBackup />);
    await click('hourly-backup-open');
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByTestId('get-back')).toBeNull());
    expect(document.activeElement).toBe(screen.getByTestId('hourly-backup-open'));
  });

  it('while a file is on its way back it stays open, and says how it ended', async () => {
    let done = (_v: unknown) => {};
    m.restore.mockReturnValue(new Promise((r) => { done = r; }));
    show(<HourlyBackup />);
    await toFile();
    screen.getByTestId('backup-go').focus();
    await click('backup-go');
    // the button pressed is disabled now: the keyboard went to what is open, not to the page
    expect(screen.getByTestId('get-back').parentElement).toBe(document.activeElement);
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect((screen.getByTestId('hourly-backup-open') as HTMLButtonElement).disabled).toBe(true);
    done({ snapshot: 's2', restored: '.context/MEMORY.md', kept_as: [] });
    expect(await screen.findByTestId('backup-done')).toBeTruthy();
  });

  it('afterwards the folder is read again: what came back is not called gone', async () => {
    show(<HourlyBackup />);
    await toFile();
    const before = m.files.mock.calls.filter(([, path]) => path === '.context').length;
    await click('backup-go');
    await click('backup-more');
    await screen.findByTestId('backup-choose-.context/MEMORY.md');
    expect(m.files.mock.calls.filter(([, path]) => path === '.context').length).toBe(before + 1);
  });
});

describe('going back to the chats and ToDos of a day', () => {
  const going = (over: Partial<GoingBack> = {}): GoingBack => ({ store: 'data.db', copy: 'data.db-1', at: at(2, 8), state: 'preparing', code: null, ...over });

  it('which, when, what happens to what is there now; then it is got ready, and waits for a restart', async () => {
    m.goBack.mockResolvedValue(going());
    show(<HourlyBackup />);
    await click('hourly-backup-chats');
    await click('go-back-data.db');
    await click('backup-data.db-1');
    const ask = await screen.findByTestId('go-back-confirm');
    expect(ask.textContent).toContain('set aside, not deleted');
    expect(ask.textContent).toContain('restart');
    expect(m.goBack).not.toHaveBeenCalled();
    m.overview.mockResolvedValue(kept({ going_back: going() }));
    await click('go-back-go');
    expect(m.goBack.mock.calls).toEqual([['data.db', 'data.db-1']]);
    expect((await screen.findByTestId('going-back')).textContent).toContain('being got ready');
    // one at a time; a file can still be got back
    expect(screen.queryByTestId('hourly-backup-chats')).toBeNull();
    expect(screen.getByTestId('hourly-backup-open')).toBeTruthy();
    m.overview.mockResolvedValue(kept({ going_back: going({ state: 'waiting' }) }));
    await waitFor(() => expect(screen.getByTestId('going-back').dataset.state).toBe('waiting'), { timeout: 4000 });
  });

  it('what was learned is the other choice', async () => {
    show(<HourlyBackup />);
    await click('hourly-backup-chats');
    await click('go-back-ingestion.db');
    expect(await screen.findByTestId('backup-ingestion.db-1')).toBeTruthy();
    expect(screen.queryByTestId('backup-data.db-1')).toBeNull();
  });

  it('the choice is taken back', async () => {
    m.overview.mockResolvedValue(kept({ going_back: going({ state: 'waiting' }) }));
    m.stay.mockImplementation(async () => { m.overview.mockResolvedValue(kept()); });
    show(<HourlyBackup />);
    await click('going-back-stay');
    expect(m.stay).toHaveBeenCalledWith('data.db');
    await waitFor(() => expect(screen.queryByTestId('going-back')).toBeNull());
  });

  it.each(['no_space', 'failed', 'not_placed'] as const)('that it failed is said, and it can be tried again: %s', async (code) => {
    m.overview.mockResolvedValue(kept({ going_back: going({ state: 'failed', code }) }));
    show(<HourlyBackup />);
    expect((await screen.findByTestId('going-back')).textContent).toMatch(/could not be .*(Nothing was changed|still is)/);
    expect(screen.getByTestId('hourly-backup-chats')).toBeTruthy();
  });

  it('a refusal stays where it was asked', async () => {
    m.goBack.mockRejectedValue(refusal('no_backup'));
    show(<HourlyBackup />);
    await click('hourly-backup-chats');
    await click('backup-data.db-2');
    await click('go-back-go');
    expect((await screen.findByTestId('go-back-refused')).textContent).toContain('not there any more');
  });
});
