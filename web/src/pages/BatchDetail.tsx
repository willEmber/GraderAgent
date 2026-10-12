import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowLeft, ChevronRight, Download, FileDown, Loader2, Play, RotateCw } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { CountUp, Meter, StageTrack, Stat } from "../components/charts";
import {
  Button, Card, Dialog, ease, Empty, ErrorNote, Notice, Page, PageHeader, Pill, Segmented, Skeleton, Stagger, Tip, useToast,
} from "../components/ui";
import {
  type BatchDetail, download, type ExportFile, get, type Job, post, type SubmissionRow, type SubmissionStatus, type TestStatus,
} from "../lib/api";
import {
  flagOf, fmtBytes, fmtScore, fmtTime, shortId, stageLabel, submissionStatus, testStatus, toneVar,
} from "../lib/format";

import { GradeTable } from "./GradeTable";

type Filter = "ALL" | "PENDING" | "DONE" | "FLAGGED";

export function BatchDetailPage() {
  const { id = "" } = useParams();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [jobId, setJobId] = useState<string | null>(null);
  const [runOpen, setRunOpen] = useState(false);
  const [filter, setFilter] = useState<Filter>("ALL");
  const [params, setParams] = useSearchParams();
  const chosen = params.get("view");

  const batch = useQuery({
    queryKey: ["batch", id],
    queryFn: () => get<BatchDetail>(`/batches/${id}`),
  });
  const activeJob = jobId ?? batch.data?.active_job ?? null;
  const job = useQuery({
    queryKey: ["job", activeJob],
    queryFn: () => get<Job>(`/jobs/${activeJob}`),
    enabled: Boolean(activeJob),
    refetchInterval: (query) =>
      query.state.data && ["done", "error"].includes(query.state.data.state) ? false : 1200,
  });
  const jobState = job.data?.state;
  const doneCount = job.data?.submissions.filter((s) => s.state === "done" || s.state === "error").length;

  // 每完成一份提交就刷新一次表格；任务结束时再刷新总览。
  useEffect(() => {
    if (activeJob && !jobId) setJobId(activeJob);
  }, [activeJob, jobId]);
  useEffect(() => {
    queryClient.invalidateQueries({ queryKey: ["batch", id] });
    if (jobState === "done" || jobState === "error") {
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      if (jobState === "done") toast("ok", "本批作业已批改完成");
      else toast("ok", "本次批改已结束，个别作业没有处理完，可以稍后重新批改");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doneCount, jobState]);

  const rows = useMemo(() => {
    const all = batch.data?.submissions ?? [];
    if (filter === "PENDING") return all.filter((s) => !["APPROVED", "EXPORTED"].includes(s.status));
    if (filter === "DONE") return all.filter((s) => ["APPROVED", "EXPORTED"].includes(s.status));
    if (filter === "FLAGGED") return all.filter((s) => s.flags.length);
    return all;
  }, [batch.data, filter]);

  // 已有批改结果时默认直接显示成绩表；还没批改时显示作业列表。
  const view =
    chosen === "grades" || chosen === "list"
      ? chosen
      : batch.data?.submissions.some((s) => s.status !== "IMPORTED")
        ? "grades"
        : "list";

  if (batch.error) return <Page><ErrorNote error={batch.error} /></Page>;
  if (!batch.data)
    return (
      <Page>
        <Skeleton className="mb-7 h-12 w-72" />
        <Skeleton className="h-96" />
      </Page>
    );

  const data = batch.data;
  const count = (keys: SubmissionStatus[]) => keys.reduce((n, k) => n + (data.status_counts[k] ?? 0), 0);
  const running = jobState === "queued" || jobState === "running";
  const pendingApproval = data.submissions.filter((s) => !["APPROVED", "EXPORTED"].includes(s.status));

  return (
    <Page>
      <Link to="/batches" className="mb-4 inline-flex items-center gap-1 text-xs text-ink-3 hover:text-ink">
        <ArrowLeft size={13} /> 全部批次
      </Link>
      <PageHeader
        eyebrow={`批次 · ${fmtTime(data.created_at)} 创建`}
        title={<span className="font-mono">{shortId(data.id)}</span>}
        description={`共 ${data.submission_count} 份作业，按小组编号显示，不显示学生姓名。`}
        actions={
          <Button
            variant="primary"
            icon={running ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
            disabled={running || data.submission_count === 0}
            onClick={() => setRunOpen(true)}
          >
            {running ? "批改中" : "开始批改"}
          </Button>
        }
      />

      {data.import_errors.length > 0 && (
        <div className="mb-4">
          <Notice>
            有 {data.import_errors.length} 个文件没有通过安全检查，未能导入（第{" "}
            {data.import_errors.map((e) => e.input_index).join("、")} 个），其余已正常导入。
          </Notice>
        </div>
      )}

      <Stagger className="grid grid-cols-12 gap-4">
        <Card className="col-span-3">
          <Stat label="作业" value={<CountUp value={data.submission_count} />} sub="按小组编号显示" />
        </Card>
        <Card className="col-span-3">
          <Stat
            label="待教师处理"
            value={<CountUp value={count(["IMPORTED", "NEEDS_REVIEW", "READY_FOR_REVIEW"])} />}
            sub="包括尚未批改和等待确认的作业"
          />
        </Card>
        <Card className="col-span-3">
          <Stat label="已确认成绩" value={<CountUp value={count(["APPROVED", "EXPORTED"])} />} sub={`已导出 ${count(["EXPORTED"])} 份`} />
        </Card>
        <Card className="col-span-3">
          <Stat
            label="平均总分"
            value={data.average_total === null ? <span className="text-ink-3">待定</span> : <CountUp value={data.average_total} digits={1} />}
            sub={data.resolved_count ? `只统计总分已确定的 ${data.resolved_count} 份` : "还没有总分已确定的作业"}
          />
        </Card>

        <AnimatePresence>
          {job.data && (
            <motion.div
              key="job"
              className="col-span-12"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.4, ease }}
            >
              <JobPanel job={job.data} onClose={running ? undefined : () => setJobId(null)} />
            </motion.div>
          )}
        </AnimatePresence>

        <div className="col-span-12 mt-2">
          <Segmented
            id="batch-view"
            value={view}
            onChange={(next) => setParams({ view: next }, { replace: true })}
            options={[
              { id: "grades", label: "成绩表与排名" },
              { id: "list", label: "作业列表" },
            ]}
          />
        </div>

        {view === "grades" && (
          <>
            <div className="col-span-12">
              <GradeTable batchId={data.id} refreshKey={`${doneCount}-${jobState}`} />
            </div>
            <div className="col-span-4 col-start-9">
              <ExportPanel batch={data} pending={pendingApproval} />
            </div>
          </>
        )}

        {view === "list" && (
        <>
        <Card
          className="col-span-8"
          title="作业列表"
          actions={
            <Segmented
              id="batch-filter"
              value={filter}
              onChange={setFilter}
              options={[
                { id: "ALL", label: `全部 ${data.submissions.length}` },
                { id: "PENDING", label: `待处理 ${pendingApproval.length}` },
                { id: "DONE", label: "已确认" },
                { id: "FLAGGED", label: "需留意" },
              ]}
            />
          }
        >
          <div className="px-2 pb-2 pt-3">
            {rows.length === 0 ? (
              <Empty title="没有符合条件的作业" />
            ) : (
              <div role="table">
                <div role="row" className="grid grid-cols-[148px_108px_1fr_168px_148px_20px] items-center gap-3 px-3 pb-2 text-[11px] text-ink-3">
                  <span>小组</span>
                  <span>状态</span>
                  <span>提示</span>
                  <span>测试结果</span>
                  <span className="text-right">分数</span>
                  <span />
                </div>
                <AnimatePresence initial={false} mode="popLayout">
                  {rows.map((row) => (
                    <motion.div
                      key={row.id}
                      layout
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      transition={{ duration: 0.25, ease }}
                    >
                      <SubmissionLine row={row} cases={data.test_cases} />
                    </motion.div>
                  ))}
                </AnimatePresence>
              </div>
            )}
          </div>
        </Card>

        <div className="col-span-4 flex flex-col gap-4">
          <Card title="分数概览" hint="斜纹表示总分还没确定，只显示已确定的部分。">
            <div className="space-y-2.5 px-5 pb-5 pt-4">
              {data.submissions.map((s) => (
                <Link key={s.id} to={`/submissions/${s.id}`} className="group grid grid-cols-[88px_1fr_52px] items-center gap-3">
                  <span className="truncate text-xs text-ink-2 group-hover:text-accent" title={s.label}>{s.label}</span>
                  <Meter
                    value={s.proposed_total ?? s.resolved_points}
                    max={100}
                    partial={s.proposed_total === null}
                    tone={s.proposed_total === null ? "warn" : "accent"}
                  />
                  <span className="num text-right text-xs">
                    {s.proposed_total === null ? (
                      <span className="text-ink-3">≥ {fmtScore(s.resolved_points, 1)}</span>
                    ) : (
                      <span className="font-semibold">{fmtScore(s.proposed_total, 1)}</span>
                    )}
                  </span>
                </Link>
              ))}
            </div>
          </Card>
          <ExportPanel batch={data} pending={pendingApproval} />
        </div>
        </>
        )}
      </Stagger>

      <RunDialog
        open={runOpen}
        onOpenChange={setRunOpen}
        batch={data}
        onStarted={(started) => {
          setJobId(started.id);
          queryClient.setQueryData(["job", started.id], started);
          queryClient.invalidateQueries({ queryKey: ["overview"] });
        }}
      />
    </Page>
  );
}

function SubmissionLine({ row, cases }: { row: SubmissionRow; cases: { id: string; title: string }[] }) {
  const status = submissionStatus[row.status];
  return (
    <Link
      to={`/submissions/${row.id}`}
      role="row"
      className="group grid grid-cols-[148px_108px_1fr_168px_148px_20px] items-center gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-surface-2"
    >
      <span className="min-w-0">
        <span className="block truncate font-medium" title={row.label}>{row.label}</span>
        {row.members.length > 0 && (
          <span className="num block truncate text-[11px] text-ink-3">{row.members.map((m) => m.student_id).filter(Boolean).join(" ")}</span>
        )}
      </span>
      <span>
        <Pill tone={status.tone}>{row.busy ? "批改中" : status.label}</Pill>
      </span>
      <span className="flex min-w-0 flex-wrap gap-1">
        {row.flags.length === 0 && <span className="text-xs text-ink-3">—</span>}
        {row.flags.map((flag) => (
          <Tip key={flag} label={flagOf(flag).note || flag}>
            <span><Pill tone={flagOf(flag).tone}>{flagOf(flag).label}</Pill></span>
          </Tip>
        ))}
      </span>
      <span className="flex gap-[3px]">
        {cases.length === 0 || Object.keys(row.tests).length === 0 ? (
          <span className="text-xs text-ink-3">尚未批改</span>
        ) : (
          cases.map((c) => {
            const state = row.tests[c.id] as TestStatus | undefined;
            const tone = state ? testStatus[state].tone : "idle";
            return (
              <Tip key={c.id} label={`${c.id} · ${state ? testStatus[state].label : "无记录"}`}>
                <span
                  className="h-4 w-[15px] rounded-[4px]"
                  style={{
                    background: `color-mix(in oklab, ${toneVar[tone]} ${state === "PASS" ? 70 : state ? 90 : 25}%, transparent)`,
                  }}
                />
              </Tip>
            );
          })
        )}
      </span>
      <span className="num text-right">
        {row.proposed_total === null ? (
          <>
            <span className="text-ink-2">待定</span>
            <span className="ml-1.5 text-[11px] text-ink-3">
              {row.unresolved_items ? `${row.unresolved_items} 项待评` : "未评分"}
            </span>
          </>
        ) : (
          <span className="text-[15px] font-semibold">{fmtScore(row.proposed_total)}</span>
        )}
      </span>
      <ChevronRight size={15} className="text-ink-3 transition-transform group-hover:translate-x-0.5 group-hover:text-ink" />
    </Link>
  );
}

function JobPanel({ job, onClose }: { job: Job; onClose?: () => void }) {
  const done = job.submissions.filter((s) => s.state === "done" || s.state === "error").length;
  const active = job.state === "queued" || job.state === "running";
  return (
    <Card
      rise={false}
      className={clsx(active && "border-accent/40")}
      title={
        <span className="flex items-center gap-2">
          {active && (
            <span className="relative flex size-2">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-60" />
              <span className="relative inline-flex size-2 rounded-full bg-accent" />
            </span>
          )}
          {active ? "正在批改" : job.state === "done" ? "本次批改已完成" : "本次批改已结束"}
          <span className="num font-normal text-ink-3">{done} / {job.submissions.length}</span>
        </span>
      }
      hint={
        <>
          作业逐份处理；内容没有变化的步骤会直接沿用上次结果。
          {job.options.offline && " 本次没有使用 AI。"}
          {job.options.from_stage && ` 从“${stageLabel[job.options.from_stage]}”这一步起重新处理。`}
          {job.options.force && " 全部步骤重新处理。"}
        </>
      }
      actions={onClose && <Button size="sm" variant="ghost" onClick={onClose}>收起</Button>}
    >
      <div className="grid grid-cols-2 gap-x-8 gap-y-3 px-5 pb-5 pt-4">
        {job.submissions.map((s) => (
          <div key={s.id} className="grid grid-cols-[96px_1fr_64px] items-start gap-3">
            <span className="truncate pt-px text-[13px] font-medium" title={s.label}>{s.label}</span>
            <StageTrack stages={s.stages} />
            <span className="text-right text-[11px] text-ink-3">
              {s.state === "queued" && "排队"}
              {s.state === "running" && <span className="text-ink">进行中</span>}
              {s.state === "done" && "完成"}
              {s.state === "error" && "未处理完"}
            </span>
          </div>
        ))}
      </div>
      {job.error && (
        <div className="px-5 pb-5">
          <Notice>有作业没有处理完，这不是学生程序的问题，重新点“开始批改”即可继续。</Notice>
        </div>
      )}
    </Card>
  );
}

function RunDialog({
  open,
  onOpenChange,
  batch,
  onStarted,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  batch: BatchDetail;
  onStarted: (job: Job) => void;
}) {
  const [mode, setMode] = useState<"resume" | "from" | "force">("resume");
  const [stage, setStage] = useState("review");
  const [offline, setOffline] = useState(false);
  const locked = batch.submissions.filter((s) => ["APPROVED", "EXPORTED"].includes(s.status)).length;
  const run = useMutation({
    mutationFn: () =>
      post<Job>(`/batches/${batch.id}/run`, {
        offline,
        force: mode === "force",
        from_stage: mode === "from" ? stage : null,
      }),
    onSuccess: (job) => {
      onStarted(job);
      onOpenChange(false);
    },
  });
  const options = [
    { id: "resume" as const, title: "继续批改", note: "已经完成的步骤不重复，只处理还没完成的部分。推荐。" },
    { id: "from" as const, title: "从某一步重新开始", note: "选中的步骤和它之后的步骤全部重新处理。" },
    { id: "force" as const, title: "全部重新批改", note: "所有步骤从头再来，耗时最长。" },
  ];
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="开始批改"
      description="系统会在隔离、断网的环境里用源码重新编译并运行学生程序；压缩包里自带的脚本和程序不会被运行。"
    >
      <div className="space-y-2">
        {options.map((option) => (
          <button
            key={option.id}
            onClick={() => setMode(option.id)}
            className={clsx(
              "block w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
              mode === option.id ? "border-accent bg-accent-soft" : "border-line bg-surface-2 hover:border-line-strong",
            )}
          >
            <div className="flex items-center gap-2 text-[13px] font-medium">
              {option.id !== "resume" && <RotateCw size={13} />}
              {option.title}
            </div>
            <div className="mt-0.5 text-xs text-ink-3">{option.note}</div>
            {option.id === "from" && mode === "from" && (
              <div className="mt-2.5">
                <Segmented
                  id="run-stage"
                  value={stage}
                  onChange={setStage}
                  options={Object.entries(stageLabel).map(([id, label]) => ({ id, label }))}
                />
              </div>
            )}
          </button>
        ))}
      </div>
      <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-lg border border-line px-3 py-2.5">
        <input
          type="checkbox"
          checked={offline}
          onChange={(e) => setOffline(e.target.checked)}
          className="mt-0.5 accent-[var(--accent)]"
        />
        <span>
          <span className="block text-[13px] font-medium">不使用 AI</span>
          <span className="block text-xs text-ink-3">
            只整理材料并尝试编译；程序怎么操作、报告写得如何都留给教师查看。
          </span>
        </span>
      </label>
      {!offline && (
        <p className="mt-3 text-xs text-ink-3">
          作业内容会发送给 AI 模型分析；发送前姓名、学号和文件名都会替换成编号。
        </p>
      )}
      {locked > 0 && mode !== "resume" && (
        <div className="mt-3">
          <Notice>其中 {locked} 份成绩已确认，不会重新批改；需要的话请先撤销确认。</Notice>
        </div>
      )}
      {run.error && <div className="mt-3"><ErrorNote error={run.error} /></div>}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
        <Button variant="primary" icon={<Play size={15} />} loading={run.isPending} onClick={() => run.mutate()}>
          开始
        </Button>
      </div>
    </Dialog>
  );
}

function ExportPanel({ batch, pending }: { batch: BatchDetail; pending: SubmissionRow[] }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const exporting = useMutation({
    mutationFn: () => post<ExportFile[]>(`/batches/${batch.id}/export`, { format: "all" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["batch", batch.id] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      toast("ok", "成绩表和报告已生成");
    },
  });
  const blocked = batch.submission_count === 0;
  return (
    <Card title="导出成绩" hint="随时可以导出；成绩表里会注明每份作业是否已确认、还有几项未评。">
      <div className="space-y-3 px-5 pb-5 pt-4">
        {pending.length > 0 && (
          <div className="rounded-lg border border-line bg-surface-2 px-3 py-2.5 text-xs text-ink-2">
            提醒：还有 <span className="num font-semibold text-ink">{pending.length}</span> 份成绩未确认，可以先导出，也可以点开查看：
            <span className="mt-1.5 flex flex-wrap gap-1">
              {pending.map((s) => (
                <Link key={s.id} to={`/submissions/${s.id}`} className="rounded-md border border-line px-1.5 py-0.5 hover:border-accent hover:text-accent">
                  {s.label}
                </Link>
              ))}
            </span>
          </div>
        )}
        <Button
          className="w-full"
          variant={blocked ? "secondary" : "primary"}
          icon={<FileDown size={15} />}
          disabled={blocked}
          loading={exporting.isPending}
          onClick={() => exporting.mutate()}
        >
          导出成绩表和报告
        </Button>
        {exporting.error && <ErrorNote error={exporting.error} />}
        {batch.exports.length > 0 && (
          <ul className="max-h-48 space-y-0.5 overflow-y-auto">
            {batch.exports.map((file) => (
              <li key={file.name}>
                <button
                  onClick={() =>
                    download(`/batches/${batch.id}/export/${encodeURIComponent(file.name)}`, file.name).catch((e) =>
                      toast("error", e.message),
                    )
                  }
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs hover:bg-surface-2"
                >
                  <Download size={13} className="text-ink-3" />
                  <span className="min-w-0 flex-1 truncate font-mono">{file.name}</span>
                  <span className="num text-ink-3">{fmtBytes(file.size)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
