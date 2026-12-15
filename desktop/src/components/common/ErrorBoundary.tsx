import React, { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';
// the app's i18next instance (initialised in src/i18n, imported by main.tsx)
import i18n from 'i18next';

interface Props {
  children: ReactNode;
  /** tab: one chat tab · panel: one surface (an overlay, the Canvas) · region: one strip of
   *  the layout (nav, bars, terminal) · app: the whole app */
  variant?: 'tab' | 'panel' | 'region' | 'app' | 'default';
  fallback?: ReactNode;
  /** The region is kept mounted but is not on screen (a panel that belongs to another
   *  tab): a caught error renders nothing while hidden and shows once it is shown, so
   *  one tab's broken panel never puts its error line on every other tab. */
  hidden?: boolean;
  onError?: (error: Error, errorInfo: ErrorInfo) => void;
  onRetry?: () => void;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorInfo: ErrorInfo | null;
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
    };
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    this.setState({ errorInfo });
    this.props.onError?.(error, errorInfo);

    // Always log error details for debugging
    console.error('ErrorBoundary caught an error:', error, errorInfo);
  }

  handleRetry = (): void => {
    this.setState({ hasError: false, error: null, errorInfo: null });
    this.props.onRetry?.();
  };

  render(): ReactNode {
    if (this.state.hasError) {
      if (this.props.hidden) return null;
      const variant = this.props.variant ?? 'default';

      if (variant === 'tab') {
        return (
          <div className="flex items-center gap-3 p-4 m-4 rounded-lg bg-red-500/10 border border-red-500/20">
            <span className="material-symbols-outlined icon-md text-red-500">error</span>
            <div className="flex-1">
              <p className="text-sm font-medium text-[var(--color-text)]">{i18n.t('ui.ErrorBoundary.tabError')}</p>
              <p className="text-xs text-[var(--color-text-muted)]">{this.state.error?.message}</p>
            </div>
            <button
              onClick={this.handleRetry}
              className="btn-md btn-primary"
            >
              {i18n.t('ui.ErrorBoundary.reloadTab')}
            </button>
          </div>
        );
      }

      if (variant === 'panel') {
        // One surface failed: say so inside it. The host's header (title, close) is
        // outside this boundary, so the person can close it and keep working.
        return (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 p-8 text-center" role="alert"
            data-testid="overlay-panel-error">
            <span className="material-symbols-outlined icon-lg text-red-500">error</span>
            <p className="text-sm font-medium text-[var(--color-text)]">{i18n.t('ui.ErrorBoundary.panelError')}</p>
            <p className="text-xs text-[var(--color-text-muted)] max-w-md break-words">{this.state.error?.message}</p>
            <p className="text-xs text-[var(--color-text-faint)]">{i18n.t('ui.ErrorBoundary.panelCloseHint')}</p>
            <button onClick={this.handleRetry} className="btn-md btn-primary">{i18n.t('ui.ErrorBoundary.tryAgain')}</button>
          </div>
        );
      }

      if (variant === 'region') {
        // A strip of the layout failed: one line where it was, nothing else moves.
        return (
          <div role="alert" data-testid="layout-region-error"
            className="flex items-center gap-2 px-2 py-1 text-xs text-[var(--color-text-muted)]">
            <span className="material-symbols-outlined icon-xs text-red-500">error</span>
            <span className="truncate" title={this.state.error?.message}>{i18n.t('ui.ErrorBoundary.regionError')}</span>
            <button onClick={this.handleRetry} className="underline hover:text-[var(--color-text)]">{i18n.t('common.button.retry')}</button>
          </div>
        );
      }

      if (variant === 'app') {
        return (
          <div className="flex flex-col items-center justify-center min-h-screen p-8 text-center bg-[var(--color-bg)]">
            <div className="w-20 h-20 mb-6 rounded-full bg-red-500/10 flex items-center justify-center">
              <span className="material-symbols-outlined icon-xl text-red-500">error</span>
            </div>
            <h1 className="text-2xl font-bold text-[var(--color-text)] mb-2">{i18n.t('ui.ErrorBoundary.somethingWrong')}</h1>
            <p className="text-[var(--color-text-muted)] mb-6 max-w-md">
              {this.state.error?.message || i18n.t('ui.ErrorBoundary.unexpected')}
            </p>
            <button
              onClick={() => window.location.reload()}
              className="btn-lg btn-primary"
            >
              {i18n.t('ui.ErrorBoundary.reloadApp')}
            </button>
          </div>
        );
      }

      // variant === 'default'. Three cases, deliberately distinguished:
      //   • prop omitted          → fall through to full-screen ErrorFallback
      //   • fallback={undefined}  → fall through to full-screen ErrorFallback
      //   • fallback={null}|node  → render it (deliberate "render nothing"/custom)
      //
      // Use `'fallback' in props` NOT truthiness, so an explicit `fallback={null}`
      // (App-root banner isolation degrading a crash to "render nothing") is honored
      // — a truthiness check would treat null as "no fallback" and escalate a single
      // banner crash to the whole-app "Something went wrong". BUT an explicit
      // `fallback={undefined}` (e.g. `fallback={cond ? <X/> : undefined}`) must NOT
      // silently render empty and swallow the crash to blank — undefined is treated
      // as "no fallback", identical to omitting the prop. Only null / a real node
      // is a deliberate render instruction.
      if ('fallback' in this.props && this.props.fallback !== undefined) {
        return this.props.fallback;
      }

      return (
        <ErrorFallback
          error={this.state.error}
          onRetry={this.handleRetry}
        />
      );
    }

    return this.props.children;
  }
}

interface ErrorFallbackProps {
  error: Error | null;
  onRetry?: () => void;
}

export function ErrorFallback({ error, onRetry }: ErrorFallbackProps): React.ReactElement {
  const errorMessage = error?.message || i18n.t('ui.ErrorBoundary.unexpected');

  return (
    <div className="flex flex-col items-center justify-center min-h-[400px] p-8 text-center">
      <div className="w-16 h-16 mb-4 rounded-full bg-red-500/10 flex items-center justify-center">
        <span className="material-symbols-outlined icon-lg text-red-500">error</span>
      </div>
      <h2 className="text-xl font-semibold text-[var(--color-text)] mb-2">{i18n.t('ui.ErrorBoundary.somethingWrong')}</h2>
      <p className="text-[var(--color-text-muted)] mb-6 max-w-md">{errorMessage}</p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="btn-lg btn-primary transition-colors"
        >
          <span className="material-symbols-outlined icon-md">refresh</span>
          {i18n.t('ui.ErrorBoundary.tryAgain')}
        </button>
      )}
    </div>
  );
}
