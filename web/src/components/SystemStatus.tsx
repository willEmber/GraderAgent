import { useQuery } from "@tanstack/react-query";
import { Box, Check, Minus, ShieldCheck, Sparkles, SquareTerminal, X } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { type Doctor, get } from "../lib/api";
import { Card, ease } from "./ui";

type Phase = "checking" | "ok" | "bad" | "unknown";

const tone: Record<Phase, string> = {
  checking: "var(--accent)",
  ok: "var(--good)",
  bad: "var(--bad)",
  unknown: "var(--idle)",
};

interface Item {
  key: string;
  label: string;
  icon: ReactNode;
  text: Record<Phase, string>;
}

const items: Item[] = [
  {
    key: "gcc",
    label: "C 语言编译器",
    icon: <SquareTerminal size={19} />,
    text: { checking: "正在检测编译器…", ok: "编译器正常", bad: "未找到编译器", unknown: "未能检查" },
  },
  {
    key: "bwrap",
    label: "隔离运行组件",
    icon: <Box size={19} />,
    text: { checking: "正在检测组件…", ok: "组件已就绪", bad: "组件不可用", unknown: "未能检查" },
  },
  {
    key: "sandbox_isolation",
    label: "隔离环境",
    icon: <ShieldCheck size={19} />,
    text: { checking: "正在验证隔离…", ok: "已进行沙箱隔离", bad: "隔离未生效", unknown: "未能检查" },
  },
  {
    key: "llm_connected",
    label: "AI 模型连接",
    icon: <Sparkles size={19} />,
    text: { checking: "正在连接 AI…", ok: "AI 连接成功", bad: "连接失败", unknown: "未能测试" },
  },
];

// 首页的运行环境状态条。各项结果都来自真实检查，动画只决定依次亮起的节奏。
export function SystemStatus() {
  const reduced = useReducedMotion();
  const base = useQuery({
    queryKey: ["doctor", false],
    queryFn: () => get<Doctor>("/system/doctor"),
    staleTime: 30_000,
  });
  const configured = base.data?.checks.llm_configured === true;
  // 连接测试只发送一条不含学生作业的探测请求，结果缓存 5 分钟。
  const ai = useQuery({
    queryKey: ["doctor", true],
    queryFn: () => get<Doctor>("/system/doctor?llm=true"),
    enabled: configured,
    staleTime: 300_000,
    retry: false,
  });

  const [revealed, setRevealed] = useState(0);
  useEffect(() => {
    if (reduced) {
      setRevealed(items.length);
      return;
    }
    const timer = setInterval(() => setRevealed((n) => (n < items.length ? n + 1 : n)), 420);
    return () => clearInterval(timer);
  }, [reduced]);

  const phaseOf = (item: Item, index: number): Phase => {
    if (index >= revealed) return "checking";
    if (base.error) return "unknown";
    if (!base.data) return "checking";
    if (item.key !== "llm_connected") return base.data.checks[item.key] === true ? "ok" : "bad";
    if (!configured) return "bad";
    if (ai.error) return "unknown";
    if (!ai.data) return "checking";
    return ai.data.checks.llm_connected === true ? "ok" : "bad";
  };
  const phases = items.map(phaseOf);
  const checking = phases.includes("checking");
  const failed = phases.filter((phase) => phase === "bad" || phase === "unknown").length;
  const summary: Phase = checking ? "checking" : failed ? "bad" : "ok";

  return (
    <Card rise={false} className="relative mb-4 overflow-hidden">
      {checking && <div className="flow absolute inset-x-0 top-0 h-px" />}
      <div className="flex items-center justify-between gap-4 px-5 pt-4">
        <div className="min-w-0">
          <h2 className="text-[13px] font-semibold tracking-tight">运行环境</h2>
          <p className="mt-0.5 text-xs text-ink-3">学生程序只在隔离环境中编译和运行，不能联网，也接触不到本机的其他文件。</p>
        </div>
        <div className="flex shrink-0 items-center gap-2 text-xs font-medium" style={{ color: tone[summary] }}>
          <span className="relative flex size-2">
            {summary !== "bad" && (
              <span className="absolute inset-0 animate-ping rounded-full opacity-60" style={{ background: tone[summary] }} />
            )}
            <span className="relative size-2 rounded-full" style={{ background: tone[summary] }} />
          </span>
          {summary === "checking" && "正在检查"}
          {summary === "ok" && "全部就绪"}
          {summary === "bad" && (
            <Link to="/system" className="underline-offset-2 hover:underline">
              {failed} 项需要处理，查看详情
            </Link>
          )}
        </div>
      </div>
      <div className="grid grid-cols-4 gap-3 px-5 pb-5 pt-4">
        {items.map((item, index) => (
          <Tile
            key={item.key}
            item={item}
            phase={phases[index]}
            text={item.key === "llm_connected" && base.data && !configured ? "尚未配置" : item.text[phases[index]]}
          />
        ))}
      </div>
    </Card>
  );
}

function Tile({ item, phase, text }: { item: Item; phase: Phase; text: string }) {
  const color = tone[phase];
  return (
    <div
      className="flex items-center gap-3.5 rounded-xl border border-line bg-surface-2 px-4 py-3.5 transition-colors duration-500"
      style={{ borderColor: phase === "checking" ? undefined : `color-mix(in srgb, ${color} 28%, transparent)` }}
    >
      <div className="relative size-11 shrink-0">
        {phase === "checking" && <span className="orbit absolute -inset-[3px] rounded-full" />}
        {phase === "ok" && (
          <motion.span
            className="absolute inset-0 rounded-full"
            style={{ border: `1.5px solid ${color}` }}
            initial={{ scale: 1, opacity: 0.7 }}
            animate={{ scale: 1.9, opacity: 0 }}
            transition={{ duration: 0.9, ease }}
          />
        )}
        <div
          className={`relative flex size-11 items-center justify-center rounded-full transition-colors duration-500 ${phase === "ok" ? "halo" : ""}`}
          style={{ color, background: `color-mix(in srgb, ${color} 13%, transparent)` }}
        >
          {item.icon}
        </div>
        <AnimatePresence>
          {phase !== "checking" && (
            <motion.span
              key={phase}
              className="absolute -bottom-0.5 -right-0.5 flex size-[17px] items-center justify-center rounded-full text-white ring-2 ring-surface-2"
              style={{ background: color }}
              initial={{ scale: 0 }}
              animate={{ scale: 1 }}
              exit={{ scale: 0 }}
              transition={{ type: "spring", stiffness: 520, damping: 22 }}
            >
              {phase === "ok" ? <Check size={11} strokeWidth={3.5} /> : phase === "bad" ? <X size={11} strokeWidth={3.5} /> : <Minus size={11} strokeWidth={3.5} />}
            </motion.span>
          )}
        </AnimatePresence>
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-xs text-ink-3">{item.label}</div>
        <div className="mt-0.5 h-5 overflow-hidden">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={text}
              className="truncate text-[13px] font-semibold"
              style={{ color: phase === "checking" ? "var(--ink-2)" : phase === "ok" ? "var(--ink)" : color }}
              initial={{ y: 10, opacity: 0 }}
              animate={{ y: 0, opacity: 1 }}
              exit={{ y: -10, opacity: 0 }}
              transition={{ duration: 0.25, ease }}
            >
              {text}
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
