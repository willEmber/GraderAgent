import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { FileText, Info } from "lucide-react";
import { useMemo, useState } from "react";
import { AuditList } from "../../components/AuditList";
import { CodeView } from "../../components/CodeView";
import { Button, Empty, ErrorNote, Notice, Pill, Segmented, Skeleton, Tag } from "../../components/ui";
import {
  type AdapterPlan, type ArtifactBody, type ArtifactMeta, type AuditEvent, type Evidence, get, put, type PlanAction, type StageRun, type SubmissionDetail,
} from "../../lib/api";
import { flagOf, fmtTime, roleLabel, stageLabel, strengthInfo } from "../../lib/format";

const capabilityLabel: Record<string, string> = {
  load_dataset: "读取数据文件",
  validate: "检查数据是否合法",
  load_model: "加载模型",
  train: "训练模型",
  predict_batch: "批量预测",
  predict_without_model: "未加载模型时预测",
  save_model: "保存模型",
  quit: "退出程序",
};
const extractorLabel: Record<string, string> = {
  sample_count: "样本数量",
  probabilities: "预测概率",
  labels: "预测类别",
};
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
  // 学生自述的材料单独补入列表，可靠程度固定为“学生自述”。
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
            { id: "direct", label: `可靠 ${counts("direct")}` },
            { id: "indirect", label: `参考 ${counts("indirect")}` },
            { id: "asserted", label: `学生自述 ${counts("asserted")}` },
          ]}
        />
      </div>
      <div className="mt-3 border-t border-line">
        {rows.length === 0 && <Empty title="没有这一类依据" />}
        {rows.map((evidence) => (
          <div key={evidence.id} className="grid grid-cols-[84px_1fr_220px] items-start gap-4 border-b border-line px-5 py-3 last:border-b-0">
            <span className="flex items-center gap-1.5 pt-0.5 text-xs">
              <span className={clsx("size-2.5 rounded-[3px]", strengthMark[evidence.strength])} />
              {strengthInfo[evidence.strength]?.label ?? evidence.strength}
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Tag>{roleLabel[evidence.kind] ?? (evidence.kind === "run" ? "运行记录" : evidence.kind === "teacher_input" ? "测试数据" : evidence.kind)}</Tag>
                <EvidenceChip evidence={evidence} tests={runTests} />
              </div>
              {evidence.content_excerpt && (
                <pre className="mt-1.5 max-h-16 overflow-hidden whitespace-pre-wrap break-all font-mono text-[11px] leading-relaxed text-ink-3">
                  {evidence.content_excerpt}
                </pre>
              )}
            </div>
            <div className="text-right text-[11px] text-ink-3">
              {used.get(evidence.id)?.length ? `用于：${[...new Set(used.get(evidence.id))].join("、")}` : "未用于评分"}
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
  const client = useQueryClient();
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
  const suffix = selected?.split(".").at(-1) ?? "";
  const allowed = data.materials.filter((m) => m.formats.includes(suffix));
  const editable = !data.busy && !["APPROVED", "EXPORTED"].includes(data.status);
  const save = useMutation({
    mutationFn: (role?: string) => role
      ? put<SubmissionDetail>(`/submissions/${id}/artifacts/${selected}/role`, { role })
      : put<SubmissionDetail>(`/submissions/${id}/build-entry`, { alias: selected }),
    onSuccess: (updated) => {
      client.setQueryData(["submission", id], updated);
      client.invalidateQueries({ queryKey: ["artifacts", id] });
      client.invalidateQueries({ queryKey: ["batch"] });
    },
  });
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
    return <div className="card"><Empty icon={<FileText size={20} />} title="还没有整理材料">开始批改后，这里会列出作业里的全部文件。</Empty></div>;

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
                  <span className="num">{artifact.lines ? `${artifact.lines} 行` : "无文字内容"}</span>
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
            {editable && allowed.length > 1 && <select aria-label="指定材料角色" value="" disabled={save.isPending}
              className="rounded-md border border-line bg-surface-2 px-2 py-1 text-xs" onChange={(e) => save.mutate(e.target.value)}>
              <option value="">指定材料角色</option>
              {allowed.map((m) => <option key={m.role} value={m.role}>{m.title}</option>)}
            </select>}
            {editable && data.runner === "c_stdio" && suffix === "c" && /\bmain\s*\(/.test(body.data?.text ?? "") &&
              (data.build_entry === selected ? <Tag>已选程序入口</Tag>
                : <Button size="sm" variant="secondary" disabled={save.isPending} onClick={() => save.mutate(undefined)}>设为程序入口</Button>)}
          </header>
        )}
        {save.error && <ErrorNote error={save.error} />}
        {citations.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-ink-3">评分时引用的位置</span>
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
                  ? "图片内容系统还不能分析，需要教师自行查看原件。"
                  : body.data.role === "binary"
                    ? "学生自带的可执行文件不会被运行，也不在这里显示；系统一律用源码重新编译。"
                    : "这个文件的文字内容无法读取。"}
              </Empty>
            </div>
          ) : (
            <CodeView text={body.data.text} language={/\.[ch]$/.test(body.data.alias) ? "c" : "plain"} highlight={highlight} maxHeight={680} />
          ))}
        <p className="mt-2 text-[11px] text-ink-3">
          这里显示的是隐去个人信息后的内容，姓名、学号都已替换为编号。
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
        <Tag>{action.mode === "cli" ? "命令行参数" : "菜单操作"}</Tag>
        {action.requires.length > 0 && <span className="text-[11px] text-ink-3">需先完成：{action.requires.map((r) => capabilityLabel[r] ?? r).join("、")}</span>}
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
        <Empty title="还不清楚这个程序怎么运行">系统没能自动弄清程序的操作方式，相关测试会留给教师查看，不会算作学生的错。</Empty>
      </div>
    );
  const current = plan.current;
  return (
    <div className="space-y-4">
      <Notice tone="info">
        这里是系统分析出的“这个程序该怎么编译、怎么操作”。每个小组的菜单编号、参数名称可以各不相同，这些都不影响得分；系统不会改动学生的源码。
      </Notice>
      {(current.uncertainties.length > 0 || Object.keys(current.unsupported).length > 0) && (
        <div className="card p-5">
          <h2 className="text-[13px] font-semibold">系统拿不准的地方</h2>
          <ul className="mt-2 space-y-1.5 text-[13px] text-ink-2">
            {current.uncertainties.map((u, i) => <li key={i} className="flex gap-2"><Pill tone="warn">拿不准</Pill>{u}</li>)}
            {Object.entries(current.unsupported).map(([k, v]) => <li key={k} className="flex gap-2"><Pill tone="idle">{k}</Pill>{v}</li>)}
          </ul>
        </div>
      )}
      <div className="grid grid-cols-12 gap-4">
        <div className="card col-span-5 self-start p-5">
          <h2 className="text-[13px] font-semibold">编译方式</h2>
          <p className="mt-0.5 text-xs text-ink-3">系统用固定、安全的方式编译源码，不会运行学生自带的编译脚本。</p>
          <div className="mt-3 space-y-2">
            {current.targets.length === 0 && <div className="text-[13px] text-ink-3">没有找到可以编译的主程序。</div>}
            {current.targets.map((target) => (
              <div key={target.id} className="rounded-lg border border-line bg-surface-2 px-3 py-2">
                <code className="block break-all font-mono text-[12px]">
                  gcc -std={target.std} {target.flags.join(" ")} {target.sources.join(" ")} {target.libs.map((l) => `-l${l}`).join(" ")}
                </code>
                <div className="mt-1.5 flex flex-wrap gap-1">{target.citations.map((c, i) => <CitationChip key={i} citation={c} />)}</div>
              </div>
            ))}
          </div>
          <h2 className="mt-5 text-[13px] font-semibold">如何读取程序输出</h2>
          <div className="mt-2 space-y-1.5">
            {Object.entries(current.extractors).map(([name, extractor]) => (
              <div key={name} className="flex items-baseline justify-between gap-3 text-xs">
                <span className="text-ink-2">{extractorLabel[name] ?? name}</span>
                <code className="truncate font-mono text-[11px] text-ink-3">
                  {extractor.kind === "regex" ? `/${extractor.pattern}/` : `csv ${extractor.path}[${extractor.column}]`}
                </code>
              </div>
            ))}
          </div>
        </div>
        <div className="card col-span-7 p-5">
          <h2 className="text-[13px] font-semibold">各项功能的操作方法</h2>
          <p className="mt-0.5 text-xs text-ink-3">每种操作方法都先用标准数据试过、确认可行，才会用来测试。</p>
          <div className="mt-3 space-y-4">
            {Object.keys(current.capabilities).length === 0 && <div className="text-[13px] text-ink-3">没有找到可用的操作方法。</div>}
            {Object.entries(current.capabilities).map(([capability, actions]) => (
              <div key={capability}>
                <div className="mb-1.5 text-xs font-medium text-ink-2">{capabilityLabel[capability] ?? capability}</div>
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
        <h2 className="text-[13px] font-semibold">批改过程</h2>
        <p className="mt-0.5 text-xs text-ink-3">每次处理都会留下记录；重新批改会新增记录，不会覆盖旧的。</p>
        {stages.error && <div className="mt-3"><ErrorNote error={stages.error} /></div>}
        {!stages.data && !stages.error && <Skeleton className="mt-3 h-40" />}
        {stages.data?.length === 0 && <div className="mt-4 text-[13px] text-ink-3">还没有批改。</div>}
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
                  第 {run.attempt} 次
                  {run.flags.length ? ` · ${run.flags.map((f) => flagOf(f).label).join("、")}` : ""}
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
        <h2 className="text-[13px] font-semibold">操作记录</h2>
        <p className="mt-0.5 text-xs text-ink-3">每次改分、确认、撤销都会记下是谁、为什么，以及修改前后的分数。</p>
        {audit.error && <div className="mt-3"><ErrorNote error={audit.error} /></div>}
        <div className="mt-2">{audit.data ? <AuditList events={audit.data} detail /> : <Skeleton className="h-40" />}</div>
      </div>
    </div>
  );
}
