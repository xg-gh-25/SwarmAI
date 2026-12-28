import axios from 'axios';
import i18next from 'i18next';
import type { AxiosError, AxiosRequestConfig, AxiosResponse, InternalAxiosRequestConfig } from 'axios';
import type { ErrorResponse, RateLimitErrorResponse } from '../types';
import { ErrorCodes } from '../types';
import { getApiBaseUrl } from './tauri';
import { asked, BACKGROUND_TIMEOUT_MS, enter, readName } from './reads';
import { answered } from './pageWatch';
import { CALLER_KEY_HEADER, callerKeyHeader, isCallerKeyRefusal, isDaemonUrl, isUnsafeMethod, keyForRetry } from './callerKey';

// ---------------------------------------------------------------------------
// Global rate-limit registration callback
// ---------------------------------------------------------------------------
// Since hooks can't be used in service files, the useRateLimiter hook
// registers a listener via `setRateLimitCallback`. When the interceptor
// detects a 429, it invokes the callback so the hook can track the limit.
type RateLimitCallback = (endpoint: string, retryAfterSec: number) => void;
let _rateLimitCallback: RateLimitCallback | null = null;

/** Called by useRateLimiter to register its `registerRateLimit` function. */
export function setRateLimitCallback(cb: RateLimitCallback | null): void {
  _rateLimitCallback = cb;
}

// Create axios instance — no default Content-Type.
// Axios auto-detects 'application/json' for objects and 'multipart/form-data'
// with boundary for FormData. A global default would break multipart uploads
// (e.g. voice transcription sends FormData but the server receives
// 'application/json').
const api = axios.create();

declare module 'axios' {
  interface AxiosRequestConfig {
    /** a read made whether or not anybody looks (a poll, a count): it waits for what the page
     *  on screen reads (services/reads). The pages it is the content of, or true for none */
    background?: true | readonly string[];
    /** a read that takes long by nature: the page is there without it (services/reads) */
    slow?: boolean;
    /** send the person's caller key on this read too (services/callerKey.ts): only for a
     *  route that answers the person or an agent session and nobody else */
    callerKeyOnRead?: boolean;
  }
}

// Dynamic base URL — resolves via getApiBaseUrl():
//   Desktop (Tauri):  http://localhost:{port}/api
//   Hive (browser):   /api  (same-origin, Caddy reverse-proxies)
//   Dev (Vite):       http://localhost:8000/api
/** The absolute URL of a request (``config.baseURL`` is set by the request interceptor). */
function fullUrl(config: InternalAxiosRequestConfig): string {
  return /^https?:/i.test(config.url ?? '') ? (config.url as string) : `${config.baseURL ?? ''}${config.url ?? ''}`;
}

api.interceptors.request.use((config) => {
  config.baseURL = `${getApiBaseUrl()}/api`;
  // the person's caller key on writes to the daemon, and on a read that asks for it
  // (services/callerKey.ts)
  const url = fullUrl(config);
  for (const [name, value] of Object.entries(callerKeyHeader(config.method, url, config.callerKeyOnRead === true))) {
    config.headers[name] = value;
  }
  return config;
});

// Every read takes its turn (services/reads), and is asked with what its query says (a
// `signal`: `asking`). Taken in the adapter: a read that waits, fails or is given up always
// gives its place back.
const send = axios.getAdapter(api.defaults.adapter);
api.defaults.adapter = async (config) => {
  if (isUnsafeMethod(config.method)) return send(config);
  const { background, slow, signal } = config;
  const name = `GET ${readName(config.url ?? '')}`;
  const leave = await enter(name, { background, slow, signal: signal as AbortSignal | undefined });
  // a poll is one on its own page too: it is asked again, so it never has to be waited for longer
  if (background) config.timeout ||= BACKGROUND_TIMEOUT_MS;
  try {
    const answer = await send(config);
    answered(name, Number(answer.headers['content-length']) || 0);
    return answer;
  } finally {
    leave();
  }
};
const get = api.get.bind(api);
api.get = ((url: string, config?: AxiosRequestConfig) => {
  const how = asked();
  return how ? get(url, { ...how, ...config }) : config === undefined ? get(url) : get(url, config);
}) as typeof api.get;

// Error parsing utilities
export function isErrorResponse(data: unknown): data is ErrorResponse {
  return (
    typeof data === 'object' &&
    data !== null &&
    'code' in data &&
    'message' in data &&
    typeof (data as ErrorResponse).code === 'string' &&
    typeof (data as ErrorResponse).message === 'string'
  );
}

export function parseApiError(error: AxiosError): ErrorResponse {
  // Handle network errors
  if (!error.response) {
    return {
      code: ErrorCodes.SERVICE_UNAVAILABLE,
      message: i18next.t('ui.api.cannotConnect'),
      detail: error.message || i18next.t('ui.api.networkError'),
      suggestedAction: 'Please check that the backend service is running',
    };
  }

  const { status, data } = error.response;

  // If server returned structured error, use it
  if (isErrorResponse(data)) {
    return data;
  }

  // The reason the backend gave (FastAPI's ``detail``: a string, or an object with a
  // ``message``) is the message, whatever the status: a refusal such as "this question
  // was already answered" must reach the person, not become "Invalid request". The
  // per-status text below is only for a response that says nothing.
  const reason = backendReason(data);
  const base = fromStatus(status, data, error);
  return reason ? { ...base, message: reason } : base;
}

/** ``detail`` when it is a string, ``detail.message`` when it is an object with one. */
function backendReason(data: unknown): string | null {
  if (typeof data !== 'object' || data === null) return null;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (typeof detail === 'object' && detail !== null) {
    const m = (detail as { message?: unknown }).message;
    if (typeof m === 'string' && m.trim()) return m;
  }
  return null;
}

function fromStatus(status: number, data: unknown, error: AxiosError): ErrorResponse {
  switch (status) {
    case 400:
      return {
        code: ErrorCodes.VALIDATION_FAILED,
        message: i18next.t('ui.api.invalidRequest'),
        detail: typeof data === 'string' ? data : JSON.stringify(data),
        suggestedAction: 'Please check your input and try again',
      };
    case 404:
      return {
        code: 'NOT_FOUND',
        message: i18next.t('ui.api.notFound'),
        suggestedAction: 'The requested resource does not exist',
      };
    case 409: {
      // Policy violation or duplicate resource
      // Return raw data fields so callers can inspect policy_violations
      const detail409 = typeof data === 'object' && data !== null ? data as Record<string, unknown> : {};
      return {
        code: (detail409.code as string) || ErrorCodes.DUPLICATE_RESOURCE,
        message: (detail409.message as string) || i18next.t('ui.api.conflict'),
        detail: (detail409.detail as string) || i18next.t('ui.api.conflictOccurred'),
        suggestedAction: (detail409.suggested_action as string) || 'Please resolve the conflict',
        // Preserve policy_violations for callers (snake_case from backend)
        ...(detail409.policy_violations ? { policyViolations: detail409.policy_violations } : {}),
      };
    }
    case 429: {
      const retryAfter = error.response?.headers?.['retry-after'];
      return {
        code: ErrorCodes.RATE_LIMIT_EXCEEDED,
        message: i18next.t('ui.api.tooManyRequests'),
        detail: i18next.t('ui.api.waitSeconds', { seconds: retryAfter || 60 }),
        suggestedAction: 'Slow down your requests',
      };
    }
    case 500:
      return {
        code: ErrorCodes.SERVER_ERROR,
        message: i18next.t('ui.api.serverError'),
        detail: i18next.t('ui.api.serverUnexpected'),
        suggestedAction: 'Please try again later',
      };
    case 503:
      return {
        code: ErrorCodes.SERVICE_UNAVAILABLE,
        message: i18next.t('ui.api.unavailable'),
        suggestedAction: 'Please try again in a few moments',
      };
    default:
      return {
        code: ErrorCodes.SERVER_ERROR,
        message: i18next.t('ui.api.requestFailed', { status }),
        suggestedAction: 'Please try again later',
      };
  }
}

// Custom error class for API errors
export class ApiError extends Error {
  /** the parsed error, and what the server answered (`status` absent: no answer) */
  public readonly response: ErrorResponse & { status?: number; data?: unknown };
  public readonly statusCode: number;

  constructor(response: ErrorResponse & { status?: number; data?: unknown }, statusCode: number = 500) {
    super(response.message);
    this.name = 'ApiError';
    this.response = response;
    this.statusCode = statusCode;
  }

  get code(): string {
    return this.response.code;
  }

  get detail(): string | undefined {
    return this.response.detail;
  }

  get suggestedAction(): string | undefined {
    return this.response.suggestedAction;
  }

  get requestId(): string | undefined {
    return this.response.requestId;
  }

  isNotFoundError(): boolean {
    return this.response.code.endsWith('_NOT_FOUND');
  }

  isRateLimitError(): boolean {
    return this.response.code === ErrorCodes.RATE_LIMIT_EXCEEDED;
  }

  isServerError(): boolean {
    return this.statusCode >= 500;
  }

  isPolicyViolation(): boolean {
    return this.response.code === ErrorCodes.POLICY_VIOLATION;
  }

  get policyViolations(): Array<{ entityType: string; entityId: string; message: string; suggestedAction: string }> | undefined {
    return (this.response as unknown as Record<string, unknown>).policyViolations as Array<{ entityType: string; entityId: string; message: string; suggestedAction: string }> | undefined;
  }
}

/** A request config marked once it was sent again after a caller-key refusal. */
type RetriableConfig = InternalAxiosRequestConfig & { _callerKeyRetried?: boolean };

/** A write the daemon refused for want of a valid caller key, sent again once with a fresh
 *  key (services/callerKey.ts keyForRetry); null when it is not such a write or has no key. */
async function retryWithFreshKey(error: AxiosError): Promise<AxiosResponse | null> {
  const config = error.config as RetriableConfig | undefined;
  if (!config || config._callerKeyRetried) return null;
  if (!isCallerKeyRefusal(error.response?.status, error.response?.data)) return null;
  if (!isUnsafeMethod(config.method) || !isDaemonUrl(fullUrl(config))) return null;
  const sent = config.headers?.[CALLER_KEY_HEADER];
  const key = await keyForRetry(typeof sent === 'string' && sent ? sent : null);
  if (!key) return null;
  config._callerKeyRetried = true;
  return api.request(config); // the request interceptor adds the fresh key
}

// Response interceptor with enhanced error handling
api.interceptors.response.use(
  (response: AxiosResponse) => response,
  async (error: AxiosError) => {
    // given up by who asked: no failure to tell of
    if (axios.isCancel(error)) return Promise.reject(error);
    const retried = await retryWithFreshKey(error);
    if (retried) return retried;
    const parsedError = parseApiError(error);
    const statusCode = error.response?.status || 500;

    // Handle rate limiting with retry-after header
    if (parsedError.code === ErrorCodes.RATE_LIMIT_EXCEEDED) {
      const retryAfter = error.response?.headers['retry-after'];
      if (retryAfter) {
        const retryAfterSec = parseInt(retryAfter, 10);
        (parsedError as RateLimitErrorResponse).retryAfter = retryAfterSec;
        // Notify the rate limiter hook (if registered)
        const endpoint = error.config?.url ?? 'unknown';
        if (_rateLimitCallback) {
          _rateLimitCallback(endpoint, retryAfterSec);
        }
      }
    }

    // the answer itself stays on the error: callers read `response.status` / `response.data`
    return Promise.reject(new ApiError(
      { ...parsedError, status: error.response?.status, data: error.response?.data }, statusCode));
  }
);

// Helper function to check if an error is an ApiError
export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

/**
 * Classify a caught load error into a user-facing message.
 *
 * A 4xx is a CLIENT-SIDE contract bug (bad params / stale client), NOT a backend
 * outage — mislabeling it as "backend may be unavailable" sends the user to debug
 * a healthy backend (the ToDo Flow `limit=500` vs `le=200` incident). The axios
 * interceptor wraps every failure in an ApiError with a numeric statusCode; a true
 * network outage has no response → statusCode falls back to 500 → stays "unavailable".
 * So a 4xx (isApiError && statusCode < 500) is the ONLY thing routed to the contract
 * branch; everything else (5xx, network, non-ApiError) keeps the outage message.
 *
 * @param e         the caught error (unknown)
 * @param what      short noun for the message, e.g. "ToDos", "pipeline analytics"
 * @param outageMsg optional override for the outage (non-4xx) branch — lets a caller
 *                  preserve a domain-specific message (e.g. CMBrain's "This is NOT
 *                  'nothing to do'." nuance) while still gaining 4xx classification.
 */
export function classifyLoadError(e: unknown, what: string, outageMsg?: string): string {
  if (isApiError(e) && e.statusCode < 500) {
    console.error(`[classifyLoadError] ${what} request rejected (HTTP ${e.statusCode}) — client/contract error, backend is up:`, e);
    return `Could not load ${what} — the request was rejected (HTTP ${e.statusCode}). This is a client error, not a backend outage.`;
  }
  return outageMsg ?? `Could not load ${what} — the backend may be unavailable.`;
}

// Helper function to extract error response from any error
export function extractErrorResponse(error: unknown): ErrorResponse {
  if (isApiError(error)) {
    return error.response;
  }

  if (error instanceof Error) {
    return {
      code: ErrorCodes.SERVER_ERROR,
      message: error.message,
      suggestedAction: 'Please try again later',
    };
  }

  return {
    code: ErrorCodes.SERVER_ERROR,
    message: i18next.t('ui.api.unexpected'),
    suggestedAction: 'Please try again later',
  };
}

export default api;
