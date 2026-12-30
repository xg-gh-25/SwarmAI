/** PluginPart — where a part of a Bot plugin stands: its code loads when it is opened, and one
 *  that throws says so there, with everything around it still working. `of`: which part it is;
 *  another one starts clean. */
import { Suspense, type ReactNode } from 'react';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { OverlayLoading } from '../layout/OverlayState';

export function PluginPart({ of, loading = <OverlayLoading />, children }: { of: string; loading?: ReactNode; children: ReactNode }) {
  return <ErrorBoundary key={of} variant="panel"><Suspense fallback={loading}>{children}</Suspense></ErrorBoundary>;
}
