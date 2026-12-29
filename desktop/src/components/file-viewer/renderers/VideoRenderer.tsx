/**
 * VideoRenderer -- Native HTML5 video player for browser-compatible formats
 * (MP4, WebM, MOV, M4V, OGV).
 *
 * Features:
 *   - Streams from /api/workspace/file/raw endpoint (no base64 in memory)
 *   - Native browser controls (play, pause, seek, volume, fullscreen)
 *   - Centered in the panel
 *   - Reports dimensions via onStatusInfo on loadedmetadata
 */
import { useCallback, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { rawFileUrl } from '../utils/rawFileUrl';

interface RendererProps {
  filePath: string;
  /** Opens the file by address when it is outside the home folder (rawFileUrl). */
  ticket?: string;
  fileName: string;
  onStatusInfo?: (info: { dimensions?: string }) => void;
}

export default function VideoRenderer({
  filePath,
  ticket,
  fileName,
  onStatusInfo,
}: RendererProps) {
  const { t } = useTranslation();
  const videoRef = useRef<HTMLVideoElement>(null);

  const handleLoadedMetadata = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;

    const w = video.videoWidth;
    const h = video.videoHeight;
    const dimensions = w > 0 && h > 0 ? `${w} × ${h}` : undefined;
    onStatusInfo?.({ dimensions });
  }, [onStatusInfo]);

  const src = rawFileUrl(filePath, undefined, ticket);

  return (
    <div className="flex flex-col items-center justify-center h-full w-full p-4">
      <video
        ref={videoRef}
        controls
        preload="metadata"
        onLoadedMetadata={handleLoadedMetadata}
        className="max-w-full max-h-full rounded-lg shadow-lg"
        style={{ backgroundColor: '#000' }}
      >
        <source src={src} type={filePath.endsWith('.webm') ? 'video/webm' : undefined} />
        <p className="text-sm text-[var(--color-text-muted)]">
          {t('ui.VideoRenderer.unsupported')}
        </p>
      </video>
      <p className="mt-3 text-xs text-[var(--color-text-muted)] truncate max-w-full">
        {fileName}
      </p>
    </div>
  );
}
