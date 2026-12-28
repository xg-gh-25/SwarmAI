/**
 * Rate limiter hook: tells the person when the backend limits an endpoint (HTTP 429 with
 * Retry-After), and when the limit is over.
 *
 * Tracks per-endpoint rate limits in a ref-based Map (no re-render) and fires a toast on
 * activation and expiry.
 *
 * Key exports:
 * - `useRateLimiter` — registers the listener of services/api while mounted
 *
 * Validates: Requirements 6.1, 6.2, 6.4
 */

import i18next from 'i18next';
import { useRef, useCallback, useEffect } from 'react';
import { useToast } from '../contexts/ToastContext';
import { setRateLimitCallback } from '../services/api';

export function useRateLimiter(): void {
  /** endpoint → when its limit ends (ms) */
  const limitsRef = useRef<Map<string, number>>(new Map());
  const { addToast } = useToast();

  // Periodic sweep: prune expired entries.
  useEffect(() => {
    const interval = setInterval(() => {
      const now = Date.now();
      for (const [ep, expiresAt] of limitsRef.current) {
        if (expiresAt <= now) {
          limitsRef.current.delete(ep);
          addToast({
            severity: 'info',
            message: i18next.t('ui.useRateLimiter.expired', { endpoint: ep }),
            autoDismiss: true,
            id: `rate-limit-expired-${ep}`,
          });
        }
      }
    }, 1000);
    return () => clearInterval(interval);
  }, [addToast]);

  const registerRateLimit = useCallback(
    (endpoint: string, retryAfterSec: number) => {
      limitsRef.current.set(endpoint, Date.now() + retryAfterSec * 1000);

      addToast({
        severity: 'warning',
        message: i18next.t('ui.useRateLimiter.limited', { endpoint, seconds: retryAfterSec }),
        autoDismiss: false,
        id: `rate-limit-${endpoint}`,
      });
    },
    [addToast],
  );

  // Register the rate-limit callback so the axios interceptor can notify
  // this hook when a 429 is received. Unregister on unmount.
  useEffect(() => {
    setRateLimitCallback(registerRateLimit);
    return () => setRateLimitCallback(null);
  }, [registerRateLimit]);
}
