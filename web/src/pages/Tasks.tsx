import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, FileStack, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Button, Card, Empty, ErrorNote, Field, Input, Page, PageHeader, Pill, Skeleton } from "../components/ui";
import { get, post, type BatchDetail, type BatchSummary, type TaskDraft, type TaskSummary } from "../lib/api";
import { DraftEditor } from "./tasks/DraftEditor";

export const taskTitles: Record<string, string> = {
  materials: "文档评阅", c_stdio: "C 标准输入输出", legacy_c_project: "C 综合实践",
};

export const SELECT = "h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-ink focus:border-accent focus:outline-none";

export function Tasks() {
  const client = useQueryClient();
  const navigate = useNavigate();
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: () => get<TaskSummary[]>("/tasks") });
  const templates = useQuery({ queryKey: ["templates"], queryFn: () => get<{ id: string; title: string }[]>("/templates") });
  const [title, setTitle] = useState("");
  const [basis, setBasis] = useState("materials");
  const create = useMutation({
    mutationFn: () => post<TaskDraft>("/tasks", {
      title, ...(basis.startsWith("assignment_") ? { copy_from_version_id: basis } : { template_id: basis }),
    }),
    onSuccess: (draft) => {
      client.invalidateQueries({ queryKey: ["tasks"] });
      client.setQueryData(["task-draft", draft.task_id], draft);
      navigate(`/tasks/${draft.task_id}`);
    },
  });
  return (
    <Page>
      <PageHeader eyebrow="教师工作台" title="作业库" description="创建作业、维护评分标准，并按发布版本收件。" />
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <Card title="作业">
          <div className="space-y-2.5 p-5">
            {tasks.error && <ErrorNote error={tasks.error} />}
            {tasks.isPending && <Skeleton className="h-40" />}
            {tasks.data?.length === 0 && <Empty title="还没有作业" icon={<FileStack size={19} />} />}
            {tasks.data?.map((task) => {
              const version = task.versions.at(-1);
              return (
                <Link key={task.id} to={`/tasks/${task.id}`} className="flex items-center gap-3 rounded-xl border border-line bg-surface-1 px-4 py-3 transition-colors hover:border-accent">
                  <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent-soft text-accent"><FileStack size={16} /></div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[14px] font-medium">{task.title}</div>
                    <div className="mt-0.5 text-xs text-ink-3">
                      {version ? `${taskTitles[version.runner]} · ${version.max_points} 分 · ${task.versions.length} 个发布版本` : "尚未发布"}
                    </div>
                  </div>
                  {version && <Pill tone="accent">{version.version}</Pill>}
                  <ArrowRight size={15} className="text-ink-3" />
                </Link>
              );
            })}
          </div>
        </Card>
        <Card title="新建作业" className="self-start">
          <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
            <Field label="作业名称"><Input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={160} /></Field>
            <Field label="起点">
              <select className={SELECT} value={basis} onChange={(e) => setBasis(e.target.value)}>
                {templates.data?.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
                {!!tasks.data?.some((t) => t.versions.length) && <optgroup label="复制已发布作业">
                  {tasks.data.flatMap((t) => t.versions.map((v) => <option key={v.id} value={v.id}>{v.title} · {v.version}</option>))}
                </optgroup>}
              </select>
            </Field>
            {templates.error && <ErrorNote error={templates.error} />}
            {create.error && <ErrorNote error={create.error} />}
            <Button type="submit" variant="primary" icon={<Plus size={15} />} loading={create.isPending} disabled={!title.trim()}>创建作业</Button>
          </form>
        </Card>
      </div>
    </Page>
  );
}

export function TaskPage() {
  const { id = "" } = useParams();
  const task = useQuery({ queryKey: ["task", id], queryFn: () => get<TaskSummary>(`/tasks/${id}`) });
  const draft = useQuery({
    queryKey: ["task-draft", id], queryFn: () => get<TaskDraft>(`/tasks/${id}/draft`),
    enabled: Boolean(task.data?.has_draft),
  });
  return (
    <Page>
      <Link to="/tasks" className="mb-4 inline-flex items-center gap-1 text-xs text-ink-3 hover:text-ink"><ArrowLeft size={13} /> 返回作业库</Link>
      {task.error && <ErrorNote error={task.error} />}
      {task.isPending && <Skeleton className="h-96" />}
      {task.data && (
        <>
          <PageHeader eyebrow="作业" title={task.data.title} />
          <Batches key={id} task={task.data} />
          {draft.error && <ErrorNote error={draft.error} />}
          {task.data.has_draft && (draft.data
            ? <DraftEditor key={id} task={task.data} initial={draft.data} />
            : <Skeleton className="mt-5 h-80" />)}
        </>
      )}
    </Page>
  );
}

function Batches({ task }: { task: TaskSummary }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const batches = useQuery({ queryKey: ["task-batches", task.id], queryFn: () => get<BatchSummary[]>(`/tasks/${task.id}/batches`) });
  const [name, setName] = useState("");
  const [selected, setSelected] = useState("");
  const [from, setFrom] = useState("");
  const version = selected || task.versions.at(-1)?.id || "";
  const versionPath = task.has_draft ? null : "/assignments";
  const create = useMutation({
    mutationFn: () => post<BatchDetail>(`/tasks/${task.id}/batches`, {
      name, version_id: version, source_batch_id: from || null,
    }),
    onSuccess: (batch) => {
      client.invalidateQueries({ queryKey: ["task-batches", task.id] });
      client.invalidateQueries({ queryKey: ["batches"] });
      client.invalidateQueries({ queryKey: ["overview"] });
      navigate(`/batches/${batch.id}`);
    },
  });
  if (!task.versions.length) return null;
  return (
    <Card title="发布版本与收件" actions={versionPath && <Link className="text-xs text-accent" to={versionPath}>查看原课程标准</Link>}>
      <div className="grid gap-5 p-5 lg:grid-cols-[1fr_1fr]">
        <div className="space-y-2">
          {batches.error && <ErrorNote error={batches.error} />}
          {batches.isPending && <Skeleton className="h-14" />}
          {batches.data?.length === 0 && <p className="text-[13px] text-ink-3">创建首个收件批次后即可上传提交。</p>}
          {batches.data?.map((batch) => (
            <Link key={batch.id} to={`/batches/${batch.id}`} className="flex items-center justify-between gap-3 rounded-lg border border-line p-3 text-sm hover:border-accent">
              <span>{batch.name}</span><span className="text-xs text-ink-3">{batch.version.version} · {batch.submission_count} 份</span>
            </Link>
          ))}
        </div>
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <div className="grid grid-cols-2 gap-3">
            <Field label="批次名称"><Input required maxLength={160} placeholder="例如 软件一班" value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="评分版本">
              <select className={SELECT} value={version} onChange={(e) => setSelected(e.target.value)}>
                {task.versions.map((v) => <option value={v.id} key={v.id}>{v.version} · {v.max_points} 分</option>)}
              </select>
            </Field>
          </div>
          {!!batches.data?.length && <Field label="收件来源">
            <select className={SELECT} value={from} onChange={(e) => setFrom(e.target.value)}>
              <option value="">开始新一轮收件</option>
              {batches.data.map((b) => <option key={b.id} value={b.id}>沿用 {b.name} 的提交并重新评分</option>)}
            </select>
          </Field>}
          {create.error && <ErrorNote error={create.error} />}
          <Button type="submit" variant="primary" icon={<Plus size={15} />} loading={create.isPending} disabled={!name.trim()}>建收件批次</Button>
        </form>
      </div>
    </Card>
  );
}
