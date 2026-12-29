/**
 * AudioRenderer -- Native HTML5 audio player for browser-compatible formats
 * (MP3, WAV, OGG, M4A, FLAC, AAC, OPUS).
 *
 * Features:
 *   - Large centered audio icon with file name
 *   - Streams from /api/workspace/file/raw endpoint
 *   - Native browser controls (play, pause, seek, volume)
 */
import { useTranslation } from 'react-i18next';
import { rawFileUrl } from '../utils/rawFileUrl';

interface RendererProps {
  filePath: string;
  /** Opens the file by address when it is outside the home folder (rawFileUrl). */
  ticket?: string;
  fileName: string;
}

export default function AudioRenderer({
  filePath,
  ticket,
  fileName,
}: RendererProps) {
  const { t } = useTranslation();
  const src = rawFileUrl(filePath, undefined, ticket);

  return (
    <div className="flex flex-col items-center justify-center h-full w-full gap-6 p-8">
      {/* Large icon */}
      <div
        className="flex items-center justify-center w-24 h-24 rounded-2xl"
        style={{ backgroundColor: 'var(--color-hover)' }}
      >
        <span
          className="material-symbols-outlined icon-xl"
          style={{ color: 'var(--color-primary)' }}
        >
          audiotrack
        </span>
      </div>

      {/* File name */}
      <p
        className="text-sm font-medium text-[var(--color-text)] truncate max-w-full text-center"
        title={fileName}
      >
        {fileName}
      </p>

      {/* Native audio player */}
      <audio
        controls
        preload="metadata"
        className="w-full max-w-md"
      >
        <source src={src} />
        <p className="text-sm text-[var(--color-text-muted)]">
          {t('ui.AudioRenderer.unsupportedFormat')}
        </p>
      </audio>
    </div>
  );
}
