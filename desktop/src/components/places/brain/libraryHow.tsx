/** libraryHow — where the library comes from and how it is used, in four steps with this
 *  library's own numbers: written, stored, made findable, found. The last of
 *  LibraryView's tiles.
 *
 *  @exports LibraryHow */
import { useTranslation } from 'react-i18next';
import type { RecentSource } from '../../layout/libraryRecent';
import { fmtBytes, type NativeStore, type RecentFeed } from './libraryData';

export function LibraryHow({ recent, counts, native, folders }: {
  recent: RecentFeed | undefined; counts: Record<RecentSource, number>; native: NativeStore | undefined; folders: number | undefined;
}) {
  const { t } = useTranslation();
  const sum = (k: 'file_count' | 'total_bytes') => (native?.categories ?? []).reduce((n, c) => n + c[k], 0);
  const files = (n: number) => t('ui.LibraryView.files', { count: n });
  const steps: Array<{ key: string; name: string; what: string; more: string[] }> = [
    { key: 'written', name: t('ui.LibraryView.howWritten', { days: recent?.window_days ?? 7 }), what: recent ? files(recent.this_week ?? recent.count) : '—',
      more: recent ? [`${t('ui.LibraryView.source_cdf')} ${counts.cdf}`, `${t('ui.LibraryView.source_chat')} ${counts.chat} · ${t('ui.LibraryView.jobs')} ${counts.job}`] : [] },
    { key: 'stored', name: t('ui.LibraryView.howStored'), what: native ? files(sum('file_count')) : '—',
      more: [...(native ? [t('ui.LibraryView.howSize', { size: fmtBytes(sum('total_bytes')), count: native.category_count })] : []),
        ...(folders == null ? [] : [folders ? t('ui.LibraryView.howMounts', { count: folders }) : t('ui.LibraryView.howNoMounts')])] },
    { key: 'indexed', name: t('ui.LibraryView.howIndexed'), what: t('ui.LibraryView.howIndexedWhat'), more: [t('ui.LibraryView.howIndexed1'), t('ui.LibraryView.howIndexed2')] },
    { key: 'recalled', name: t('ui.LibraryView.howRecalled'), what: t('ui.LibraryView.howRecalledWhat'), more: [t('ui.LibraryView.howRecalled1'), t('ui.LibraryView.howRecalled2')] },
  ];
  return (
    <ol className="bv-steps bv-pad" data-testid="library-how">
      {steps.map((s) => (
        <li key={s.key} data-testid={`library-how-${s.key}`}><small>{s.name}</small><b>{s.what}</b>{s.more.map((x) => <span key={x}>{x}</span>)}</li>
      ))}
    </ol>
  );
}
