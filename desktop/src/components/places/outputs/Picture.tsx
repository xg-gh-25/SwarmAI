/**
 * Picture — what an outcome looks like. A card is complete without a picture: its type and
 * title are drawn as a sheet, a page, a slide or a frame, and the picture comes over it once
 * it is there. A Pollinate work has its own picture; any other file's is asked for while the
 * card is on screen (../pictures).
 *
 * @exports Picture
 */
import { useRef, useState } from 'react';
import { assetThumbUrl } from '../../../services/pollinate';
import { fileBadge, isPage, isVideo } from '../../layout/outcomes';
import { Icon } from '../../look';
import { pictureOf, type Made } from './model';
import { useFilePicture, useOnScreen } from '../pictures';

type Look = 'sheet' | 'page' | 'slide' | 'frame';
function lookOf(o: Made): Look {
  if (o.work ? o.work.kind === 'video' : isVideo(o.main.path)) return 'frame';
  if (o.kind === 'deck') return 'slide';
  if (o.kind === 'screenshot') return 'frame';
  return isPage(o.main.path) ? 'page' : 'sheet';
}

export function Picture({ o, note }: { o: Made; note?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const onScreen = useOnScreen(ref);
  // the browser keeps what it loaded: once seen, an own picture stays
  const seen = useRef(false);
  if (onScreen) seen.current = true;
  const own = o.work?.inWorkspace ? o.work.thumbnail : null;
  const [broken, setBroken] = useState<string | null>(null);
  const made = useFilePicture(own ? null : pictureOf(o), o.at, onScreen);
  const src = own ? (seen.current && broken !== own ? assetThumbUrl(own) : null) : made;
  const film = o.work ? o.work.kind === 'video' : isVideo(o.main.path);
  // a work has no file name to read a type from until it has an output
  const { badge, color } = o.opens || !o.work ? fileBadge(o.main.path) : { badge: '', color: 'var(--color-text-muted)' };
  return (
    <span ref={ref} className="ou-pic" data-testid="outputs-picture" data-has={src ? '' : undefined} style={{ '--ou-h': color } as React.CSSProperties}>
      <span className="ou-type" data-look={lookOf(o)} aria-hidden>
        <span className="ou-sheet"><b>{o.title}</b><i /><i /><i /></span>
        {badge && <em>{badge}</em>}
      </span>
      {src && <img src={src} alt="" decoding="async" onError={() => setBroken(own)} />}
      {film && <span className="ou-play" aria-hidden><Icon n="play_arrow" size="md" /></span>}
      {note && <span className="ou-note">{note}</span>}
    </span>
  );
}
