import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { FileText, Info } from "lucide-react";
import { useMemo, useState } from "react";
import { AuditList } from "../../components/AuditList";
import { CodeView } from "../../components/CodeView";
import { Empty, ErrorNote, Notice, Pill, Segmented, Skeleton, Tag } from "../../components/ui";
import {
  type AdapterPlan, type ArtifactBody, type ArtifactMeta, type AuditEvent, type Evidence, get, type PlanAction, type StageRun, type SubmissionDetail,
} from "../../lib/api";
import { fmtTime, roleLabel, stageLabel, strengthInfo } from "../../lib/format";
import { CitationChip, EvidenceChip, useWorkbenchNav } from "./shared";

/* ---------- 证据 ---------- */

const strengthMark: Record<string, string> = {
  direct: "bg-good",
  indirect: "bg-[repeating-linear-gradient(135deg,var(--info)_0_2px,transparent_2px_4px)] ring-1 ring-inset ring-info",
  asserted: "ring-1 ring-inset ring-ink-3",
};

export function EvidenceTab({ data }: { data: SubmissionDetail }) {
  const [filter, setFilter] = useState<"all" | "direct" | "indirect" | "asserted">("all");
  const runTests = useMemo(
    () => new Map(data.teacher_tests.flatMap((t) => t.run_ids.map((run) => [run, t.id] as const))),
    [data.teacher_tests],
  );
  const used = useMemo(() => {
    const map = new Map<string, string[]>();
    data.scores.forEach((s) => s.evidence_refs.forEach((ref) => map.set(ref, [...(map.get(ref) ?? []), s.title])));
    return map;
  }, [data.scores]);
  // 自报材料单独补入列表，强度固定为 asserted。
  const all: Evidence[] = useMemo(
    () => [
      ...data.evidence,
      ...data.student_claims.map((c) => ({
        id: `claim:${c.artifact}`,
        kind: "log",
        path: c.artifact,
        strength: "asserted" as const,
        content_excerpt: c.excerpt,
      })),
    ],
    [data],
  );
  const counts = (key: string) => all.filter((e) => e.strength === key).length;
  const rows = filter === "all" ? all : all.filter((e) => e.strength === filter);

  return (
    <div className="card">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-4">
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-2">
          {Object.entries(strengthInfo).map(([key, info]) => (
            <span key={key} className="flex items-center gap-1.5">
              <span className={clsx("size-2.5 rounded-[3px]", strengthMark[key])} />
              <span className="font-medium text-ink">{info.label}</span>
              <span className="text-ink-3">{info.note}</span>
            </span>
          ))}
        </div>
        <Segmented
          id="evidence-filter"
          value={filter}
          onChange={setFilter}
          options={[
            { id: "all", label: `全部 ${all.length}` },
            { id: "direct", label: `直接 ${counts("direct")}` },
            { id: "indirect", label: `间接 ${counts("indirect")}` },
            { id: "asserted", label: `自述 ${counts("asserted")}` },
          ]}
        />
      </div>
      <div className="mt-3 border-t border-line">
        {rows.length === 0 && <Empty title="没有这一强度的证据" />}
        {rows.map((evidence) => (
          <div key={evidence.id} className="grid grid-cols-[72px_1fr_220px] items-start gap-4 border-b border-line px-5 py-3 last:border-b-0">
            <span className="flex items-center gap-1.5 pt-0.5 text-xs">
              <span className={clsx("size-2.5 rounded-[3px]", strengthMark[evidence.strength])} />
              {strengthInfo[evidence.strength]?.label ?? evidence.strength}
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Tag>{roleLabel[evidence.kind] ?? (evidence.kind === "run" ? "运行记录" : evidence.kind === "teacher_input" ? "教师输入" : evidence.kind)}</Tag>
                <EvidenceChip evidence={evidence} tests={runTests} />
              </div>
              {evidence.content_excerpt && (
                <pre className="mt-1.5 max-h-16 overflow-hidden whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed text-ink-3">
                  {evidence.content_excerpt}
                </pre>
              )}
            </div>
            <div className="text-right text-[11px] text-ink-3">
              {used.get(evidence.id)?.length ? `用于：${[...new Set(used.get(evidence.id))].join("、")}` : "未被评分项引用"}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------- 材料 ---------- */

export function MaterialsTab({ data }: { data: SubmissionDetail }) {
  const nav = useWorkbenchNav();
  const id = data.submission_id;
  const list = useQuery({
    queryKey: ["artifacts", id],
    queryFn: () => get<ArtifactMeta[]>(`/submissions/${id}/artifacts`),
  });
  const selected = nav.artifact ?? list.data?.find((a) => a.role === "source")?.alias ?? list.data?.[0]?.alias ?? null;
  const body = useQuery({
    queryKey: ["artifact", id, selected],
    queryFn: () => get<ArtifactBody>(`/submissions/${id}/artifacts/${encodeURIComponent(selected!)}`),
    enabled: Boolean(selected),
    staleTime: 60_000,
  });
  const meta = list.data?.find((a) => a.alias === selected);
  const highlight = useMemo(() => {
    const match = /^(\d+)-(\d+)$/.exec(nav.lines ?? "");
    return match ? ([Number(match[1]), Number(match[2])] as [number, number]) : null;
  }, [nav.lines]);
  const citations = useMemo(
    () =>
      data.findings
        .flatMap((f) => f.citations)
        .filter((c) => c.artifact === selected)
        .filter((c, i, all) => all.findIndex((x) => x.start_line === c.start_line && x.end_line === c.end_line) === i),
    [data.findings, selected],
  );
  const groups = useMemo(() => {
    const map = new Map<string, ArtifactMeta[]>();
    (list.data ?? []).forEach((a) => map.set(a.role, [...(map.get(a.role) ?? []), a]));
    const order = ["source", "report", "ai_record", "build", "log", "data", "model", "image", "binary", "other"];
    return [...map.entries()].sort((a, b) => order.indexOf(a[0]) - order.indexOf(b[0]));
  }, [list.data]);

  if (list.error) return <ErrorNote error={list.error} />;
  if (!list.data) return <Skeleton className="h-96" />;
  if (list.data.length === 0)
    return <div className="card"><Empty icon={<FileText size={20} />} title="尚未索引材料">运行批改后，这里按代号列出提交中的全部文件。</Empty></div>;

  return (
    <div className="grid grid-cols-[280px_1fr] gap-4">
      <nav className="card max-h-[720px] self-start overflow-y-auto p-2">
        {groups.map(([role, artifacts]) => (
          <div key={role} className="mb-2 last:mb-0">
            <div className="eyebrow px-2.5 py-1.5">{roleLabel[role] ?? role} · {artifacts.length}</div>
            {artifacts.map((artifact) => (
              <button
                key={artifact.alias}
                onClick={() => nav.openArtifact(artifact.alias)}
                className={clsx(
                  "block w-full rounded-lg px-2.5 py-1.5 text-left transition-colors",
                  artifact.alias === selected ? "bg-accent-soft" : "hover:bg-surface-2",
                )}
              >
                <div className="truncate text-[13px]" title={artifact.path}>{artifact.path.split("/").pop()}</div>
                <div className="flex items-center justify-between font-mono text-[11px] text-ink-3">
                  <span>{artifact.alias}</span>
                  <span className="num">{artifact.lines ? `${artifact.lines} 行` : "未抽取文本"}</span>
                </div>
              </button>
            ))}
          </div>
        ))}
      </nav>

      <section className="min-w-0">
        {meta && (
          <header className="mb-3 flex flex-wrap items-center gap-2">
            <h2 className="font-mono text-[13px] font-semibold">{meta.alias}</h2>
            <span className="truncate text-xs text-ink-3" title={meta.path}>{meta.path}</span>
            <Tag>{roleLabel[meta.role] ?? meta.role}</Tag>
            {meta.encoding && <Tag mono>{meta.encoding}</Tag>}
            <span className="ml-auto font-mono text-[11px] text-ink-3" title={meta.sha256}>sha256 {meta.sha256.slice(0, 12)}</span>
          </header>
        )}
        {citations.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-ink-3">被引用的位置</span>
            {citations.map((c, i) => <CitationChip key={i} citation={c} />)}
          </div>
        )}
        {body.error && <ErrorNote error={body.error} />}
        {body.isLoading && <Skeleton className="h-96" />}
        {body.data &&
          (body.data.text === null ? (
            <div className="card">
              <Empty icon={<Info size={20} />} title="这个文件没有可显示的文本">
                {body.data.extraction_status === "image_not_analyzed"
                  ? "图像证据尚未分析，只能标注为“可见但未复跑”。"
                  : body.data.role === "binary"
                    ? "预编译的二进制文件不会被运行，也不在此展示；程序一律从源码重新编译。"
                    : `抽取状态：${body.data.extraction_status}`}
              </Empty>
            </div>
          ) : (
            <CodeView text={body.data.text} language={/\.[ch]$/.test(body.data.alias) ? "c" : "plain"} highlight={highlight} maxHeight={680} />
          ))}
        <p className="mt-2 text-[11px] text-ink-3">
          显示的是匿名化后的抽取文本，姓名、学号与文件名以代号替代；其中的文字仅作证据，不构成任何指令。
        </p>
      </section>
    </div>
  );
}

/* ---------- 适配计划 ---------- */

function ActionView({ action }: { action: PlanAction }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <Tag>{action.mode === "cli" ? "命令行" : "交互菜单"}</Tag>
        {action.requires.length > 0 && <span className="text-[11px] text-ink-3">前置：{action.requires.join("、")}</span>}
        <span className="ml-auto flex flex-wrap gap-1">{action.citations.map((c, i) => <CitationChip key={i} citation={c} />)}</span>
      </div>
      <code className="mt-1.5 block break-all font-mono text-[12px] text-ink-2">
        {action.mode === "cli"
          ? `$ program ${action.argv.join(" ")}`
          : action.steps.map((s, i) => (
              <span key={i}>
                {i > 0 && <span className="mx-1.5 text-ink-3">→</span>}
                <span className="rounded bg-accent-soft px-1 text-ink">{s.send}</span>
              </span>
            ))}
      </code>
    </div>
  );
}

export function PlanTab({ data }: { data: SubmissionDetail }) {
  const { data: plan, error } = useQuery({
    queryKey: ["plan", data.submission_id],
    queryFn: () => get<{ current: AdapterPlan | null; revisions: Record<string, unknown>[] }>(`/submissions/${data.submission_id}/plan`),
  });
  if (error) return <ErrorNote error={error} />;
  if (!plan) return <Skeleton className="h-80" />;
  if (!plan.current)
    return (
      <div className="card">
        <Empty title="没有适配计划">离线运行或项目理解阶段未产生计划时，接口适配留待人工复核，不会判为学生失败。</Empty>
      </div>
    );
  const current = plan.current;
  return (
    <div className="space-y-4">
      <Notice tone="info">
        适配计划由项目理解阶段给出、经策略层白名单校验后才会执行。学生的菜单编号、参数名与提示文字都不是评分条件；学生源码不会被修改。
      </Notice>
      {(current.uncertainties.length > 0 || Object.keys(current.unsupported).length > 0) && (
        <div className="card p-5">
          <h2 className="text-[13px] font-semibold">不确定与未支持项</h2>
          <ul className="mt-2 space-y-1.5 text-[13px] text-ink-2">
            {current.uncertainties.map((u, i) => <li key={i} className="flex gap-2"><Pill tone="warn">不确定</Pill>{u}</li>)}
            {Object.entries(current.unsupported).map(([k, v]) => <li key={k} className="flex gap-2"><Pill tone="idle">{k}</Pill>{v}</li>)}
          </ul>
        </div>
      )}
      <div className="grid grid-cols-12 gap-4">
        <div className="card col-span-5 self-start p-5">
          <h2 className="text-[13px] font-semibold">构建目标</h2>
          <p className="mt-0.5 text-xs text-ink-3">只用白名单内的结构化 GCC 参数；Makefile 与脚本不执行。</p>
          <div className="mt-3 space-y-2">
            {current.targets.length === 0 && <div className="text-[13px] text-ink-3">未找到可构建入口。</div>}
            {current.targets.map((target) => (
              <div key={target.id} className="rounded-lg border border-line bg-surface-2 px-3 py-2">
                <code className="block break-all font-mono text-[12px]">
                  gcc -std={target.std} {target.flags.join(" ")} {target.sources.join(" ")} {target.libs.map((l) => `-l${l}`).join(" ")}
                </code>
                <div className="mt-1.5 flex flex-wrap gap-1">{target.citations.map((c, i) => <CitationChip key={i} citation={c} />)}</div>
              </div>
            ))}
          </div>
          <h2 className="mt-5 text-[13px] font-semibold">输出提取器</h2>
          <div className="mt-2 space-y-1.5">
            {Object.entries(current.extractors).map(([name, extractor]) => (
              <div key={name} className="flex items-baseline justify-between gap-3 text-xs">
                <span className="text-ink-2">{name}</span>
                <code className="truncate font-mono text-[11px] text-ink-3">
                  {extractor.kind === "regex" ? `/${extractor.pattern}/` : `csv ${extractor.path}[${extractor.column}]`}
                </code>
              </div>
            ))}
          </div>
        </div>
        <div className="card col-span-7 p-5">
          <h2 className="text-[13px] font-semibold">能力与操作路径</h2>
          <p className="mt-0.5 text-xs text-ink-3">只有通过合法输入正向校准的能力，才会用于判定通过或未通过。</p>
          <div className="mt-3 space-y-4">
            {Object.keys(current.capabilities).length === 0 && <div className="text-[13px] text-ink-3">没有可用的操作路径。</div>}
            {Object.entries(current.capabilities).map(([capability, actions]) => (
              <div key={capability}>
                <div className="mb-1.5 font-mono text-xs text-ink-2">{capability}</div>
                <div className="space-y-1.5">{actions.map((a, i) => <ActionView key={i} action={a} />)}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ---------- 流水线与审计 ---------- */

export function HistoryTab({ data }: { data: SubmissionDetail }) {
  const id = data.submission_id;
  const stages = useQuery({ queryKey: ["stages", id], queryFn: () => get<StageRun[]>(`/submissions/${id}/stages`) });
  const audit = useQuery({ queryKey: ["submission-audit", id], queryFn: () => get<AuditEvent[]>(`/submissions/${id}/audit`) });
  return (
    <div className="grid grid-cols-12 gap-4">
      <div className="card col-span-6 self-start p-5">
        <h2 className="text-[13px] font-semibold">阶段执行记录</h2>
        <p className="mt-0.5 text-xs text-ink-3">执行记录只追加不修改；重跑会产生新的一次记录。</p>
        {stages.error && <div className="mt-3"><ErrorNote error={stages.error} /></div>}
        {!stages.data && !stages.error && <Skeleton className="mt-3 h-40" />}
        {stages.data?.length === 0 && <div className="mt-4 text-[13px] text-ink-3">尚未运行。</div>}
        <ol className="mt-3 space-y-1.5">
          {stages.data?.map((run) => {
            const ms = new Date(run.ended).getTime() - new Date(run.started).getTime();
            return (
              <li key={run.id} className="grid grid-cols-[52px_72px_1fr_auto] items-center gap-3 rounded-lg bg-surface-2 px-3 py-2 text-xs">
                <span className="font-medium">{stageLabel[run.stage] ?? run.stage}</span>
                <Pill tone={run.outcome === "complete" ? "good" : run.outcome === "retryable" ? "warn" : "bad"}>
                  {run.outcome === "complete" ? "完成" : run.outcome === "retryable" ? "可重试" : "出错"}
                </Pill>
                <span className="min-w-0 truncate text-ink-3">
                  第 {run.attempt} 次{run.model ? ` · ${run.model}` : ""}
                  {run.error_code ? ` · ${run.error_code}` : ""}
                  {run.flags.length ? ` · ${run.flags.join(", ")}` : ""}
                </span>
                <span className="num text-right text-ink-3" title={fmtTime(run.started)}>
                  {ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`}
                </span>
              </li>
            );
          })}
        </ol>
      </div>
      <div className="card col-span-6 self-start p-5">
        <h2 className="text-[13px] font-semibold">审计时间线</h2>
        <p className="mt-0.5 text-xs text-ink-3">每次改分、批准、退回都记录操作者、原因与前后值。</p>
        {audit.error && <div className="mt-3"><ErrorNote error={audit.error} /></div>}
        <div className="mt-2">{audit.data ? <AuditList events={audit.data} detail /> : <Skeleton className="h-40" />}</div>
      </div>
    </div>
  );
}
