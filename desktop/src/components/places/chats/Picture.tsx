/**
 * Picture — the small picture of a file (GET /artifacts/thumb), or its type when it has none:
 * a kind of file that never has one is not asked for. One that is not there is asked for once
 * more a little later (it may be being made), then not again until the app starts anew.
 *
 * @exports Picture
 */
import { useEffect, useState } from 'react';
import { getApiBaseUrl } from '../../../services/tauri';
import { Ic } from '../../bots/kit';

const PICTURED = /\.(png|jpe?g|gif|svg|webp|avif|html?|mp4|mov|webm)$/i;
const ICONS: Array<[RegExp, string]> = [
  [/\.(png|jpe?g|gif|svg|webp|avif)$/i, 'image'], [/\.(mp4|mov|webm)$/i, 'movie'], [/\.html?$/i, 'web'],
  [/\.(pptx?|key)$/i, 'slideshow'], [/\.(xlsx|csv)$/i, 'table'], [/\.pdf$/i, 'picture_as_pdf']];
const AGAIN_AFTER_MS = 4_000;
const without = new Set<string>();

export function Picture({ path }: { path: string }) {
  const [state, setState] = useState<'ask' | 'wait' | 'again' | 'none'>('ask');
  useEffect(() => {
    if (state !== 'wait') return undefined;
    const id = setTimeout(() => setState('again'), AGAIN_AFTER_MS);
    return () => clearTimeout(id);
  }, [state]);
  if (state === 'wait' || state === 'none' || !PICTURED.test(path) || without.has(path)) {
    return <span className="ch-picture" aria-hidden><Ic n={ICONS.find(([re]) => re.test(path))?.[1] ?? 'description'} /></span>;
  }
  const failed = () => {
    if (state === 'again') without.add(path);
    setState(state === 'again' ? 'none' : 'wait');
  };
  return (
    <img className="ch-picture" alt="" loading="lazy" decoding="async" onError={failed}
      src={`${getApiBaseUrl()}/api/artifacts/thumb?path=${encodeURIComponent(path)}${state === 'again' ? '&again=1' : ''}`} />
  );
}
