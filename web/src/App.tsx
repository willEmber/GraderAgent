import { useEffect, useState } from "react";
import { Route, Routes, useLocation } from "react-router";
import { Boundary } from "./components/Boundary";
import { type Theme, ThemeContext } from "./components/charts";
import { Gate, Shell } from "./components/Shell";
import { session, UNAUTHORIZED } from "./lib/api";
import { Assignments } from "./pages/Assignments";
import { BatchDetailPage } from "./pages/BatchDetail";
import { Batches } from "./pages/Batches";
import { Overview } from "./pages/Overview";
import { SubmissionPage } from "./pages/Submission";
import { System } from "./pages/System";

export function App() {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem("grader.theme") as Theme | null) ?? "dark",
  );
  const location = useLocation();
  const [ready, setReady] = useState(() => Boolean(session.token && session.actor));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("grader.theme", theme);
  }, [theme]);

  useEffect(() => {
    const expire = () => {
      session.clear();
      setReady(false);
    };
    window.addEventListener(UNAUTHORIZED, expire);
    return () => window.removeEventListener(UNAUTHORIZED, expire);
  }, []);

  return (
    <ThemeContext.Provider value={theme}>
      {ready ? (
        <Shell theme={theme} onTheme={setTheme} onSignOut={() => setReady(false)}>
          <Boundary resetKey={location.pathname}>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/batches" element={<Batches />} />
            <Route path="/batches/:id" element={<BatchDetailPage />} />
            <Route path="/submissions/:id" element={<SubmissionPage />} />
            <Route path="/assignments" element={<Assignments />} />
            <Route path="/system" element={<System />} />
            <Route path="*" element={<Overview />} />
          </Routes>
          </Boundary>
        </Shell>
      ) : (
        <Gate onReady={() => setReady(true)} />
      )}
    </ThemeContext.Provider>
  );
}
