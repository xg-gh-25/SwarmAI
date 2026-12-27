/**
 * Picture — the small picture of a file a chat made, over the icon of its kind: the icon is
 * there first and stays when the file has no picture. Asked for as on Outputs (../pictures);
 * a kind of file that never has one is not asked for.
 *
 * @exports Picture
 */
import { useRef } from 'react';
import { isImage, isPage, isVideo } from '../../layout/outcomes';
import { Ic } from '../../bots/kit';
import { useFilePicture, useOnScreen } from '../pictures';

const ICONS: Array<[RegExp, string]> = [
  [/\.(pptx?|key)$/i, 'slideshow'], [/\.(xlsx|csv)$/i, 'table'], [/\.pdf$/i, 'picture_as_pdf']];
const iconOf = (path: string) => (isImage(path) ? 'image' : isVideo(path) ? 'movie' : isPage(path) ? 'web'
  : ICONS.find(([re]) => re.test(path))?.[1] ?? 'description');

/** `stamp` changes when the file may have: its picture is then asked for anew. */
export function Picture({ path, stamp }: { path: string; stamp: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const pictured = isImage(path) || isPage(path) || isVideo(path);
  const src = useFilePicture(pictured ? path : null, stamp, useOnScreen(ref));
  return (
    <span ref={ref} className="ch-picture" aria-hidden>
      {src ? <img src={src} alt="" decoding="async" /> : <Ic n={iconOf(path)} />}
    </span>
  );
}
