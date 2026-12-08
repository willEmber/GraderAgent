import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ChevronRight, Download, FileArchive, FileDown, FileStack, Loader2, Play, RotateCw, Trash2, UploadCloud, X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { type DragEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { CountUp, Meter, StageTrack, Stat } from "../components/charts";
import {
  Button, Card, Dialog, ease, Empty, ErrorNote, Input, Notice, Page, PageHeader, Pill, Segmented, Skeleton, Stagger, Tip, useToast,
} from "../components/ui";
import {
  type BatchDetail, type BatchSummary, download, type ExportFile, get, type Homework, type Job, post, put, type SubmissionRow,
  type SubmissionStatus, type TestStatus, upload,
} from "../lib/api";
import {
  averageHint, flagOf, fmtBytes, fmtScore, stageLabel, submissionStatus, testStatus, toneVar,
} from "../lib/format";

import { GradeTable } from "./GradeTable";

type Filter = "ALL" | "PENDING" | "DONE" | "FLAGGED" | SubmissionStatus;
const FILTERS: string[] = ["PENDING", "DONE", "FLAGGED", ...Object.keys(submissionStatus)];

const batchKey = (id: string) => ["batch", id];
const LOCKED = ["APPROVED", "EXPORTED"];
const ROW = "grid grid-cols-[18px_148px_108px_1fr_168px_132px_56px] items-center gap-3";

export function HomeworkPage() {
  const { id } = useParams();
  if (id) return <BatchPage key={id} id={id} />;
  return <BatchDirectory />;
}

function BatchDirectory() {
  const batches = useQuery({ queryKey: ["batches"], queryFn: () => get<BatchSummary[]>("/batches") });
  return <Page>
    <PageHeader eyebrow="作业管理" title="收件批次" actions={<Link to="/tasks"><Button variant="primary">前往作业库</Button></Link>} />
    {batches.error ? <ErrorNote error={batches.error} /> : batches.isPending ? <Skeleton className="h-80" /> :
      <Card><div className="space-y-2 p-5">
        {!batches.data?.length && <Empty title="还没有收件批次">在作业库选定发布版本并创建批次。</Empty>}
        {batches.data?.map((batch) =>
          <Link key={batch.id} to={`/batches/${batch.id}`} className="flex items-center justify-between rounded-lg border border-line p-3 text-sm hover:border-accent">
            <div><div className="font-medium">{batch.version.title} · {batch.name}</div><span className="text-xs text-ink-3">{batch.version.version} · 满分 {batch.version.max_points}</span></div>
            <span className="flex items-center gap-2 text-xs text-ink-3">{batch.submission_count} 份<ChevronRight size={14} /></span>
          </Link>)}
      </div></Card>}
  </Page>;
}

function BatchPage({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [jobId, setJobId] = useState<string | null>(null);
  // "all" 表示批改全部作业，某一行表示只重新批改这一份。
  const [runFor, setRunFor] = useState<SubmissionRow | "all" | null>(null);
  const [uploading, setUploading] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [doomed, setDoomed] = useState<SubmissionRow[]>([]);
  const [params, setParams] = useSearchParams();
  const chosen = params.get("view");
  // 筛选条件放在地址里，总览页的统计数字可以直接链到筛好的列表。
  const wanted = params.get("filter") ?? "";
  const filter: Filter = FILTERS.includes(wanted) ? (wanted as Filter) : "ALL";
  const setFilter = (next: Filter) =>
    setParams({ view: "list", ...(next === "ALL" ? {} : { filter: next }) }, { replace: true });

  const home = useQuery({ queryKey: batchKey(id), queryFn: () => get<BatchDetail>(`/batches/${id}`) });
  const batch = home.data ?? null;
  const choose = useMutation({
    mutationFn: (submission: string) => put<BatchDetail>(`/batches/${id}/active-submission`, { submission_id: submission }),
    onSuccess: (updated) => {
      queryClient.setQueryData(batchKey(id), updated);
      queryClient.invalidateQueries({ queryKey: ["grades"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      toast("ok", "已切换用于出分的提交");
    },
    onError: (error) => toast("error", error.message),
  });
  const activeJob = jobId ?? batch?.active_job ?? null;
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
    queryClient.invalidateQueries({ queryKey: ["batch"] });
    if (jobState === "done" || jobState === "error") {
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      if (jobState === "done") toast("ok", "作业已批改完成");
      else toast("ok", "本次批改已结束，个别作业没有处理完，可以稍后重新批改");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doneCount, jobState]);

  const rows = useMemo(() => {
    const all = batch?.submissions ?? [];
    if (filter === "PENDING") return all.filter((s) => !LOCKED.includes(s.status));
    if (filter === "DONE") return all.filter((s) => LOCKED.includes(s.status));
    if (filter === "FLAGGED") return all.filter((s) => s.flags.length);
    if (filter !== "ALL") return all.filter((s) => s.status === filter);
    return all;
  }, [batch, filter]);

  // 已有批改结果时默认直接显示成绩表；还没批改时显示作业列表。
  const view =
    chosen === "grades" || chosen === "list"
      ? chosen
      : batch?.submissions.some((s) => s.status !== "IMPORTED")
        ? "grades"
        : "list";

  if (home.error) return <Page><ErrorNote error={home.error} /></Page>;
  if (!home.data)
    return (
      <Page>
        <Skeleton className="mb-7 h-12 w-72" />
        <Skeleton className="h-96" />
      </Page>
    );

  const uploadDialog = <UploadDialog batch={home.data} open={uploading} onOpenChange={setUploading} />;
  const uploadButton = (variant: "primary" | "secondary") => (
    <Button variant={variant} icon={<UploadCloud size={15} />} onClick={() => setUploading(true)}>
      上传作业
    </Button>
  );

  if (!batch || batch.submission_count === 0)
    return (
      <Page>
        <PageHeader eyebrow="收件批次" title={home.data.name} description={batchDescription(home.data)}
          actions={<Link to={`/tasks/${home.data.version.task_id}`}><Button variant="secondary">返回作业</Button></Link>} />
        <Card rise={false}>
          <Empty icon={<FileStack size={20} />} title="这个批次还没有提交" action={uploadButton("primary")}>
            每个文件是一份提交。多份材料可以放在一个 ZIP 里。
          </Empty>
        </Card>
        {uploadDialog}
      </Page>
    );

  const data = batch;
  const count = (keys: SubmissionStatus[]) => keys.reduce((n, k) => n + (data.status_counts[k] ?? 0), 0);
  const running = jobState === "queued" || jobState === "running";
  const pendingApproval = data.submissions.filter((s) => s.active && !LOCKED.includes(s.status));
  const chosenRows = data.submissions.filter((s) => picked.includes(s.id));
  const toggle = (id: string) =>
    setPicked((list) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]));
  const allPicked = rows.length > 0 && rows.every((r) => picked.includes(r.id));

  return (
    <Page>
      <PageHeader
        eyebrow="作业管理"
        title={data.name}
        description={batchDescription(data)}
        actions={
          <div className="flex gap-2">
            <Link to={`/tasks/${data.version.task_id}`}><Button variant="ghost">返回作业</Button></Link>
            {uploadButton("secondary")}
            <Button
              variant="primary"
              icon={running ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
              disabled={running}
              onClick={() => setRunFor("all")}
            >
              {running ? "批改中" : "开始批改"}
            </Button>
          </div>
        }
      />

      <Stagger className="grid grid-cols-12 gap-4">
        <Card className="col-span-3">
          <Stat label="作业" value={<CountUp value={data.submission_count} />} sub={data.submission_mode === "group" ? "小组提交" : "个人提交"} />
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
            label={data.provisional_count ? "平均总分（暂计）" : "平均总分"}
            value={data.average_total === null ? <span className="text-ink-3">待定</span> : <CountUp value={data.average_total} digits={1} />}
            sub={averageHint(data.average_count, data.provisional_count)}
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
              <GradeTable batchId={data.id} refreshKey={`${doneCount}-${jobState}-${data.submission_count}`} />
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
          hint={
            chosenRows.length > 0 && (
              <span className="flex items-center gap-2 text-ink-2">
                已选 {chosenRows.length} 份
                <Button size="sm" variant="danger" icon={<Trash2 size={13} />} onClick={() => setDoomed(chosenRows)}>
                  删除所选
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setPicked([])}>取消选择</Button>
              </span>
            )
          }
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
                ...(filter in submissionStatus
                  ? [{ id: filter, label: `${submissionStatus[filter as SubmissionStatus].label} ${rows.length}` }]
                  : []),
              ]}
            />
          }
        >
          <div className="px-2 pb-2 pt-3">
            {rows.length === 0 ? (
              <Empty title="没有符合条件的作业" />
            ) : (
              <div role="table">
                <div role="row" className={clsx(ROW, "px-3 pb-2 text-[11px] text-ink-3")}>
                  <input
                    type="checkbox"
                    aria-label="全选"
                    checked={allPicked}
                    onChange={() => setPicked(allPicked ? [] : rows.map((r) => r.id))}
                    className="accent-[var(--accent)]"
                  />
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
                      <SubmissionLine
                        row={row}
                        cases={data.test_cases}
                        picked={picked.includes(row.id)}
                        onPick={() => toggle(row.id)}
                        onRerun={running ? undefined : () => setRunFor(row)}
                        onSelect={!row.active && row.owner_key && !running && !choose.isPending ? () => choose.mutate(row.id) : undefined}
                        onDelete={() => setDoomed([row])}
                      />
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
              {data.submissions.filter((s) => s.active).map((s) => (
                <Link key={s.id} to={`/submissions/${s.id}`} className="group grid grid-cols-[88px_1fr_52px] items-center gap-3">
                  <span className="truncate text-xs text-ink-2 group-hover:text-accent" title={s.label}>{s.label}</span>
                  <Meter
                    value={s.proposed_total ?? s.resolved_points}
                    max={data.version.max_points}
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

      {uploadDialog}
      <DeleteDialog
        rows={doomed}
        onClose={() => setDoomed([])}
        onDeleted={() => {
          setPicked([]);
          // 进度面板里可能还列着刚删掉的作业，批改已结束时一并收起。
          if (!running) setJobId(null);
        }}
      />
      <RunDialog
        open={runFor !== null}
        onOpenChange={(open) => !open && setRunFor(null)}
        batch={data}
        only={runFor === "all" ? null : runFor}
        onStarted={(started) => {
          setJobId(started.id);
          queryClient.setQueryData(["job", started.id], started);
          queryClient.invalidateQueries({ queryKey: ["overview"] });
        }}
      />
    </Page>
  );
}

function SubmissionLine({
  row,
  cases,
  picked,
  onPick,
  onRerun,
  onSelect,
  onDelete,
}: {
  row: SubmissionRow;
  cases: { id: string; title: string }[];
  picked: boolean;
  onPick: () => void;
  onRerun?: () => void;
  onSelect?: () => void;
  onDelete: () => void;
}) {
  const navigate = useNavigate();
  const status = submissionStatus[row.status];
  return (
    <div
      role="row"
      onClick={() => navigate(`/submissions/${row.id}`)}
      className={clsx(
        ROW,
        "group cursor-pointer rounded-lg px-3 py-2.5 transition-colors hover:bg-surface-2",
        picked && "bg-accent-soft",
      )}
    >
      <input
        type="checkbox"
        aria-label={`选择 ${row.label}`}
        checked={picked}
        onClick={(e) => e.stopPropagation()}
        onChange={onPick}
        className="accent-[var(--accent)]"
      />
      <span className="min-w-0">
        <Link
          to={`/submissions/${row.id}`}
          onClick={(e) => e.stopPropagation()}
          className="block truncate font-medium group-hover:text-accent"
          title={row.label}
        >
          {row.label}
        </Link>
        {row.members.length > 0 && (
          <span className="num block truncate text-[11px] text-ink-3">{row.members.map((m) => m.student_id).filter(Boolean).join(" ")}</span>
        )}
        {!row.active && <div className="mt-1 text-[11px] text-ink-3">
          其他修订 {onSelect && <button type="button" className="ml-1 font-medium text-accent hover:underline"
            onClick={(e) => { e.stopPropagation(); onSelect(); }}>用于出分</button>}
        </div>}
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
      <span className="flex items-center justify-end gap-0.5" onClick={(e) => e.stopPropagation()}>
        <Tip label={LOCKED.includes(row.status) ? "成绩已确认，撤销确认后才能重新批改" : "重新批改这一份"}>
          <button
            aria-label="重新批改"
            disabled={!onRerun || row.busy || LOCKED.includes(row.status)}
            onClick={onRerun}
            className="grid size-6 place-items-center rounded-md text-ink-3 hover:bg-surface hover:text-ink disabled:pointer-events-none disabled:opacity-40"
          >
            <RotateCw size={13} />
          </button>
        </Tip>
        <Tip label={row.busy ? "正在批改，结束后才能删除" : "删除这份作业"}>
          <button
            aria-label="删除"
            disabled={row.busy}
            onClick={onDelete}
            className="grid size-6 place-items-center rounded-md text-ink-3 hover:bg-bad/10 hover:text-bad disabled:pointer-events-none disabled:opacity-40"
          >
            <Trash2 size={13} />
          </button>
        </Tip>
        <ChevronRight size={15} className="text-ink-3" />
      </span>
    </div>
  );
}

function batchDescription(batch: BatchDetail) {
  return `${batch.version.title} · ${batch.version.version} · 满分 ${batch.version.max_points} 分`;
}

function UploadDialog({ batch, open, onOpenChange }: { batch: BatchDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [allowDuplicate, setAllowDuplicate] = useState(false);
  const [owners, setOwners] = useState<Record<string, string>>({});
  const keys = useRef(new WeakMap<File, string>());
  const extensions = ["zip", ...batch.document_formats];
  const keyFor = (file: File) => file.name + file.size;

  const add = (list: FileList | File[]) => {
    const accepted = Array.from(list).filter((f) => extensions.includes(f.name.split(".").pop()?.toLowerCase() ?? ""));
    accepted.forEach((file) => keys.current.set(file, Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-")));
    if (accepted.length < Array.from(list).length) toast("error", `此批次接收 ${extensions.join("、")} 文件`);
    setFiles((current) => [
      ...current,
      ...accepted.filter((f) => !current.some((c) => c.name === f.name && c.size === f.size)),
    ]);
  };

  const send = useMutation({
    mutationFn: () => {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      form.set("metadata", JSON.stringify(files.map((file) => ({
        upload_key: keys.current.get(file), owner_key: owners[keyFor(file)]?.trim() || null, allow_duplicate: allowDuplicate,
      }))));
      return upload<Homework>(`/batches/${batch.id}/submissions`, form);
    },
    onSuccess: (result) => {
      queryClient.setQueryData(batchKey(batch.id), result.batch);
      queryClient.invalidateQueries({ queryKey: ["batches"] });
      queryClient.invalidateQueries({ queryKey: ["task-batches", batch.version.task_id] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      const outcomes = result.outcomes ?? [];
      const names = (kind: string) => files.filter((_, i) => outcomes[i]?.outcome === kind).map((f) => f.name);
      const added = outcomes.filter((o) => o.outcome === "added");
      const unsafe = added.filter((o) => o.unsafe).length;
      const parts = [`新增 ${added.length} 份作业`];
      if (unsafe) parts.push(`其中 ${unsafe} 份没有通过安全检查，需要查看`);
      if (names("duplicate").length) parts.push(`已存在、已跳过：${names("duplicate").join("、")}`);
      if (names("rejected").length) parts.push(`未能导入：${files.flatMap((f, i) => {
        const outcome = outcomes[i];
        return outcome?.outcome === "rejected" ? [`${f.name}${outcome.reason ? `（${outcome.reason}）` : ""}`] : [];
      }).join("、")}`);
      toast(names("rejected").length ? "error" : "ok", parts.join("；"));
      setFiles([]);
      setOwners({});
      onOpenChange(false);
    },
  });

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    add(event.dataTransfer.files);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="上传作业"
      description={`${batchDescription(batch)} · ${batch.name}`}
      width={560}
    >
      <div className="space-y-5">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
          onClick={() => input.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
          className={clsx(
            "flex cursor-pointer flex-col items-center rounded-xl border border-dashed px-6 py-8 text-center transition-colors",
            over ? "border-accent bg-accent-soft" : "border-line-strong hover:bg-surface-2",
          )}
        >
          <motion.div animate={{ y: over ? -4 : 0 }} className="text-ink-3">
            <UploadCloud size={26} strokeWidth={1.5} />
          </motion.div>
          <div className="mt-2 text-[13px] font-medium">拖入文件，或点击选择</div>
          <div className="mt-0.5 text-xs text-ink-3">{extensions.map((ext) => ext.toUpperCase()).join("、")} · 每个文件是一份提交</div>
          <input
            ref={input}
            type="file"
            accept={extensions.map((ext) => `.${ext}`).join(",")}
            multiple
            hidden
            onChange={(e) => {
              if (e.target.files) add(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {files.length > 0 && (
          <ul className="max-h-40 space-y-1 overflow-y-auto">
            <AnimatePresence initial={false}>
              {files.map((file) => (
                <motion.li
                  key={file.name + file.size}
                  layout
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  className="flex items-center gap-2 overflow-hidden rounded-lg bg-surface-2 px-2.5 text-[13px]"
                >
                  <FileArchive size={14} className="shrink-0 text-ink-3" />
                  <span className="min-w-0 flex-1 truncate py-1.5">{file.name}</span>
                  <span className="num text-xs text-ink-3">{fmtBytes(file.size)}</span>
                  <Input aria-label={`${file.name} 提交人`} className="my-1 w-28" placeholder="学号或组号（选填）"
                    maxLength={100} value={owners[keyFor(file)] ?? ""} onChange={(e) => setOwners({ ...owners, [keyFor(file)]: e.target.value })} />
                  <button
                    aria-label="移除"
                    onClick={() => setFiles((list) => list.filter((f) => f !== file))}
                    className="text-ink-3 hover:text-ink"
                  >
                    <X size={14} />
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        )}

        <label className="flex items-center gap-2 text-xs text-ink-2">
          <input type="checkbox" checked={allowDuplicate} onChange={(e) => setAllowDuplicate(e.target.checked)} />
          将没有提交人编号的同内容文件作为独立提交
        </label>
        {send.error && <ErrorNote error={send.error} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
          <Button variant="primary" loading={send.isPending} disabled={files.length === 0} onClick={() => send.mutate()}>
            上传 {files.length || ""} 个文件
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function DeleteDialog({
  rows,
  onClose,
  onDeleted,
}: {
  rows: SubmissionRow[];
  onClose: () => void;
  onDeleted: () => void;
}) {
  const toast = useToast();
  const queryClient = useQueryClient();
  const confirmed = rows.filter((r) => LOCKED.includes(r.status)).length;
  const remove = useMutation({
    mutationFn: async () => {
      // 逐份删除；中途出错时，已删掉的不会恢复，列表会按实际情况刷新。
      for (const row of rows) await post<Homework>(`/submissions/${row.id}/delete`);
    },
    onSuccess: () => {
      toast("ok", `已删除 ${rows.length} 份作业`);
      onDeleted();
      onClose();
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["batch"] });
      queryClient.invalidateQueries({ queryKey: ["grades"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  return (
    <Dialog
      open={rows.length > 0}
      onOpenChange={(open) => !open && !remove.isPending && onClose()}
      title={`删除 ${rows.length} 份作业`}
      description="删除后无法恢复：压缩包、批改结果、教师改分和操作记录都会一并清除，之前导出的成绩表也会作废，需要重新导出。"
    >
      <ul className="max-h-40 space-y-1 overflow-y-auto">
        {rows.map((row) => (
          <li key={row.id} className="flex items-center justify-between gap-3 rounded-lg bg-surface-2 px-2.5 py-1.5 text-[13px]">
            <span className="min-w-0 truncate">{row.label}</span>
            <Pill tone={submissionStatus[row.status].tone}>{submissionStatus[row.status].label}</Pill>
          </li>
        ))}
      </ul>
      {confirmed > 0 && (
        <div className="mt-3">
          <Notice>其中 {confirmed} 份的成绩已经确认，删除后这些成绩也不再保留。</Notice>
        </div>
      )}
      {remove.error && <div className="mt-3"><ErrorNote error={remove.error} /></div>}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="ghost" disabled={remove.isPending} onClick={onClose}>取消</Button>
        <Button variant="danger" icon={<Trash2 size={15} />} loading={remove.isPending} onClick={() => remove.mutate()}>
          删除
        </Button>
      </div>
    </Dialog>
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
  only,
  onStarted,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  batch: BatchDetail;
  only: SubmissionRow | null;
  onStarted: (job: Job) => void;
}) {
  const [mode, setMode] = useState<"resume" | "from" | "force">("resume");
  const [stage, setStage] = useState(batch.stages.includes("review") ? "review" : batch.stages.at(-1) ?? "index");
  const [offline, setOffline] = useState(false);
  const locked = only ? 0 : batch.submissions.filter((s) => LOCKED.includes(s.status)).length;
  const run = useMutation({
    mutationFn: () =>
      post<Job>(`/batches/${batch.id}/run`, {
        offline,
        only: only?.id ?? null,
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
      title={only ? `重新批改：${only.label}` : "开始批改"}
      description={batch.version.runner === "materials" ? "按发布版本整理材料和评分。" : "程序会在隔离环境中编译并运行。"}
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
                  options={batch.stages.map((id) => ({ id, label: stageLabel[id] ?? id }))}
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
            材料评阅等待教师，确定性测试按所选方式执行。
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
  const approved = batch.submissions.filter((s) => s.active && LOCKED.includes(s.status));
  const exporting = useMutation({
    mutationFn: (purpose: "draft" | "official") => post<ExportFile[]>(`/batches/${batch.id}/export`, {
      format: "all", purpose, ...(purpose === "official" && pending.length ? { submissions: approved.map((s) => s.id) } : {}),
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["batch"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      toast("ok", "成绩表和报告已生成");
    },
  });
  const blocked = batch.submission_count === 0;
  return (
    <Card title="导出成绩" hint="草稿可随时导出。正式导出需要教师确认所选成绩。">
      <div className="space-y-3 px-5 pb-5 pt-4">
        {pending.length > 0 && (
          <div className="rounded-lg border border-line bg-surface-2 px-3 py-2.5 text-xs text-ink-2">
            提醒：还有 <span className="num font-semibold text-ink">{pending.length}</span> 份成绩未确认，可以点开复核。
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
          onClick={() => exporting.mutate("draft")}
        >
          导出草稿
        </Button>
        <Button className="w-full" variant="secondary" icon={<FileDown size={15} />}
          disabled={!approved.length || exporting.isPending} onClick={() => exporting.mutate("official")}>
          {pending.length ? `正式导出已确认的 ${approved.length} 份` : "导出正式成绩"}
        </Button>
        {exporting.error && <ErrorNote error={exporting.error} />}
        {batch.exports.length > 0 && (
          <ul className="max-h-48 space-y-0.5 overflow-y-auto">
            {batch.exports.map((file) => (
              <li key={file.name}>
                <button
                  onClick={() =>
                    download(file.export_id ? `/batches/${batch.id}/exports/${file.export_id}/${encodeURIComponent(file.name)}` : `/batches/${batch.id}/export/${encodeURIComponent(file.name)}`, file.name).catch((e) =>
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
