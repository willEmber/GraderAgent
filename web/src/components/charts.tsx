import clsx from "clsx";
import { BarChart, RadarChart, SunburstChart } from "echarts/charts";
import { GridComponent, RadarComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { animate, motion, useReducedMotion } from "motion/react";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import type { StageState, TestStatus } from "../lib/api";
import { stageLabel, stageState, testStatus, type Tone, toneVar } from "../lib/format";
import { ease, Tip } from "./ui";

echarts.use([
  BarChart,
  RadarChart,
  SunburstChart,
  GridComponent,
  RadarComponent,
  TooltipComponent,
  CanvasRenderer,
]);

export type Theme = "dark" | "light";
export const ThemeContext = createContext<Theme>("light");

/** 读取当前主题下的设计令牌，供 canvas 图表使用。 */
export function useTokens() {
  const theme = useContext(ThemeContext);
  const [tokens, setTokens] = useState<Record<string, string>>({});
  useEffect(() => {
    const style = getComputedStyle(document.documentElement);
    const names = [
      "ink", "ink-2", "ink-3", "surface-1", "surface-2", "surface-3", "grid", "accent",
      "good", "warn", "bad", "infra", "idle", "info", "seq-0", "seq-1", "seq-2", "seq-3",
    ];
    setTokens(Object.fromEntries(names.map((n) => [n, style.getPropertyValue(`--${n}`).trim()])));
  }, [theme]);
  return tokens;
}

export function EChart({
  option,
  height = 260,
  label,
  onClick,
}: {
  option: echarts.EChartsCoreOption | null;
  height?: number;
  label: string;
  onClick?: (params: { name: string; data: unknown }) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const reduced = useReducedMotion();
  useEffect(() => {
    if (!ref.current) return;
    const instance = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      instance.dispose();
    };
  }, []);
  useEffect(() => {
    if (option && chart.current)
      chart.current.setOption(
        { animation: !reduced, animationDuration: 700, animationEasing: "cubicOut", ...option },
        true,
      );
  }, [option, reduced]);
  useEffect(() => {
    const instance = chart.current;
    if (!instance || !onClick) return;
    const handler = (params: unknown) => onClick(params as { name: string; data: unknown });
    instance.on("click", handler);
    return () => {
      instance.off("click", handler);
    };
  }, [onClick]);
  return <div ref={ref} role="img" aria-label={label} style={{ height }} />;
}

export function tooltipStyle(t: Record<string, string>) {
  return {
    backgroundColor: t["surface-3"],
    borderColor: "transparent",
    padding: [8, 10],
    textStyle: { color: t.ink, fontSize: 12, fontFamily: "inherit" },
    extraCssText: "border-radius:10px;box-shadow:0 12px 32px -12px rgba(0,0,0,.5);",
  };
}

/* ---------- 数字滚动 ---------- */

export function CountUp({
  value,
  digits = 0,
  className,
}: {
  value: number;
  digits?: number;
  className?: string;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const previous = useRef(0);
  const reduced = useReducedMotion();
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const render = (v: number) => {
      node.textContent = digits ? v.toFixed(digits) : Math.round(v).toString();
    };
    if (reduced) {
      render(value);
      return;
    }
    const controls = animate(previous.current, value, { duration: 0.9, ease, onUpdate: render });
    previous.current = value;
    return () => controls.stop();
  }, [value, digits, reduced]);
  return (
    <span ref={ref} className={clsx("num", className)}>
      {digits ? value.toFixed(digits) : value}
    </span>
  );
}

/* ---------- 分数环 ---------- */

// 总分未定时只画“已确定部分”的弧，并在中心写“待定”，绝不显示为 0 分。
export function ScoreRing({
  total,
  resolved,
  unresolved,
  max = 100,
  pendingPoints,
  size = 148,
}: {
  total: number | null;
  resolved: number;
  unresolved: number;
  max?: number;
  pendingPoints?: number | null;
  size?: number;
}) {
  const stroke = 9;
  const radius = (size - stroke) / 2;
  const fraction = Math.max(0, Math.min(1, (total ?? resolved) / max));
  const pending = total === null;
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke="var(--surface-3)"
          strokeWidth={stroke}
        />
        <motion.circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={pending ? "var(--warn)" : "var(--accent)"}
          strokeWidth={stroke}
          strokeLinecap="round"
          initial={{ pathLength: 0 }}
          animate={{ pathLength: fraction }}
          transition={{ duration: 1.1, ease }}
          opacity={pending ? 0.75 : 1}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        {pending ? (
          <>
            <span className="text-[22px] font-semibold tracking-tight">待定</span>
            <span className="num mt-0.5 text-[11px] text-ink-3">
              暂计 {Number(resolved.toFixed(2))}/{max}
              {pendingPoints ? ` · 待评 ${pendingPoints} 分` : unresolved ? ` · ${unresolved} 项待评` : ""}
            </span>
          </>
        ) : (
          <>
            <CountUp value={total} digits={total % 1 ? 2 : 0} className="text-[34px] font-semibold tracking-tight" />
            <span className="text-[11px] text-ink-3">总分 / {max}</span>
          </>
        )}
      </div>
    </div>
  );
}

/* ---------- 进度条与堆叠条 ---------- */

export function Meter({
  value,
  max = 1,
  tone = "accent",
  partial,
}: {
  value: number;
  max?: number;
  tone?: Tone;
  partial?: boolean;
}) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-3">
      <motion.div
        className="h-full rounded-full"
        style={{
          background: partial
            ? `repeating-linear-gradient(135deg, ${toneVar[tone]} 0 4px, color-mix(in oklab, ${toneVar[tone]} 45%, transparent) 4px 8px)`
            : toneVar[tone],
        }}
        initial={{ width: 0 }}
        animate={{ width: `${max ? Math.min(100, (value / max) * 100) : 0}%` }}
        transition={{ duration: 0.8, ease }}
      />
    </div>
  );
}

export function StackedBar({
  segments,
  height = 10,
}: {
  segments: { key: string; label: string; value: number; tone: Tone; to?: string }[];
  height?: number;
}) {
  const total = segments.reduce((sum, s) => sum + s.value, 0);
  const shown = segments.filter((s) => s.value > 0);
  return (
    <div>
      <div className="flex w-full gap-0.5" style={{ height }}>
        {total === 0 && <div className="h-full w-full rounded-full bg-surface-3" />}
        {shown.map((segment) => (
          <Tip key={segment.key} label={`${segment.label} · ${segment.value}`}>
            <motion.div
              className="h-full rounded-[4px]"
              style={{ background: toneVar[segment.tone] }}
              initial={{ flexGrow: 0 }}
              animate={{ flexGrow: segment.value }}
              transition={{ duration: 0.8, ease }}
            />
          </Tip>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5">
        {segments.map((segment) => {
          const body = (
            <>
              <span className="size-2 rounded-[3px]" style={{ background: toneVar[segment.tone] }} />
              {segment.label}
              <span className="num text-ink">{segment.value}</span>
            </>
          );
          // 带链接且有数量的图例可以点进对应的列表。
          return segment.to && segment.value > 0 ? (
            <Link key={segment.key} to={segment.to} className="flex items-center gap-1.5 text-xs text-ink-2 underline-offset-2 hover:text-accent hover:underline">
              {body}
            </Link>
          ) : (
            <span key={segment.key} className="flex items-center gap-1.5 text-xs text-ink-2">{body}</span>
          );
        })}
      </div>
    </div>
  );
}

/* ---------- 提交 × 测试矩阵 ---------- */

const glyph: Record<TestStatus, string> = {
  PASS: "✓",
  FAIL: "✕",
  REVIEW: "?",
  NOT_RUN: "–",
  INFRA_ERROR: "!",
};

export function TestMatrix({
  cases,
  rows,
}: {
  cases: { id: string; title: string }[];
  rows: { id: string; label: string; tests: Record<string, TestStatus> }[];
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-separate border-spacing-x-1 border-spacing-y-1 text-xs">
        <thead>
          <tr>
            <th className="w-28" />
            {cases.map((c) => (
              <th key={c.id} className="pb-1 font-normal text-ink-3">
                <Tip label={c.title}>
                  <span className="num cursor-default">{c.id.replace("CORE-", "")}</span>
                </Tip>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={row.id}>
              <th className="max-w-28 truncate pr-2 text-left font-medium" title={row.label}>
                <Link to={`/submissions/${row.id}`} className="text-ink-2 hover:text-accent">
                  {row.label}
                </Link>
              </th>
              {cases.map((c, i) => {
                const status = row.tests[c.id];
                const info = status ? testStatus[status] : null;
                return (
                  <td key={c.id}>
                    <Tip
                      label={
                        <span>
                          {row.label} · {c.id} · {info ? info.label : "无记录"}
                          <br />
                          <span className="text-ink-3">{info ? info.hint : c.title}</span>
                        </span>
                      }
                    >
                      <motion.div
                        initial={{ opacity: 0, scale: 0.6 }}
                        animate={{ opacity: 1, scale: 1 }}
                        transition={{ delay: 0.015 * (r * cases.length + i), duration: 0.3, ease }}
                        className="grid h-7 place-items-center rounded-md text-[11px] font-semibold"
                        style={{
                          background: info
                            ? `color-mix(in oklab, ${toneVar[info.tone]} ${status === "PASS" ? 22 : 30}%, transparent)`
                            : "var(--surface-2)",
                          color: info ? toneVar[info.tone] : "var(--ink-3)",
                          boxShadow: info
                            ? `inset 0 0 0 1px color-mix(in oklab, ${toneVar[info.tone]} 35%, transparent)`
                            : undefined,
                        }}
                      >
                        {status ? glyph[status] : "·"}
                      </motion.div>
                    </Tip>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TestLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-2">
      {(Object.keys(testStatus) as TestStatus[]).map((status) => (
        <span key={status} className="flex items-center gap-1.5">
          <span
            className="grid size-4 place-items-center rounded text-[10px] font-semibold"
            style={{
              color: toneVar[testStatus[status].tone],
              background: `color-mix(in oklab, ${toneVar[testStatus[status].tone]} 22%, transparent)`,
            }}
          >
            {glyph[status]}
          </span>
          {testStatus[status].label}
        </span>
      ))}
    </div>
  );
}

/* ---------- 流水线阶段轨道 ---------- */

export function StageTrack({
  stages,
  compact,
}: {
  stages: { stage: string; state: StageState }[];
  compact?: boolean;
}) {
  return (
    <div className="flex items-center gap-1.5">
      {stages.map(({ stage, state }) => {
        const info = stageState[state];
        const idle = state === "pending" || state === "skipped";
        return (
          <Tip key={stage} label={`${stageLabel[stage] ?? stage} · ${info.label}`}>
            <div className={clsx("min-w-0", compact ? "w-9" : "flex-1")}>
              <div className="relative h-1.5 overflow-hidden rounded-full bg-surface-3">
                {state === "running" ? (
                  <div className="flow absolute inset-0" />
                ) : (
                  <motion.div
                    className="absolute inset-0 origin-left rounded-full"
                    style={{
                      background:
                        state === "cached"
                          ? `repeating-linear-gradient(135deg, ${toneVar.info} 0 3px, transparent 3px 6px)`
                          : toneVar[info.tone],
                    }}
                    initial={false}
                    animate={{ scaleX: idle ? 0 : 1 }}
                    transition={{ duration: 0.5, ease }}
                  />
                )}
              </div>
              {!compact && (
                <div
                  className={clsx(
                    "mt-1.5 truncate text-[11px]",
                    idle ? "text-ink-3" : "text-ink-2",
                    state === "running" && "font-medium text-ink",
                  )}
                >
                  {stageLabel[stage] ?? stage}
                </div>
              )}
            </div>
          </Tip>
        );
      })}
    </div>
  );
}

export function Stat({
  label,
  value,
  sub,
  icon,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between p-5">
      <div className="min-w-0">
        <div className="text-xs text-ink-3">{label}</div>
        <div className="mt-2 text-[30px] font-semibold leading-none tracking-tight">{value}</div>
        {sub && <div className="mt-2 text-xs text-ink-2">{sub}</div>}
      </div>
      {icon && (
        <div className="grid size-8 shrink-0 place-items-center rounded-lg border border-line bg-surface-2 text-ink-3">
          {icon}
        </div>
      )}
    </div>
  );
}
