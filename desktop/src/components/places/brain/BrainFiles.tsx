/**
 * BrainFiles — the folder a Brain is kept in, as the tree it is on disk: every file is there,
 * what only the machine writes is dimmed, never left out. A file opens beside the page.
 *
 * @exports BrainFiles
 */
import { useTranslation } from 'react-i18next';
import { LibraryTree } from '../../layout/LibraryTree';
import { Section } from '../../look';
import { useOpenDoc } from './brainPageApi';

export function BrainFiles({ root }: { root: string }) {
  const { t } = useTranslation();
  const doc = useOpenDoc();
  return (
    <section data-testid="brain-files">
      <Section icon="folder_open" hue={5} title={t('ui.BrainPage.files')} />
      {/* the frame gives the tree the height it may use; a shorter one is as high as its rows */}
      <div className="lk-card br-tree"><LibraryTree key={root} rootPath={root} openPath={doc.path ?? undefined} onFileOpen={(p) => doc.open(p)} showAllFiles hugContent /></div>
    </section>
  );
}
