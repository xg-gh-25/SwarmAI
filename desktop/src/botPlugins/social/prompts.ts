/**
 * prompts: what the page writes into a chat, never sent: the person ends it with what they want.
 * Each names the command the chat reads and changes the post or the topics with, and the platform
 * it is about (`--channel`); ids are the backend's own.
 *
 * @exports postChatPrompt, topicChatPrompt
 */
import type { TFunction } from 'i18next';
import type { PostRow } from './routes';

const CLI = '"$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli';

/** `about`: change the words or pages of it, or talk over how it did. */
export const postChatPrompt = (p: Pick<PostRow, 'id' | 'title' | 'channel'>, name: string, about: 'change' | 'talk', t: TFunction) =>
  t(about === 'change' ? 'ui.Social.promptChange' : 'ui.Social.promptTalk', { title: p.title.replace(/\s+/g, ' '), name,
    show: `${CLI} note show ${p.id} --channel ${p.channel}`, edit: `${CLI} note edit ${p.id} --channel ${p.channel}` });

export const topicChatPrompt = (t: TFunction) => t('ui.Social.promptTopic', { list: `${CLI} topics`, add: `${CLI} topic add` });
