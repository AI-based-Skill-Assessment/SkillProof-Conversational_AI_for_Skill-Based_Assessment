import { Component, lazy } from 'react';

const RELOAD_KEY = 'skillproof_chunk_reload';

/**
 * lazy() that survives a stale tab. After the dev server restarts or a new
 * build is deployed, an open tab can ask for page code that no longer exists
 * ("Failed to fetch dynamically imported module"). Reload once to pick up the
 * current files; if it fails again, let the error boundary show a message.
 */
export function lazyPage(importer) {
  return lazy(() =>
    importer()
      .then((mod) => {
        sessionStorage.removeItem(RELOAD_KEY);
        return mod;
      })
      .catch((err) => {
        if (!sessionStorage.getItem(RELOAD_KEY)) {
          sessionStorage.setItem(RELOAD_KEY, '1');
          window.location.reload();
          return new Promise(() => {}); // page is reloading
        }
        throw err;
      }),
  );
}

/** Shows a short message with a Reload button instead of a blank screen when a page fails. */
export default class PageErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('[Page error]', error, info?.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" style={{ minHeight: '60vh', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24 }}>
        <div style={{ maxWidth: 420, textAlign: 'center', background: 'var(--surface)', borderRadius: 'var(--radius-lg)', padding: '28px 24px' }}>
          <h2 style={{ fontSize: 18, fontWeight: 700, color: 'var(--text-primary)', margin: '0 0 8px' }}>
            This page couldn't load
          </h2>
          <p style={{ fontSize: 14, color: 'var(--text-secondary)', margin: '0 0 18px', lineHeight: 1.5 }}>
            Something went wrong while opening this page. Reload to try again.
          </p>
          <button
            type="button"
            className="common-button common-button--primary"
            onClick={() => {
              sessionStorage.removeItem(RELOAD_KEY);
              window.location.reload();
            }}
          >
            Reload
          </button>
        </div>
      </div>
    );
  }
}
