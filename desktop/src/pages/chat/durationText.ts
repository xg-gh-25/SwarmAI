/**
 * A length of time in the person's words: "41 s", "3 min 12 s", "1 h 05 min".
 *
 * @exports durationText
 */
import type { TFunction } from 'i18next';
import { tf } from './tf';

export function durationText(t: TFunction, seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return tf(t, 'chat.duration.s', '{{s}} s', { s });
  const two = (n: number) => String(n).padStart(2, '0');
  if (s < 3600) return tf(t, 'chat.duration.ms', '{{m}} min {{s}} s', { m: Math.floor(s / 60), s: s % 60 });
  return tf(t, 'chat.duration.hm', '{{h}} h {{m}} min', { h: Math.floor(s / 3600), m: two(Math.floor((s % 3600) / 60)) });
}
