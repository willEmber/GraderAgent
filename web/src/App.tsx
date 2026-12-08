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
import { TaskPage, Tasks } from "./pages/Tasks";

// 浅色为默认；只有教师在界面上主动切换过，才记住所选主题。
const THEME_KEY = "grader.appearance";

export function App() {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light"),
  );
  const location = useLocation();
  const [ready, setReady] = useState(() => Boolean(session.token && session.actor));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const chooseTheme = (next: Theme) => {
    localStorage.setItem(THEME_KEY, next);
    setTheme(next);
  };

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
        <Shell theme={theme} onTheme={chooseTheme} onSignOut={() => setReady(false)}>
          <Boundary resetKey={location.pathname}>
            <Routes>
              <Route path="/" element={<Overview />} />
              <Route path="/homework" element={<HomeworkPage />} />
              <Route path="/batches/:id" element={<HomeworkPage />} />
              <Route path="/batches/*" element={<Navigate to="/homework" replace />} />
              <Route path="/tasks" element={<Tasks />} />
              <Route path="/tasks/:id" element={<TaskPage />} />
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
