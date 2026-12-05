import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  failed: boolean;
}

/**
 * Catches failed lazy imports (stale chunk after a deploy, offline, etc.) so a
 * navigation error cannot blank the whole SPA.
 */
export default class RouteErrorBoundary extends Component<Props, State> {
  state: State = { failed: false };

  static getDerivedStateFromError(): State {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("No se pudo cargar la sección", error, info);
  }

  render() {
    if (!this.state.failed) return this.props.children;

    return (
      <div
        role="alert"
        className="mt-8 p-6 bg-card border border-border rounded-xl text-center"
      >
        <p className="text-text font-medium">
          No se pudo cargar esta sección.
        </p>
        <p className="text-sm text-text-secondary mt-1">
          Puede que haya una versión nueva de la aplicación. Recarga la página.
        </p>
        <button
          type="button"
          className="mt-4 bg-primary text-white rounded-md text-sm font-medium cursor-pointer px-5 py-2 transition-colors hover:bg-primary-hover"
          onClick={() => window.location.reload()}
        >
          Recargar
        </button>
      </div>
    );
  }
}
