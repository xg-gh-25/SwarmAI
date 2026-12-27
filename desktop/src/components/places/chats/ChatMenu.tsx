/**
 * ChatMenu — the "⋯" of a chat, in its row and in the head of the open chat: deleting it. The
 * confirmation (or, when runs of the chat are still open, what to do with them) is the
 * chat page's own.
 *
 * @exports ChatMenu
 */
import { useTranslation } from 'react-i18next';
import { MenuButton } from '../../inbox/parts';

export function ChatMenu({ name, onDelete }: { name: string; onDelete: () => void }) {
  const { t } = useTranslation();
  const label = t('ui.ChatsPage.more', { name });
  return (
    <span className="ch-menu">
      <MenuButton icon="more_horiz" label={label} labelClassName="sr-only" testid="chat-menu"
        items={[{ key: 'delete', label: t('ui.ChatsPage.delete'), testid: 'chat-delete', onSelect: onDelete }]} />
    </span>
  );
}
