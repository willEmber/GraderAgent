import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, ChevronDown, Lock, PencilLine, UserRoundCheck } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Meter } from "../../components/charts";
import { Button, ease, ErrorNote, Field, Input, Pill, Segmented, Tag, Textarea, Tip, useToast } from "../../components/ui";
import { type Criterion, type CriterionScore, post, put, type Score, type SubmissionDetail } from "../../lib/api";
import { fmtScore, levelInfo, testStatus } from "../../lib/format";
import { awaitsTeacher, CitationChip, EvidenceChip, useWorkbenchNav } from "./shared";

const sourceLabel: Record<Criterion["source"], string> = {
  tests: "运行测试",
  finding: "材料评阅",
  teacher_only: "教师填写",
};

// 常用的评分原因，点一下即可填入；原因仍然必填并留在操作记录里。
const QUICK_REASONS = ["结合答辩情况评定", "核对材料后评定", "同意系统建议"];

export function ScoresTab({
  data,
  locked,
  jump,
  onJumped,
}: {
  data: SubmissionDetail;
  locked: string | null;
  jump: string | null;
  onJumped: () => void;
}) {
  const toast = useToast();
  const scores = useMemo(() => new Map(data.scores.map((s) => [s.id, s])), [data.scores]);
  const order = useMemo(
    () => data.rubric.categories.flatMap((c) => c.items.map((i) => i.id)).filter((id) => scores.has(id)),
    [data.rubric, scores],
  );
  const [focused, setFocused] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [show, setShow] = useState<"all" | "waiting">("all");
  const waiting = data.scores.filter(awaitsTeacher);
  const visible = (id: string) => show === "all" || waiting.some((s) => s.id === id) || id === editing;

  const openItem = (id: string) => {
    const category = data.scores.find((s) => s.id === id)?.category;
    if (category) setCollapsed((set) => new Set([...set].filter((c) => c !== category)));
    setFocused(id);
    if (!locked) setEditing(id);
  };
  useEffect(() => {
    if (!jump) return;
    openItem(jump);
    onJumped();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jump]);

  // 保存后接着打开下一个待评项目；都评完时提示可以确认成绩。
  const afterSave = (id: string, updated: SubmissionDetail) => {
    const rest = updated.scores.filter(awaitsTeacher);
    const next = rest.find((s) => order.indexOf(s.id) > order.indexOf(id)) ?? rest[0];
    if (next) openItem(next.id);
    else {
      setEditing(null);
      setShow("all");
      if (waiting.some((s) => s.id === id)) toast("ok", "待评的项目都处理完了，核对无误后可以点“确认成绩”");
    }
  };

  // J / K 在子项间移动，E 打开改分；输入框内不拦截。
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (target.closest("input, textarea, [role=dialog]") || event.metaKey || event.ctrlKey) return;
      const index = focused ? order.indexOf(focused) : -1;
      if (event.key === "j") setFocused(order[Math.min(order.length - 1, index + 1)]);
      else if (event.key === "k") setFocused(order[Math.max(0, index - 1)]);
      else if (event.key === "e" && focused && !locked) {
        event.preventDefault();
        setEditing(focused);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [focused, order, locked]);

  if (data.scores.length === 0)
    return (
      <div className="card px-6 py-12 text-center text-[13px] text-ink-3">
        这份作业还没有批改结果。{data.import_error ? "压缩包没有通过安全检查，未能导入。" : "请先回到作业管理页开始批改。"}
      </div>
    );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between text-xs text-ink-3">
        <span className="flex items-center gap-3">
          {waiting.length > 0 && (
            <Segmented
              id="score-show"
              value={show}
              onChange={setShow}
              options={[
                { id: "all", label: `全部 ${data.scores.length}` },
                { id: "waiting", label: `等您处理 ${waiting.length}` },
              ]}
            />
          )}
          系统建议分会一直保留；教师给的分数单独记录，并留有操作记录。
        </span>
        <span className="flex items-center gap-1.5">
          <kbd className="rounded border border-line bg-surface-2 px-1 font-mono">J</kbd>
          <kbd className="rounded border border-line bg-surface-2 px-1 font-mono">K</kbd> 上下切换
          <kbd className="ml-1.5 rounded border border-line bg-surface-2 px-1 font-mono">E</kbd> 改分
        </span>
      </div>
      {data.rubric.categories.map((category) => {
        const all = category.items.filter((item) => scores.has(item.id));
        const items = all.filter((item) => visible(item.id));
        if (items.length === 0) return null;
        const values = all.map((item) => scores.get(item.id)!);
        const resolved = values.every((s) => (s.teacher_score ?? s.suggested_score) !== null);
        const points = values.reduce((sum, s) => sum + (s.teacher_score ?? s.suggested_score ?? s.resolved_points), 0);
        const open = !collapsed.has(category.id);
        return (
          <section key={category.id} className="card overflow-hidden">
            <button
              className="flex w-full items-center gap-4 px-5 py-4 text-left"
              aria-expanded={open}
              onClick={() =>
                setCollapsed((set) => {
                  const next = new Set(set);
                  if (next.has(category.id)) next.delete(category.id);
                  else next.add(category.id);
                  return next;
                })
              }
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline justify-between gap-4">
                  <h2 className="text-[15px] font-semibold tracking-tight">{category.title}</h2>
                  <span className="num shrink-0 text-[13px]">
                    {!resolved && <span className="mr-1 text-xs text-ink-3">已确定</span>}
                    <span className="text-lg font-semibold">{fmtScore(points)}</span>
                    <span className="text-ink-3"> / {category.max_score}</span>
                  </span>
                </div>
                <div className="mt-2.5">
                  <Meter value={points} max={category.max_score} partial={!resolved} tone={resolved ? "accent" : "warn"} />
                </div>
              </div>
              <ChevronDown size={16} className={clsx("shrink-0 text-ink-3 transition-transform", !open && "-rotate-90")} />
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
                  <div className="border-t border-line">
                    {items.map((item) => (
                      <ScoreItem
                        key={item.id}
                        data={data}
                        score={scores.get(item.id)!}
                        criteria={item.criteria}
                        focused={focused === item.id}
                        editing={editing === item.id}
                        locked={locked}
                        onFocus={() => setFocused(item.id)}
                        onEdit={(value) => setEditing(value ? item.id : null)}
                        onSaved={(updated) => afterSave(item.id, updated)}
                      />
                    ))}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </section>
        );
      })}
    </div>
  );
}

function ScoreItem({
  data,
  score,
  criteria,
  focused,
  editing,
  locked,
  onFocus,
  onEdit,
  onSaved,
}: {
  data: SubmissionDetail;
  score: Score;
  criteria: Criterion[];
  focused: boolean;
  editing: boolean;
  locked: string | null;
  onFocus: () => void;
  onEdit: (editing: boolean) => void;
  onSaved: (updated: SubmissionDetail) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const nav = useWorkbenchNav();
  const evidence = useMemo(() => new Map(data.evidence.map((e) => [e.id, e])), [data.evidence]);
  const runTests = useMemo(
    () => new Map(data.teacher_tests.flatMap((t) => t.run_ids.map((run) => [run, t.id] as const))),
    [data.teacher_tests],
  );
  const findings = new Map(data.findings.map((f) => [f.criterion_id, f]));
  const tests = new Map(data.teacher_tests.map((t) => [t.id, t]));
  const teacherOnly = criteria.some((c) => c.source === "teacher_only");
  const effective = score.teacher_score ?? score.suggested_score;

  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focused]);

  // 同一证据只列一次。
  const refs = score.evidence_refs
    .map((id) => evidence.get(id))
    .filter((e): e is NonNullable<typeof e> => Boolean(e))
    .filter((e, i, all) => all.findIndex((x) => x.path === e.path && x.line_or_section === e.line_or_section && x.test_id === e.test_id) === i);

  return (
    <div
      ref={ref}
      onClick={onFocus}
      className={clsx(
        "relative scroll-mb-6 scroll-mt-20 border-b border-line px-5 py-4 transition-colors last:border-b-0",
        focused && "bg-surface-2/60",
      )}
    >
      {focused && <motion.span layoutId="score-focus" className="absolute inset-y-0 left-0 w-0.5 bg-accent" />}
      <div className="flex items-start gap-6">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-[13px] font-semibold">{score.title}</h3>
            {score.teacher_score !== null ? (
              <Pill tone="good">教师已评</Pill>
            ) : score.review_status === "NEEDS_REVIEW" ? (
              <Pill tone="warn">{score.suggested_score === null ? "待教师评分" : "需教师核对"}</Pill>
            ) : (
              <Pill tone="info">已有建议分</Pill>
            )}
            {teacherOnly && (
              <Tip label="答辩和个人表现只能由教师填写，系统不会根据上传的材料猜测。">
                <span><Tag><UserRoundCheck size={11} className="mr-1" />含教师填写部分</Tag></span>
              </Tip>
            )}
          </div>

          <ul className="mt-3 space-y-2.5">
            {criteria.map((criterion) => {
              const finding = findings.get(criterion.id);
              return (
                <li key={criterion.id} className="text-[13px]">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="num w-9 shrink-0 text-xs text-ink-3">{criterion.points} 分</span>
                    <Tag>{sourceLabel[criterion.source]}</Tag>
                    {criterion.source === "tests" &&
                      criterion.cases.map((id) => {
                        const test = tests.get(id);
                        return (
                          <button key={id} onClick={() => nav.openTest(id)} className="hover:opacity-80">
                            <Pill tone={test ? testStatus[test.status].tone : "idle"}>
                              {id} {test ? testStatus[test.status].label : "无记录"}
                            </Pill>
                          </button>
                        );
                      })}
                    {criterion.source === "finding" && finding && (
                      <Pill tone={levelInfo[finding.level]?.tone ?? "accent"}>
                        {criterion.levels?.find((level) => level.id === finding.level)?.description
                          ?? levelInfo[finding.level]?.label ?? "已按量表评阅"}
                      </Pill>
                    )}
                    {criterion.source === "finding" && finding && !finding.verified && finding.level !== "insufficient_evidence" && (
                      <Tag>引用的原文未核对上</Tag>
                    )}
                  </div>
                  {criterion.source === "finding" && finding && (
                    <div className="ml-11 mt-1.5">
                      <p className="text-ink-2">{finding.rationale}</p>
                      {finding.citations.length > 0 && (
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          {finding.citations.map((c, i) => <CitationChip key={i} citation={c} />)}
                        </div>
                      )}
                    </div>
                  )}
                  {criterion.source === "teacher_only" && (
                    <p className="ml-11 mt-1 text-xs text-ink-3">{criterion.description || "由教师评分"}</p>
                  )}
                  {score.criteria?.find((c) => c.id === criterion.id)?.teacher_reason && (
                    <p className="ml-11 mt-1 text-xs text-ink-2">
                      教师分 {score.criteria.find((c) => c.id === criterion.id)?.teacher_points} · {score.criteria.find((c) => c.id === criterion.id)?.teacher_reason}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>

          {refs.length > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-ink-3">依据</span>
              {refs.slice(0, 8).map((e) => <EvidenceChip key={e.id} evidence={e} tests={runTests} />)}
              {refs.length > 8 && (
                <button className="text-[11px] text-ink-3 hover:text-accent" onClick={() => nav.setTab("evidence")}>
                  另有 {refs.length - 8} 条
                </button>
              )}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-start gap-5">
          <Figure label="系统建议" value={score.suggested_score} max={score.max_score} pending="待定" sub={score.suggested_score === null ? `已确定 ${fmtScore(score.resolved_points)}` : undefined} muted={score.teacher_score !== null} />
          <Figure label="教师分" value={score.teacher_score} max={score.max_score} pending="—" strong />
          <Tip label={locked ?? "填写或修改教师分（需要写明原因）"}>
            <span>
              <Button
                size="sm"
                variant={effective === null ? "primary" : "secondary"}
                icon={locked ? <Lock size={12} /> : <PencilLine size={12} />}
                disabled={Boolean(locked)}
                onClick={(e) => {
                  e.stopPropagation();
                  onEdit(!editing);
                }}
              >
                {effective === null ? "评分" : "改分"}
              </Button>
            </span>
          </Tip>
        </div>
      </div>

      <AnimatePresence initial={false}>
        {editing && !locked && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.25, ease }}
            // 表单展开后整项滚入视野，避免落在屏幕下方看不到。
            onAnimationComplete={() => ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" })}
            className="overflow-hidden"
          >
            {score.criteria?.length
              ? <div className="space-y-3 border-t border-line bg-surface-2/60 px-5 py-4">
                  {score.criteria.map((c) => <CriterionForm key={c.id} criterion={c}
                    title={criteria.find((rule) => rule.id === c.id)?.title ?? c.id} data={data} onSaved={onSaved} />)}
                </div>
              : <ScoreForm submission={data.submission_id} score={score} teacherOnly={teacherOnly} onClose={() => onEdit(false)} onSaved={onSaved} />}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function CriterionForm({ criterion, data, title, onSaved }: {
  criterion: CriterionScore; data: SubmissionDetail; title: string; onSaved: (value: SubmissionDetail) => void;
}) {
  const query = useQueryClient();
  const [value, setValue] = useState(String(criterion.teacher_points ?? criterion.suggested_points ?? ""));
  const [reason, setReason] = useState(criterion.teacher_reason ?? "");
  const save = useMutation({
    mutationFn: () => put<SubmissionDetail>(`/submissions/${data.submission_id}/criteria/${criterion.id}/score`, {
      points: Number(value), reason, expected_result_revision: data.result_revision,
    }),
    onSuccess: (updated) => {
      query.setQueryData(["submission", data.submission_id], updated);
      for (const key of ["submission-audit", "batch", "grades", "overview"]) query.invalidateQueries({ queryKey: [key] });
      onSaved(updated);
    },
  });
  return (
    <form className="space-y-2 rounded-lg border border-line bg-surface-1 p-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <p className="text-sm font-medium">{title} <span className="text-xs font-normal text-ink-3">满分 {criterion.max_points}</span></p>
      <p className="text-xs text-ink-2">{criterion.reason}
        {criterion.teacher_points === null && criterion.pending_max_points > 0 && ` · 待评 ${criterion.pending_max_points} 分`}
      </p>
      {criterion.needs_recheck && <p className="text-xs text-warn">相关证据已变化，请核对教师分。</p>}
      <div className="grid grid-cols-[100px_1fr_auto] items-end gap-2">
        <Field label="得分"><Input required type="number" min="0" step=".01" max={criterion.max_points} value={value} onChange={(e) => setValue(e.target.value)} /></Field>
        <Field label="评分理由"><Input required maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!value || !reason.trim()}>保存</Button>
      </div>
      {save.error && <ErrorNote error={save.error} />}
    </form>
  );
}

function Figure({
  label,
  value,
  max,
  pending,
  sub,
  strong,
  muted,
}: {
  label: string;
  value: number | null;
  max: number;
  pending: string;
  sub?: string;
  strong?: boolean;
  muted?: boolean;
}) {
  return (
    <div className="w-[76px] text-right">
      <div className="text-[11px] text-ink-3">{label}</div>
      <div className={clsx("num mt-0.5 text-[17px] leading-tight", strong && value !== null && "font-semibold", muted && "text-ink-3")}>
        {value === null ? <span className="text-ink-3">{pending}</span> : fmtScore(value)}
        {value !== null && <span className="text-xs font-normal text-ink-3"> / {max}</span>}
      </div>
      {sub && <div className="num mt-0.5 text-[11px] text-ink-3">{sub}</div>}
    </div>
  );
}

function ScoreForm({
  submission,
  score,
  teacherOnly,
  onClose,
  onSaved,
}: {
  submission: string;
  score: Score;
  teacherOnly: boolean;
  onClose: () => void;
  onSaved: (updated: SubmissionDetail) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [value, setValue] = useState(String(score.teacher_score ?? score.suggested_score ?? ""));
  const [reason, setReason] = useState("");
  const number = Number(value);
  const valid = value.trim() !== "" && Number.isFinite(number) && number >= 0 && number <= score.max_score;
  const save = useMutation({
    mutationFn: () => post<SubmissionDetail>(`/submissions/${submission}/scores/${score.id}`, { score: number, reason: reason.trim() }),
    onSuccess: (updated) => {
      queryClient.setQueryData(["submission", submission], updated);
      queryClient.invalidateQueries({ queryKey: ["submission-audit", submission] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      toast("ok", `已记录「${score.title}」教师分 ${number}`);
      onClose();
      onSaved(updated);
    },
  });
  return (
    <form
      className="mt-4 grid grid-cols-[140px_1fr_auto] items-end gap-3 rounded-xl border border-line bg-surface-2 p-3.5"
      onClick={(e) => e.stopPropagation()}
      onSubmit={(e) => {
        e.preventDefault();
        if (valid && reason.trim()) save.mutate();
      }}
    >
      <Field label="教师分" hint={`0 – ${score.max_score}`}>
        <Input
          autoFocus
          inputMode="decimal"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          aria-invalid={!valid}
          className={clsx("num", !valid && value !== "" && "border-bad")}
        />
      </Field>
      <Field label="原因" hint="必填，会保存在操作记录里">
        <Textarea rows={1} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="例如：结合答辩情况评定" className="min-h-9 resize-y" />
      </Field>
      <div className="flex gap-2">
        <Button type="button" variant="ghost" onClick={onClose}>取消</Button>
        <Button type="submit" variant="primary" icon={<Check size={14} />} loading={save.isPending} disabled={!valid || !reason.trim()}>
          保存
        </Button>
      </div>
      <div className="col-span-3 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
        <span>常用原因</span>
        {QUICK_REASONS.map((text) => (
          <button
            key={text}
            type="button"
            onClick={() => setReason(text)}
            className="rounded-md border border-line bg-surface-1 px-1.5 py-0.5 text-ink-2 transition-colors hover:border-accent hover:text-ink"
          >
            {text}
          </button>
        ))}
        <span className="ml-auto">
          教师分是这一项的总分（满分 {score.max_score}）
          {score.suggested_score === null && score.resolved_points > 0 && `，系统已能确定其中 ${fmtScore(score.resolved_points)} 分`}
          {teacherOnly && "，含答辩与现场表现"}
        </span>
      </div>
      {save.error && <div className="col-span-3"><ErrorNote error={save.error} /></div>}
    </form>
  );
}
