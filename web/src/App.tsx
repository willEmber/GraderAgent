import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { Boundary } from "./components/Boundary";
import { type Theme, ThemeContext } from "./components/charts";
import { Gate } from "./components/Gate";
import { Shell } from "./components/Shell";
import { session, UNAUTHORIZED } from "./lib/api";
import { Assignments } from "./pages/Assignments";
import { HomeworkPage } from "./pages/Homework";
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
            <Route path="/homework" element={<HomeworkPage />} />
            <Route path="/batches/*" element={<Navigate to="/homework" replace />} />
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
