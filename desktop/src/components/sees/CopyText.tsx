/**
 * CopyText — a small button that copies a text and says so for a moment.
 *
 * @exports CopyText
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { copyToClipboard } from '../../utils/clipboard';
import { Act } from '../look';

const COPIED_MS = 1600;

/** *ready*: the text is there. *plain*: words only. */
export function CopyText({ label, ready, text, plain }: { label: string; ready: boolean; text: () => string; plain?: boolean }) {
  const { t } = useTranslation();
  const [done, setDone] = useState<boolean | null>(null);
  useEffect(() => {
    if (done === null) return undefined;
    const timer = setTimeout(() => setDone(null), COPIED_MS);
    return () => clearTimeout(timer);
  }, [done]);
  const says = done === null ? label : t(done ? 'ui.WhatSwarmSees.copied' : 'ui.WhatSwarmSees.copyFailed');
  return (
    <Act small disabled={!ready} title={says} icon={plain ? undefined : done === null ? 'content_copy' : done ? 'check' : 'error'} onClick={() => { void copyToClipboard(text()).then(setDone); }}>
      {says}
    </Act>
  );
}
