/**
 * AddKnowledge — material for one Brain: files, folders, links or repositories, each with what
 * becomes of it (distilled, shelved, or a new asset), then one prompt to a chat that takes each
 * to what owns that write (buildAddKnowledgePrompt). When no chat can take it, what was added
 * stays.
 *
 * @exports AddKnowledge
 */
import { useTranslation } from 'react-i18next';
import { MaterialPicker, type MaterialRow } from '../../layout/StarterMaterial';
import { buildAddKnowledgePrompt } from '../../../utils/newBrainDispatch';
import { useBrainPage, useDraft } from './brainPageApi';

export function AddKnowledge({ name }: { name: string }) {
  const { t } = useTranslation();
  const { toChat } = useBrainPage();
  const [items, setItems] = useDraft<MaterialRow[]>(`${name}:material`, []);
  const [draft, setDraft] = useDraft(`${name}:material-line`, '');
  const counts = (r: string) => items.filter((it) => it.role === r).length;
  const send = () => {
    // a line typed and not added yet is added by the field's blur, before this click
    if (items.length && toChat(buildAddKnowledgePrompt(name, items.map(({ value, kind, role }) => ({ value, kind, role }))), true)) { setItems([]); setDraft(''); }
  };
  return (
    <div className="flex flex-col gap-3" data-testid="bm-add">
      <p className="pl-quiet">{t('ui.BrainPage.addHint')}</p>
      <MaterialPicker items={items} setItems={setItems} draft={draft} setDraft={setDraft} testPrefix="bm-add" emptyText={t('ui.BrainPage.addEmpty')} />
      <div className="bt-acts">
        <span className="pl-quiet flex-1">
          {items.length ? t('ui.BrainPage.addCounts', { distill: counts('DISTILL'), shelf: counts('SHELF'), count: counts('GOVERN') }) : t('ui.BrainPage.addNothing')}
        </span>
        <button type="button" className="btn-md btn-primary" disabled={!items.length} onClick={send} data-testid="bm-add-send">{t('ui.BrainPage.addSend')}</button>
      </div>
    </div>
  );
}
