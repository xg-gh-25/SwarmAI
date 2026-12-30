/** channel — how a channel looks where all of them are listed, whichever Bot they are of: a Bot
 *  plugin says it of the sources it brings (../bots/botPlugin `sources`), ./parts of the others.
 *  A plugin takes its own look, not this file's: this one asks every plugin.
 *
 * @exports channelLook, ChannelPill
 */
import { sourceLook } from '../bots/botPlugin';
import { CHANNELS, OTHER_CHANNEL, type ChannelLook } from './parts';

/** *kind*: a source's, or an item's (`<source kind>:<type>`); none for one nobody knows. */
export function channelLook(kind: string): ChannelLook | undefined {
  const of = (kind || '').toLowerCase().split(':')[0];
  return CHANNELS[of] ?? sourceLook(of);
}

export function ChannelPill({ kind, label }: { kind: string; label: string }) {
  const { icon, color } = channelLook(kind) ?? OTHER_CHANNEL;
  return (
    <span data-testid="inbox-channel-pill"
      className="inline-flex shrink-0 items-center gap-1 rounded-md font-semibold h-5 pl-1.5 pr-[7px] text-meta"
      style={{ color: `var(${color})`, background: `color-mix(in srgb, var(${color}) 13%, transparent)` }}>
      <span className="material-symbols-outlined icon-xs" aria-hidden>{icon}</span>
      {label}
    </span>
  );
}
