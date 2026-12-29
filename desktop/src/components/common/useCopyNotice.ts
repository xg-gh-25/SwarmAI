/**
 * useCopyNotice — what the person is told of a formatted copy that takes a while: that it is being
 * made, once it is longer than a moment, and then what became of it, in the same toast.
 *
 * @exports useCopyNotice
 */
import { useCallback, useContext } from 'react';
import { useTranslation } from 'react-i18next';
import { ToastContext } from '../../contexts/ToastContext';

/** The send-out menu's own toast: a later answer replaces it. */
const ID = 'send-out';
const MOMENT_MS = 300;

/** *quiet*: it is only spoken of when it took longer, or failed. */
export function useCopyNotice(): (copying: Promise<boolean>, quiet?: boolean) => Promise<void> {
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  return useCallback(async (copying, quiet) => {
    let said = false;
    const timer = setTimeout(() => {
      said = true;
      toast?.addToast({ severity: 'info', message: t('ui.SendOut.copying'), id: ID, autoDismiss: false });
    }, MOMENT_MS);
    const done = await copying.catch((e) => { console.error('[copy with formatting]', e); return false; });
    clearTimeout(timer);
    // taken away first: a toast that takes the place of another one does not go away by itself
    if (said) toast?.removeToast(ID);
    if (done && quiet && !said) return;
    toast?.addToast({ severity: done ? 'success' : 'error', message: t(done ? 'ui.SendOut.copied' : 'ui.SendOut.copyFailed'), id: ID, autoDismiss: true });
  }, [t, toast]);
}
