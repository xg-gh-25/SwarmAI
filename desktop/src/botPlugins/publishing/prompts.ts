/**
 * prompts: what the page writes into a chat, never sent: the person ends it with what they
 * want. Each names the command the chat reads and changes the note or the topics with
 * (backend bot_plugins/publishing/cli.py); ids are the backend's own.
 *
 * @exports noteChatPrompt, topicChatPrompt
 */
import type { TFunction } from 'i18next';
import type { NoteRow } from './social';

const CLI = '"$SWARM_BACKEND_BIN" py -m bot_plugins.publishing.cli';

/** `about`: change the words or pages of it, or talk over how it did. */
export const noteChatPrompt = (note: Pick<NoteRow, 'id' | 'title'>, about: 'change' | 'talk', t: TFunction) =>
  t(about === 'change' ? 'ui.Publish.promptChange' : 'ui.Publish.promptTalk',
    { title: note.title.replace(/\s+/g, ' '), show: `${CLI} note show ${note.id}`, edit: `${CLI} note edit ${note.id}` });

export const topicChatPrompt = (t: TFunction) => t('ui.Publish.promptTopic', { list: `${CLI} topics`, add: `${CLI} topic add` });
