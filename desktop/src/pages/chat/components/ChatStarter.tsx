/**
 * ChatStarter — one sentence an empty chat offers to begin with (the app's welcome
 * screen and the Swarm Out tab's).
 *
 * A click puts `text` into this tab's input, after anything already typed, and never
 * sends it: the person finishes the sentence and sends. With a `label` the label leads
 * and the sentence is under it; without one the sentence leads, with an optional `hint`.
 *
 * @exports ChatStarter
 */
import { dispatchInjectChatInput } from '../injectChatInput';

export function ChatStarter({ icon, text, label, hint, strong, testId }: {
  icon: string; text: string; label?: string; hint?: string; strong?: boolean; testId: string;
}) {
  const second = label ? text : hint;
  return (
    <button type="button" data-testid={testId} title={label && text}
      className={`w-full h-full flex items-start gap-2.5 px-3.5 py-2.5 rounded-xl border bg-[var(--color-card)] text-left text-body text-[var(--color-text)] hover:bg-[var(--color-hover)] transition-colors cursor-pointer ${strong
        ? 'border-[color-mix(in_srgb,var(--color-brand)_55%,var(--color-border))]' : 'border-[var(--color-border)]'}`}
      // after what the person already typed, never over it
      onClick={() => dispatchInjectChatInput({ text, focus: true, append: true })}>
      <span className="material-symbols-outlined icon-sm text-[var(--color-brand)] w-[18px] text-center mt-px" aria-hidden>{icon}</span>
      {/* the second line on its own: the column can be 360px wide */}
      <span className="flex-1 min-w-0 flex flex-col">
        <span className={label ? 'font-semibold' : undefined}>{label ?? text}</span>
        {/* a short window keeps one line of the sentence, so three starters still fit above the input */}
        {second && (
          <span className={`text-small ${label
            ? 'text-[var(--color-text-secondary)] [@media(max-height:700px)]:line-clamp-1' : 'text-[var(--color-text-muted)]'}`}>{second}</span>
        )}
      </span>
    </button>
  );
}
