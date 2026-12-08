import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ClipboardList, FileText, FlaskConical, Plus, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { Button, Card, ErrorNote, Field, Input, Notice, Pill, Tabs, Textarea } from "../../components/ui";
import {
  ApiError, get, post, put, upload, type AssignmentDetail, type DraftValidation, type Preview,
  type TaskConfig, type TaskDraft, type TaskSummary, type TaskVersion,
} from "../../lib/api";
import { fmtScore, testStatus } from "../../lib/format";
import { RubricEditor, MaterialsEditor, TestsEditor, selectClass } from "./Fields";

const TABS = [
  { id: "brief", label: "任务书", icon: <FileText size={14} /> },
  { id: "rubric", label: "评分标准", icon: <ClipboardList size={14} /> },
  { id: "tests", label: "测试与资产", icon: <FlaskConical size={14} /> },
  { id: "publish", label: "试评与发布", icon: <CheckCircle2 size={14} /> },
] as const;
type Tab = typeof TABS[number]["id"];

export function DraftEditor({ task, initial }: { task: TaskSummary; initial: TaskDraft }) {
  const client = useQueryClient();
  const path = `/tasks/${task.id}`;
  const [draft, setDraft] = useState(initial);
  const [config, setConfig] = useState(initial.payload);
  const [tab, setTab] = useState<Tab>("brief");
  const [assetNames, setAssetNames] = useState(Object.keys(initial.assets));
  const [validation, setValidation] = useState<DraftValidation | null>(null);
  const [sample, setSample] = useState<File | null>(null);
  const [offline, setOffline] = useState(false);
  const [previewId, setPreviewId] = useState("");
  const [published, setPublished] = useState<TaskVersion | null>(null);
  const [versionId, setVersionId] = useState("");
  const dirty = JSON.stringify(config) !== JSON.stringify(draft.payload)
    || JSON.stringify(assetNames) !== JSON.stringify(Object.keys(draft.assets));

  function edit(change: (next: TaskConfig) => void) {
    const next = structuredClone(config);
    change(next);
    setConfig(next);
    setValidation(null);
    setPublished(null);
  }

  function accept(data: TaskDraft) {
    setDraft(data);
    setConfig(data.payload);
    setAssetNames(Object.keys(data.assets));
    client.setQueryData(["task-draft", task.id], data);
  }

  async function save() {
    if (!dirty) return draft;
    const data = await put<TaskDraft>(`${path}/draft`, {
      expected_revision: draft.revision, payload: config, asset_names: assetNames,
    });
    accept(data);
    return data;
  }

  const check = useMutation({
    mutationFn: async () => {
      const current = await save();
      return post<DraftValidation>(`${path}/draft/validate`, { expected_revision: current.revision });
    },
    onSuccess: setValidation,
  });
  const saving = useMutation({ mutationFn: save });
  const attachment = useMutation({
    mutationFn: async ({ file, specification }: { file: File; specification: boolean }) => {
      const current = await save();
      const form = new FormData();
      form.set("file", file);
      form.set("expected_revision", String(current.revision));
      return upload<TaskDraft>(`${path}/draft/${specification ? "specification" : "assets"}`, form);
    },
    onSuccess: (data) => { accept(data); setValidation(null); setPublished(null); },
  });
  const publish = useMutation({
    mutationFn: async () => {
      const current = await save();
      return post<TaskVersion>(`${path}/versions`, { expected_revision: current.revision });
    },
    onSuccess: (version) => {
      setPublished(version);
      client.invalidateQueries({ queryKey: ["tasks"] });
      client.invalidateQueries({ queryKey: ["task", task.id] });
      client.invalidateQueries({ queryKey: ["assignments"] });
      client.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  const trial = useMutation({
    mutationFn: async () => {
      if (!sample) throw new Error("请选择试评样例");
      const current = await save();
      const form = new FormData();
      form.set("file", sample);
      form.set("expected_revision", String(current.revision));
      form.set("offline", String(offline));
      return upload<Preview>(`${path}/previews`, form);
    },
    onSuccess: ({ id }) => {
      setPreviewId(id);
      client.invalidateQueries({ queryKey: ["task-previews", task.id] });
    },
  });
  const preview = useQuery({
    queryKey: ["task-preview", previewId], queryFn: () => get<Preview>(`/previews/${previewId}`),
    enabled: !!previewId,
    refetchInterval: (query) => query.state.data?.result || query.state.data?.job?.state === "error" || query.state.error ? false : 1000,
  });
  const previews = useQuery({
    queryKey: ["task-previews", task.id], queryFn: () => get<Preview[]>(`${path}/previews`),
    enabled: tab === "publish",
  });
  const revisionView = useQuery({
    queryKey: ["assignment", versionId], queryFn: () => get<AssignmentDetail>(`/assignments/${versionId}`),
    enabled: Boolean(versionId),
  });
  const restore = useMutation({
    mutationFn: () => post<TaskDraft>(`${path}/draft/restore`, {
      version_id: versionId, expected_revision: draft.revision,
    }),
    onSuccess: (replacement) => { accept(replacement); setValidation(null); setPublished(null); setTab("brief"); },
  });
  const copying = useMutation({
    mutationFn: (id: string) => get<AssignmentDetail>(`/assignments/${id}`),
    onSuccess: (source) => {
      if (source.task) edit((next) => { next.rubric = source.task!.rubric; });
    },
  });
  const [copyFrom, setCopyFrom] = useState("");
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: () => get<TaskSummary[]>("/tasks"), enabled: tab === "rubric" });
  const busy = [saving, check, attachment, publish, trial, copying, restore].some((m) => m.isPending);
  const error = saving.error ?? check.error ?? attachment.error ?? publish.error ?? trial.error ?? copying.error ?? restore.error;
  const errors = (error instanceof ApiError ? error.details?.errors : null) ?? validation?.errors;

  return (
    <Card className="mt-5" title="作业草稿" hint={`修订 ${draft.revision}${dirty ? " · 有未保存修改" : ""}`}
      actions={<Button variant="secondary" icon={<Save size={15} />} disabled={!dirty || busy} loading={saving.isPending} onClick={() => saving.mutate()}>保存草稿</Button>}>
      <div className="px-5 pt-3"><Tabs id="task-draft" value={tab} onChange={setTab} tabs={[...TABS]} /></div>
      <fieldset disabled={busy} className="min-w-0 space-y-4 p-5">
        {error && <ErrorNote error={error} />}
        {errors?.length ? (
          <Notice tone="warn">
            <ul className="ml-4 list-disc space-y-1">
              {errors.map((e, i) => <li key={i}>{e.field_path && <span className="mr-2 font-mono text-[11px]">{fieldPath(e.field_path)}</span>}{e.message}</li>)}
            </ul>
          </Notice>
        ) : validation?.valid && <Notice>配置通过校验，可以试评或发布。</Notice>}
        {tab === "brief" && <>
          <div className="grid gap-3 sm:grid-cols-[2fr_1fr]">
            <Field label="作业名称"><Input value={config.title} maxLength={160} onChange={(e) => edit((next) => { next.title = e.target.value; })} /></Field>
            <Field label="提交方式"><select value={config.submission.mode} className={selectClass} onChange={(e) => edit((next) => { next.submission.mode = e.target.value === "group" ? "group" : "individual"; })}>
              <option value="individual">个人提交</option><option value="group">小组提交</option>
            </select></Field>
          </div>
          <Field label="任务说明" hint={config.specification_asset ?? undefined}>
            <Textarea rows={7} maxLength={40000} value={config.instructions} placeholder="学生需要完成什么，提交哪些材料？" onChange={(e) => edit((next) => { next.instructions = e.target.value; })} />
          </Field>
          <Field label="从任务书提取正文">
            <Input className="py-1.5" type="file" accept=".pdf,.docx,.md,.txt" onChange={(e) => {
              const file = e.target.files?.[0];
              if (file && (!config.instructions || window.confirm("用附件提取的文字替换当前任务说明？"))) attachment.mutate({ file, specification: true });
              e.target.value = "";
            }} />
          </Field>
          <MaterialsEditor rules={config.submission.materials} onChange={(rules) => edit((next) => { next.submission.materials = rules; })} />
        </>}
        {tab === "rubric" && <>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="复制已发布评分标准">
              <select value={copyFrom} className={selectClass} onChange={(e) => setCopyFrom(e.target.value)}>
                <option value="">选择作业版本</option>
                {tasks.data?.filter((t) => !t.id.startsWith("task_legacy_")).flatMap((t) => t.versions.map((v) => <option key={v.id} value={v.id}>{v.title} · {v.version}</option>))}
              </select>
            </Field>
            <Button variant="secondary" disabled={!copyFrom} onClick={() => {
              if (window.confirm("替换当前草稿的评分标准？复制后请校验用例和材料引用。")) copying.mutate(copyFrom);
            }}>复制评分标准</Button>
          </div>
          <RubricEditor config={config} edit={edit} />
        </>}
        {tab === "tests" && <>
          <TestsEditor config={config} edit={edit} assets={assetNames} />
          <div className="space-y-2 rounded-xl border border-line p-4">
            <Field label="上传教师资产"><Input className="py-1.5" type="file" onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) attachment.mutate({ file, specification: false });
              e.target.value = "";
            }} /></Field>
            {assetNames.map((name) => <div key={name} className="flex items-center justify-between gap-2 text-xs">
              <span className="truncate">{name}</span>
              <Button variant="ghost" aria-label={`移除 ${name}`} onClick={() => {
                setAssetNames((names) => names.filter((n) => n !== name));
                setValidation(null);
              }} icon={<Trash2 size={14} />} />
            </div>)}
          </div>
        </>}
        {tab === "publish" && <>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="secondary" onClick={() => check.mutate()} loading={check.isPending}>保存并校验</Button>
            <Button variant="primary" onClick={() => publish.mutate()} loading={publish.isPending}>发布当前版本</Button>
            {published && <Pill tone="good">{published.version} 已发布，可在上方创建收件批次</Pill>}
          </div>
          {task.versions.length > 0 && <div className="space-y-3 rounded-xl border border-line p-4">
            <div className="flex flex-wrap items-end gap-2">
              <Field label="查看已发布版本">
                <select className={selectClass} value={versionId} onChange={(e) => setVersionId(e.target.value)}>
                  <option value="">选择版本</option>
                  {task.versions.map((v) => <option key={v.id} value={v.id}>{v.version} · {v.max_points} 分</option>)}
                </select>
              </Field>
              <Button variant="secondary" disabled={!revisionView.data?.task} onClick={() => {
                if (window.confirm("用该发布版本建立下一版草稿？当前草稿内容会被替换。")) restore.mutate();
              }}>用此版本编辑</Button>
            </div>
            {revisionView.error && <ErrorNote error={revisionView.error} />}
            {revisionView.data?.task && <VersionContents saved={revisionView.data.task} current={config} />}
          </div>}
          <div className="space-y-3 rounded-xl border border-line p-4">
            <Field label="教师试评样例">
              <Input type="file" className="py-1.5" accept=".zip,.pdf,.docx,.md,.txt" onChange={(e) => setSample(e.target.files?.[0] ?? null)} />
            </Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={offline} onChange={(e) => setOffline(e.target.checked)} /> 离线试评</label>
            <Button variant="secondary" icon={<Plus size={14} />} loading={trial.isPending} disabled={!sample} onClick={() => trial.mutate()}>运行样例</Button>
            {!!previews.data?.length && <Field label="查看历史试评">
              <select className={selectClass} value={previewId} onChange={(e) => setPreviewId(e.target.value)}>
                <option value="">选择试评</option>
                {[...previews.data].reverse().map((p, index) => <option key={p.id} value={p.id}>草稿修订 {p.draft_revision} · 第 {previews.data!.length - index} 次</option>)}
              </select>
            </Field>}
            {preview.error && <ErrorNote error={preview.error} />}
            {preview.data && <PreviewResult preview={preview.data} stale={dirty || preview.data.draft_revision !== draft.revision} />}
          </div>
        </>}
      </fieldset>
    </Card>
  );
}

function VersionContents({ saved, current }: { saved: TaskConfig; current: TaskConfig }) {
  const names = (config: TaskConfig) => config.rubric.categories.flatMap((group) =>
    group.items.map((item) => `${group.title} / ${item.title} · ${item.criteria.reduce((sum, criterion) => sum + criterion.points, 0)} 分`));
  return <div className="grid gap-3 md:grid-cols-2">
    {[{ config: saved, label: "发布版本" }, { config: current, label: "当前草稿" }].map(({ config, label }) =>
      <div key={label} className="min-w-0 rounded-lg bg-surface-2 p-3 text-xs">
        <h4 className="font-medium">{label} · 满分 {config.rubric.max_points}</h4>
        <p className="my-2 max-h-32 overflow-y-auto whitespace-pre-wrap break-words">{config.instructions}</p>
        <ul className="space-y-0.5 text-ink-2">{names(config).map((name, i) => <li key={i}>{name}</li>)}</ul>
        {(config.tests?.cases.length ?? 0) > 0 && <p className="mt-2 text-ink-3">{config.tests?.cases.length} 个用例</p>}
      </div>)}
  </div>;
}

function fieldPath(path: string) {
  return path.split(".").map((part) => ({
    rubric: "评分标准", categories: "分类", items: "评分项", criteria: "准则",
    tests: "测试", instructions: "任务说明", submission: "提交要求", levels: "档位",
  })[part] ?? (/^\d+$/.test(part) ? String(Number(part) + 1) : part)).join(" / ");
}

function PreviewResult({ preview, stale }: { preview: Preview; stale: boolean }) {
  if (!preview.result) return <p className="text-xs text-ink-3">试评正在处理中。</p>;
  const result = preview.result;
  const settled = result.scores.reduce((sum, s) => sum + (s.suggested_score ?? s.resolved_points), 0);
  return (
    <div className="space-y-2 border-t border-line pt-3 text-[13px]">
      <p className="font-medium">修订 {preview.draft_revision} · {stale ? "较早草稿的结果 · " : ""}{result.proposed_total === null ? "暂计" : "建议"} {fmtScore(settled)} 分</p>
      {preview.job?.state === "error" && <Notice tone="warn">试评任务未完成。</Notice>}
      {result.scores.map((s) => <div key={s.id} className="rounded-lg bg-surface-2 px-3 py-2">
        <div className="flex items-center justify-between"><strong>{s.title}</strong><span>{fmtScore(s.suggested_score ?? s.resolved_points)} / {s.max_score}</span></div>
        {s.pending_max_points ? <span className="text-warn">待评 {s.pending_max_points} 分</span> : null}
        <ul className="mt-1 space-y-0.5 text-xs text-ink-2">{s.criteria?.map((c) => {
          const finding = result.findings.find((f) => f.criterion_id === c.id);
          return <li key={c.id}>{c.reason}{finding?.citations.map((cite, i) => <blockquote key={i} className="ml-2 border-l border-line pl-2 text-ink-3">{cite.artifact} 第 {cite.start_line} 行　{cite.excerpt}</blockquote>)}</li>;
        })}</ul>
      </div>)}
      {result.teacher_tests.map((test) => <div key={test.id} className="flex flex-wrap gap-2">
        <Pill tone={testStatus[test.status].tone}>{testStatus[test.status].label}</Pill>
        <span>{test.title} · {test.reason}</span>
        {test.status === "FAIL" && typeof test.observed.expected_excerpt === "string" && <span className="font-mono text-xs">预期 {test.observed.expected_excerpt} ／ 实际 {String(test.observed.stdout_excerpt ?? "")}</span>}
      </div>)}
    </div>
  );
}
