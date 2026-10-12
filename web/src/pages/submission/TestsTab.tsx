import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, Clock, Play, ShieldCheck } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { Button, ease, ErrorNote, Pill, Skeleton, Tag, Tip } from "../../components/ui";
import { get, type RunResult, type SubmissionDetail, type TestResult } from "../../lib/api";
import { attributionLabel, testStatus, toneVar } from "../../lib/format";
import { useWorkbenchNav } from "./shared";

export function TestsTab({ data }: { data: SubmissionDetail }) {
  const nav = useWorkbenchNav();
  const [open, setOpen] = useState<string | null>(nav.test);
  useEffect(() => {
    if (nav.test) setOpen(nav.test);
  }, [nav.test]);

  return (
    <div className="grid grid-cols-12 gap-4">
      <section className="col-span-8 space-y-2">
        <header className="mb-1 flex items-center gap-2">
          <ShieldCheck size={15} className="text-good" />
          <h2 className="text-[13px] font-semibold">教师独立复跑</h2>
          <span className="text-xs text-ink-3">从源码重新编译，在无网络沙箱中执行；证据强度为“直接”。</span>
        </header>
        {data.teacher_tests.length === 0 && (
          <div className="card px-6 py-10 text-center text-[13px] text-ink-3">尚未执行教师测试。</div>
        )}
        {data.teacher_tests.map((test) => (
          <TestCard
            key={test.id}
            submission={data.submission_id}
            test={test}
            open={open === test.id}
            onToggle={() => setOpen(open === test.id ? null : test.id)}
          />
        ))}
      </section>

      <aside className="col-span-4">
        <div className="card sticky top-[72px] p-5">
          <h2 className="text-[13px] font-semibold">学生自报记录</h2>
          <p className="mt-1 text-xs text-ink-3">
            日志、“N/N 通过”等是学生自述，证据强度最多为“自述”，不作为独立测试通过的依据。
          </p>
          <div className="mt-4 space-y-3">
            {data.student_claims.length === 0 && <div className="text-[13px] text-ink-3">未发现自报的测试记录。</div>}
            {data.student_claims.map((claim) => (
              <div key={claim.artifact} className="rounded-lg border border-dashed border-line-strong p-3">
                <div className="flex items-center justify-between">
                  <button className="font-mono text-xs hover:text-accent" onClick={() => nav.openArtifact(claim.artifact)}>
                    {claim.artifact}
                  </button>
                  <Tag>自述 · 未复跑</Tag>
                </div>
                <pre className="mt-2 max-h-28 overflow-hidden whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed text-ink-3">
                  {claim.excerpt}
                </pre>
              </div>
            ))}
          </div>
        </div>
      </aside>
    </div>
  );
}

function TestCard({
  submission,
  test,
  open,
  onToggle,
}: {
  submission: string;
  test: TestResult;
  open: boolean;
  onToggle: () => void;
}) {
  const info = testStatus[test.status];
  return (
    <div className={clsx("card overflow-hidden transition-colors", open && "border-line-strong")}>
      <button onClick={onToggle} aria-expanded={open} className="flex w-full items-start gap-4 px-5 py-3.5 text-left">
        <span
          className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg font-mono text-[11px] font-semibold"
          style={{
            color: toneVar[info.tone],
            background: `color-mix(in oklab, ${toneVar[info.tone]} 16%, transparent)`,
          }}
        >
          {test.id.replace("CORE-", "")}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold">{test.title}</span>
            <Pill tone={info.tone}>{info.label}</Pill>
            <Tip label="这一结果归因于谁。只有归因为学生程序且明确不满足时才是未通过。">
              <span><Tag>归因 · {attributionLabel[test.attribution]}</Tag></span>
            </Tip>
            {test.oracle === "llm_grounded" && (
              <Tip label="由 LLM 依据运行轨迹判定；若判为未通过，会强制转人工复核。">
                <span><Tag>LLM 轨迹判定</Tag></span>
              </Tip>
            )}
          </span>
          <span className="mt-1 block text-xs text-ink-2">{test.reason || info.hint}</span>
        </span>
        <ChevronDown size={16} className={clsx("mt-1.5 shrink-0 text-ink-3 transition-transform", open && "rotate-180")} />
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.3, ease }}
            className="overflow-hidden"
          >
            <div className="border-t border-line px-5 py-4">
              {Object.keys(test.observed).length > 0 && (
                <div className="mb-3 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
                  观测值
                  {Object.entries(test.observed).map(([key, value]) => (
                    <span key={key} className="rounded-md bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-ink-2">
                      {key} = {JSON.stringify(value).slice(0, 80)}
                    </span>
                  ))}
                </div>
              )}
              {test.run_ids.length === 0 ? (
                <div className="text-[13px] text-ink-3">这条用例没有运行记录（{info.hint}）。</div>
              ) : (
                <Trace submission={submission} test={test.id} />
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Trace({ submission, test }: { submission: string; test: string }) {
  const { data, error } = useQuery({
    queryKey: ["trace", submission, test],
    queryFn: () => get<{ runs: RunResult[] }>(`/submissions/${submission}/tests/${test}/trace`),
    staleTime: 60_000,
  });
  if (error) return <ErrorNote error={error} />;
  if (!data) return <Skeleton className="h-32" />;
  return (
    <div className="space-y-3">
      {data.runs.map((run) => <Terminal key={run.id} run={run} />)}
    </div>
  );
}

/** 终端风格的执行轨迹；“回放”按记录顺序逐步显示 PTY 交互。 */
function Terminal({ run }: { run: RunResult }) {
  const steps = run.transcript as { direction: string; text: string; time: number }[];
  const [shown, setShown] = useState(steps.length);
  const playing = shown < steps.length;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => setShown((n) => n + 1), 260);
    return () => clearTimeout(timer);
  }, [shown, playing]);

  const ok = run.exit_code === 0 && !run.timed_out && !run.infra_error;
  return (
    <div className="overflow-hidden rounded-xl border border-line bg-bg">
      <div className="flex items-center gap-2 border-b border-line bg-surface-2/60 px-3 py-2">
        <span className="flex gap-1.5" aria-hidden>
          <i className="size-2.5 rounded-full bg-surface-3" />
          <i className="size-2.5 rounded-full bg-surface-3" />
          <i className="size-2.5 rounded-full bg-surface-3" />
        </span>
        <code className="min-w-0 flex-1 truncate font-mono text-[11px] text-ink-2" title={run.argv.join(" ")}>
          {run.phase && <span className="mr-2 text-ink-3">{run.phase.split(":").slice(-1)[0]}</span>}$ {run.argv.join(" ")}
        </code>
        {steps.some((s) => s.direction === "stdin") && (
          <Button size="sm" variant="ghost" icon={<Play size={11} />} disabled={playing} onClick={() => setShown(0)}>
            回放
          </Button>
        )}
      </div>
      <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-all px-3.5 py-3 font-mono text-[12px] leading-relaxed">
        {steps.length === 0 && <span className="text-ink-2">{run.stdout || "（无输出）"}</span>}
        {steps.slice(0, shown).map((step, index) =>
          step.direction === "stdin" ? (
            <motion.span
              key={index}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="my-0.5 block rounded bg-accent-soft px-1.5 text-ink"
            >
              <span className="mr-2 select-none text-accent">›</span>
              {step.text}
            </motion.span>
          ) : (
            <span key={index} className="text-ink-2">
              {step.text.replace(/\r\n/g, "\n")}
            </span>
          ),
        )}
        {playing && <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-accent align-middle" />}
        {run.stderr && <span className="mt-2 block border-t border-line pt-2 text-serious">{run.stderr}</span>}
      </pre>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-3.5 py-2 text-[11px] text-ink-3">
        <span className="flex items-center gap-1.5">
          <span className="size-1.5 rounded-full" style={{ background: ok ? "var(--good)" : "var(--warn)" }} />
          退出码 <span className="num text-ink-2">{run.exit_code ?? "—"}</span>
          {run.signal ? ` · 信号 ${run.signal}` : ""}
        </span>
        <span className="flex items-center gap-1">
          <Clock size={11} /> <span className="num">{(run.duration * 1000).toFixed(0)} ms</span>
        </span>
        {run.timed_out && <span className="text-ink">超时终止</span>}
        {run.output_limited && <span className="text-ink">输出被截断</span>}
        {run.interaction_error && <span className="text-ink">交互未按预期</span>}
        {run.infra_error && <span className="text-ink">平台错误：{run.infra_error}</span>}
        <span className="ml-auto">
          {run.backend} · {run.seccomp ? "seccomp" : "无 seccomp"} · 限 {run.limits.wall_seconds}s / {run.limits.memory_mb}MB
        </span>
      </div>
    </div>
  );
}
