import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity,
  Boxes,
  ClipboardList,
  CornerDownLeft,
  LayoutDashboard,
  LogOut,
  Moon,
  Search,
  ShieldCheck,
  Sun,
  UserRound,
} from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { NavLink, useLocation, useNavigate } from "react-router";
import { type BatchSummary, get, type Overview, session } from "../lib/api";
import { shortId, submissionStatus } from "../lib/format";
import type { Theme } from "./charts";
import { Button, Dialog, ease, ErrorNote, Field, Input, Pill, Tip } from "./ui";

const NAV = [
  { to: "/", label: "总览", icon: LayoutDashboard, end: true },
  { to: "/batches", label: "批次", icon: Boxes, match: ["/batches", "/submissions"] },
  { to: "/assignments", label: "作业配置", icon: ClipboardList },
  { to: "/system", label: "系统", icon: Activity },
];

function Logo() {
  return (
    <div className="flex items-center gap-2.5 px-2">
      <div className="relative grid size-8 place-items-center rounded-[10px] bg-accent text-accent-ink shadow-[0_6px_18px_-6px_var(--accent)]">
        <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
          <path
            d="M4 9.5 7.5 13 14 5.5"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      <div className="leading-tight">
        <div className="text-[13px] font-semibold tracking-tight">GraderAgent</div>
        <div className="text-[11px] text-ink-3">C 综合实践批改</div>
      </div>
    </div>
  );
}

export function Shell({
  children,
  theme,
  onTheme,
  onSignOut,
}: {
  children: ReactNode;
  theme: Theme;
  onTheme: (theme: Theme) => void;
  onSignOut: () => void;
}) {
  const location = useLocation();
  const [palette, setPalette] = useState(false);
  const info = useQuery({
    queryKey: ["session"],
    queryFn: () => get<{ workspace: string }>("/session"),
    staleTime: Infinity,
  });
  const overview = useQuery({
    queryKey: ["overview"],
    queryFn: () => get<Overview>("/overview"),
    refetchInterval: (query) => (query.state.data?.active_jobs.length ? 2000 : 15000),
  });
  const running = overview.data?.active_jobs ?? [];

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-[224px] shrink-0 flex-col border-r border-line bg-surface-1/60 px-3 py-5 backdrop-blur">
        <Logo />
        <nav className="mt-7 flex flex-col gap-0.5">
          {NAV.map((item) => {
            const active = item.end
              ? location.pathname === "/"
              : (item.match ?? [item.to]).some((prefix) => location.pathname.startsWith(prefix));
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={clsx(
                  "relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium transition-colors",
                  active ? "text-ink" : "text-ink-3 hover:text-ink-2",
                )}
              >
                {active && (
                  <motion.span
                    layoutId="nav-active"
                    className="absolute inset-0 rounded-lg border border-line bg-surface-2"
                    transition={{ duration: 0.3, ease }}
                  />
                )}
                <item.icon size={16} className="relative" strokeWidth={1.8} />
                <span className="relative">{item.label}</span>
              </NavLink>
            );
          })}
        </nav>

        <div className="mt-auto space-y-3">
          {running.length > 0 && (
            <NavLink
              to={`/batches/${running[0].batch_id}`}
              className="block rounded-xl border border-accent/30 bg-accent-soft p-3"
            >
              <div className="flex items-center gap-2 text-xs font-medium">
                <span className="relative flex size-2">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-60" />
                  <span className="relative inline-flex size-2 rounded-full bg-accent" />
                </span>
                正在批改
              </div>
              <div className="num mt-1 text-[11px] text-ink-2">
                {running[0].submissions.filter((s) => s.state === "done").length} /{" "}
                {running[0].submissions.length} 份完成
              </div>
            </NavLink>
          )}
          <div className="rounded-xl border border-line bg-surface-2/60 p-3 text-[11px] leading-relaxed text-ink-3">
            <div className="mb-1 flex items-center gap-1.5 font-medium text-ink-2">
              <ShieldCheck size={13} /> 辅助评分
            </div>
            所有分数均为建议值，正式成绩须经教师批准。数据仅保存在本机工作区。
          </div>
          <div className="flex items-center gap-2 px-1">
            <div className="grid size-7 place-items-center rounded-full bg-surface-3 text-ink-2">
              <UserRound size={14} />
            </div>
            <div className="min-w-0 flex-1 leading-tight">
              <div className="truncate text-xs font-medium">{session.actor}</div>
              <div className="truncate text-[11px] text-ink-3">
                工作区 {info.data?.workspace ?? "…"}
              </div>
            </div>
            <Tip label="退出并清除令牌">
              <button
                aria-label="退出"
                onClick={() => {
                  session.clear();
                  onSignOut();
                }}
                className="grid size-7 place-items-center rounded-md text-ink-3 hover:bg-surface-3 hover:text-ink"
              >
                <LogOut size={14} />
              </button>
            </Tip>
          </div>
        </div>
      </aside>

      <div className="relative min-w-0 flex-1">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-[420px]"
          style={{ background: "var(--glow)" }}
        />
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-line bg-bg/75 px-8 backdrop-blur-md">
          <button
            onClick={() => setPalette(true)}
            className="flex h-8 w-[300px] items-center gap-2 rounded-lg border border-line bg-surface-1 px-2.5 text-[13px] text-ink-3 transition-colors hover:border-line-strong"
          >
            <Search size={14} />
            <span className="flex-1 text-left">跳转到批次、提交或页面</span>
            <kbd className="rounded border border-line bg-surface-2 px-1.5 font-mono text-[10px]">
              Ctrl K
            </kbd>
          </button>
          <Tip label={theme === "dark" ? "切换到浅色" : "切换到深色"}>
            <button
              aria-label="切换主题"
              onClick={() => onTheme(theme === "dark" ? "light" : "dark")}
              className="grid size-8 place-items-center rounded-lg border border-line bg-surface-1 text-ink-2 hover:text-ink"
            >
              {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
            </button>
          </Tip>
        </header>
        <main key={location.pathname} className="relative">
          {children}
        </main>
      </div>
      <Palette open={palette} onOpenChange={setPalette} overview={overview.data} />
    </div>
  );
}

function Palette({
  open,
  onOpenChange,
  overview,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  overview?: Overview;
}) {
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const batches = useQuery({
    queryKey: ["batches"],
    queryFn: () => get<BatchSummary[]>("/batches"),
    enabled: open,
  });
  const items = useMemo(() => {
    const all = [
      ...NAV.map((n) => ({ key: n.to, label: n.label, hint: "页面", to: n.to, extra: null as ReactNode })),
      ...(batches.data ?? []).map((b) => ({
        key: b.id,
        label: `批次 ${shortId(b.id)}`,
        hint: `${b.submission_count} 份提交`,
        to: `/batches/${b.id}`,
        extra: null as ReactNode,
      })),
      ...(overview?.matrix ?? []).map((s) => ({
        key: s.id,
        label: `提交 ${s.group_alias}`,
        hint: "复核工作台",
        to: `/submissions/${s.id}`,
        extra: (
          <Pill tone={submissionStatus[s.status].tone}>{submissionStatus[s.status].label}</Pill>
        ) as ReactNode,
      })),
    ];
    const q = query.trim().toLowerCase();
    return q ? all.filter((i) => `${i.label} ${i.hint} ${i.key}`.toLowerCase().includes(q)) : all;
  }, [query, batches.data, overview]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setCursor(0);
    }
  }, [open]);

  const go = (to: string) => {
    onOpenChange(false);
    navigate(to);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="快速跳转" width={520}>
      <Input
        autoFocus
        placeholder="输入小组代号、批次编号或页面名称"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value);
          setCursor(0);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setCursor((c) => Math.min(items.length - 1, c + 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setCursor((c) => Math.max(0, c - 1));
          } else if (e.key === "Enter" && items[cursor]) go(items[cursor].to);
        }}
      />
      <div className="mt-3 max-h-[320px] overflow-y-auto">
        {items.length === 0 && <div className="py-8 text-center text-[13px] text-ink-3">没有匹配项</div>}
        {items.map((item, index) => (
          <button
            key={item.key}
            onMouseEnter={() => setCursor(index)}
            onClick={() => go(item.to)}
            className={clsx(
              "flex h-10 w-full items-center gap-3 rounded-lg px-2.5 text-left text-[13px]",
              index === cursor && "bg-surface-2",
            )}
          >
            <span className="font-medium">{item.label}</span>
            <span className="text-xs text-ink-3">{item.hint}</span>
            <span className="ml-auto flex items-center gap-2">
              {item.extra}
              {index === cursor && <CornerDownLeft size={13} className="text-ink-3" />}
            </span>
          </button>
        ))}
      </div>
    </Dialog>
  );
}

/** 首次进入：填写操作者代号（写入审计），必要时粘贴访问令牌。 */
export function Gate({ onReady }: { onReady: () => void }) {
  const [token, setToken] = useState(session.token);
  const [actor, setActor] = useState(session.actor);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const hadToken = Boolean(session.token);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    session.token = token.trim();
    try {
      await get("/session");
      session.actor = actor.trim();
      onReady();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative grid min-h-screen place-items-center px-4">
      <div aria-hidden className="pointer-events-none absolute inset-0" style={{ background: "var(--glow)" }} />
      <motion.form
        onSubmit={submit}
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease }}
        className="card relative w-full max-w-[400px] p-7"
      >
        <Logo />
        <h1 className="mt-7 text-xl font-semibold tracking-tight">进入批改管理端</h1>
        <p className="mt-1.5 text-[13px] text-ink-3">
          操作者代号会写入每一次改分、批准与导出的审计记录。
        </p>
        <div className="mt-6 space-y-4">
          {!hadToken && (
            <Field label="访问令牌" hint="见 grader serve 启动输出">
              <Input
                value={token}
                onChange={(e) => setToken(e.target.value)}
                placeholder="粘贴一次性访问令牌"
                autoComplete="off"
                spellCheck={false}
                className="font-mono"
              />
            </Field>
          )}
          <Field label="操作者代号" hint="建议使用教师代号而非实名">
            <Input
              value={actor}
              onChange={(e) => setActor(e.target.value)}
              placeholder="例如 T01"
              maxLength={64}
              autoFocus
            />
          </Field>
          {error != null && <ErrorNote error={error} />}
          <Button
            variant="primary"
            type="submit"
            loading={busy}
            disabled={!token.trim() || !actor.trim()}
            className="w-full"
          >
            进入
          </Button>
        </div>
      </motion.form>
    </div>
  );
}
