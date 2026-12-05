import { Outlet, Navigate } from "react-router-dom";
import { Suspense, useEffect } from "react";
import Sidebar from "./Sidebar";
import Skeleton from "./Skeleton";
import { ToastProvider } from "./Toast";
import { preloadLimits } from "../config/limits";

export default function Layout() {
  useEffect(() => {
    void preloadLimits();
  }, []);

  return (
    <ToastProvider>
      <Sidebar />
      <main className="ml-64 min-h-screen bg-bg">
        <div className="max-w-3xl mx-auto px-6 py-8">
          <Suspense
            fallback={
              <div className="animate-fade-in">
                <Skeleton rows={4} height="h-6" />
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </div>
      </main>
    </ToastProvider>
  );
}

export function HomeRedirect() {
  return <Navigate to="/merge" replace />;
}
