import { Outlet, Navigate } from "react-router-dom";
import { useEffect } from "react";
import Sidebar from "./Sidebar";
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
          <Outlet />
        </div>
      </main>
    </ToastProvider>
  );
}

export function HomeRedirect() {
  return <Navigate to="/merge" replace />;
}
