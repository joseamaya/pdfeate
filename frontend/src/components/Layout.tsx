import { Suspense, useEffect } from "react";
import { Outlet, Navigate } from "react-router-dom";
import Sidebar from "./Sidebar";
import Skeleton from "./Skeleton";
import RouteErrorBoundary from "./RouteErrorBoundary";
import { ToastProvider } from "./Toast";
import { preloadLimits } from "../config/limits";

const PRELOAD_RELOAD_KEY = "pdfeate:preload-reload-at";

export default function Layout() {
  useEffect(() => {
    void preloadLimits();
  }, []);

  useEffect(() => {
    // Vite emits this when a dynamic import fails (stale index.html after a
    // deploy). Reload once to pick up the new asset names.
    const handler = (event: Event) => {
      event.preventDefault();
      const last = Number(sessionStorage.getItem(PRELOAD_RELOAD_KEY) ?? "0");
      if (Date.now() - last < 30_000) return;
      sessionStorage.setItem(PRELOAD_RELOAD_KEY, String(Date.now()));
      window.location.reload();
    };

    window.addEventListener("vite:preloadError", handler);
    return () => window.removeEventListener("vite:preloadError", handler);
  }, []);

  return (
    <ToastProvider>
      <Sidebar />
      <main className="ml-64 min-h-screen bg-bg">
        <div className="max-w-3xl mx-auto px-6 py-8">
          <RouteErrorBoundary>
            <Suspense
              fallback={
                <div role="status" aria-live="polite" className="animate-fade-in">
                  <span className="sr-only">Cargando sección…</span>
                  <Skeleton rows={4} height="h-6" />
                </div>
              }
            >
              <Outlet />
            </Suspense>
          </RouteErrorBoundary>
        </div>
      </main>
    </ToastProvider>
  );
}

export function HomeRedirect() {
  return <Navigate to="/merge" replace />;
}
