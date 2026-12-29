/**
 * useMenuAt — keeps a menu opened at a pointer position (client px) there and inside the window
 * (utils/layoutViewport `menuAt`), also when the window or the app zoom changes under it.
 * `shows`: what it shows; another content is another size, so it is placed again.
 *
 * @exports useMenuAt
 */
import { useLayoutEffect, useState, type CSSProperties, type RefObject } from 'react';
import { APP_ZOOM_EVENT, menuAt } from '../utils/layoutViewport';

export function useMenuAt(ref: RefObject<HTMLElement | null>, x: number, y: number, shows: unknown = null): CSSProperties {
  const [at, setAt] = useState<CSSProperties>({ left: 0, top: 0 });
  useLayoutEffect(() => {
    const place = () => { if (ref.current) setAt(menuAt(ref.current, x, y)); };
    place();
    window.addEventListener('resize', place);
    window.addEventListener(APP_ZOOM_EVENT, place);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener(APP_ZOOM_EVENT, place);
    };
  }, [ref, x, y, shows]);
  return at;
}
