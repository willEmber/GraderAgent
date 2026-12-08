import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, BadgeCheck, Loader2, Pencil, PencilLine, Plus, Undo2, UsersRound, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { Meter, ScoreRing } from "../components/charts";
import {
  Button, Card, Dialog, ease, ErrorNote, Field, Input, Notice, Page, Pill, Skeleton, Tabs, Tag, Textarea, Tip, useToast,
} from "../components/ui";
import { get, post, type SubmissionDetail, type TestStatus } from "../lib/api";
import { flagOf, fmtScore, submissionStatus, testStatus } from "../lib/format";
import { EvidenceTab, HistoryTab, MaterialsTab, PlanTab } from "./submission/OtherTabs";
import { ScoresTab } from "./submission/ScoresTab";
import { awaitsTeacher, type TabId, useWorkbenchNav } from "./submission/shared";
import { TestsTab } from "./submission/TestsTab";

export function SubmissionPage() {
  const { id = "" } = useParams();
  const nav = useWorkbenchNav();
  // 从顶部直达某个评分项：切到评分页签，定位并打开它的评分表单。
  const [jump, setJump] = useState<string | null>(null);
  const goScore = (item: string) => {
    if (nav.tab !== "scores") nav.setTab("scores");
    setJump(item);
  };
  const { data, error } = useQuery({
    queryKey: ["submission", id],
    queryFn: () => get<SubmissionDetail>(`/submissions/${id}`),
    refetchInterval: (query) => (query.state.data?.busy ? 2000 : false),
  });

  if (error) return <Page><ErrorNote error={error} /></Page>;
  if (!data)
    return (
      <Page>
        <Skeleton className="h-52" />
        <Skeleton className="mt-4 h-96" />
      </Page>
    );

  const approved = data.status === "APPROVED" || data.status === "EXPORTED";
  const locked = data.busy ? "正在批改，完成后才能修改" : approved ? "成绩已确认，修改前请先撤销确认" : null;
  const tabs: { id: TabId; label: string; count?: number }[] = [
    { id: "scores", label: "评分", count: data.scores.length },
    ...(data.stages.includes("execute") ? [{ id: "tests" as const, label: "测试", count: data.teacher_tests.length }] : []),
    { id: "evidence", label: "评分依据", count: data.evidence.length },
    { id: "materials", label: "作业材料" },
    ...(data.stages.includes("interpret") ? [{ id: "plan" as const, label: "运行方式" }] : []),
    { id: "history", label: "处理与操作记录" },
  ];

  return (
    <Page>
      <Link to={data.batch_ids.length ? `/batches/${data.batch_ids[0]}` : "/homework"} className="mb-4 inline-flex items-center gap-1 text-xs text-ink-3 hover:text-ink">
        <ArrowLeft size={13} /> 返回作业管理
      </Link>
      <Summary data={data} locked={locked} approved={approved} onScore={goScore} />
      <div className="mt-6">
        <Tabs id="workbench" tabs={tabs} value={nav.tab} onChange={nav.setTab} />
      </div>
      <AnimatePresence mode="wait">
        <motion.div
          key={nav.tab}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2, ease }}
          className="mt-5"
        >
          {nav.tab === "scores" && <ScoresTab data={data} locked={locked} jump={jump} onJumped={() => setJump(null)} />}
          {nav.tab === "tests" && <TestsTab data={data} />}
          {nav.tab === "evidence" && <EvidenceTab data={data} />}
          {nav.tab === "materials" && <MaterialsTab data={data} />}
          {nav.tab === "plan" && <PlanTab data={data} />}
          {nav.tab === "history" && <HistoryTab data={data} />}
        </motion.div>
      </AnimatePresence>
    </Page>
  );
}

// 后端给出的待处理原因里带有内部代码，展示前换成通俗说法。
function plainReason(reason: string): string {
  const flag = /^标记 (\w+)$/.exec(reason);
  if (flag) return flagOf(flag[1]).label;
  return reason.replace(/^(\S+) (REVIEW|NOT_RUN|INFRA_ERROR)：/, (_, id, status: TestStatus) => `测试 ${id} ${testStatus[status].label}：`);
}

function Summary({
  data,
  locked,
  approved,
  onScore,
}: {
  data: SubmissionDetail;
  locked: string | null;
  approved: boolean;
  onScore: (item: string) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [returning, setReturning] = useState(false);
  const [personal, setPersonal] = useState(false);
  const [roster, setRoster] = useState(false);
  const status = submissionStatus[data.status];
  const unresolved = data.scores.filter((s) => (s.teacher_score ?? s.suggested_score) === null);
  const waiting = data.scores.filter(awaitsTeacher);
  // 待评项目已单独列成可点的入口，同一件事的文字提醒不再重复。
  const otherReasons = data.manual_review_reasons.filter((reason) => !waiting.some((s) => reason.startsWith(s.title)));
  const resolvedPoints = data.scores.reduce((sum, s) => sum + (s.teacher_score ?? s.suggested_score ?? s.resolved_points), 0);

  const refresh = (updated: SubmissionDetail) => {
    queryClient.setQueryData(["submission", data.submission_id], updated);
    queryClient.invalidateQueries({ queryKey: ["submission-audit", data.submission_id] });
    queryClient.invalidateQueries({ queryKey: ["overview"] });
    queryClient.invalidateQueries({ queryKey: ["batch"] });
  };
  const approve = useMutation({
    mutationFn: () => post<SubmissionDetail>(`/submissions/${data.submission_id}/approve`),
    onSuccess: (updated) => {
      refresh(updated);
      toast(
        "ok",
        updated.proposed_total === null
          ? `${data.label} 成绩已确认，仍有未评的项目可随时补评`
          : `${data.label} 成绩已确认，总分 ${fmtScore(updated.proposed_total)}`,
      );
    },
    onError: (e) => toast("error", e.message),
  });

  const blocker = data.busy
    ? "正在批改"
    : data.scores.length === 0
      ? "还没有批改结果"
      : null;
  // 未评的项目只作提醒，不妨碍确认成绩。
  const reminder = waiting.length ? `还有 ${waiting.length} 项等教师评分或核对` : null;

  return (
    <Card rise={false} className="relative overflow-hidden">
      <div className="flex items-stretch gap-8 p-6">
        <ScoreRing total={data.proposed_total} resolved={resolvedPoints} unresolved={unresolved.length}
          max={data.max_points ?? 100} pendingPoints={data.pending_max_points} />

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-[26px] font-semibold leading-none tracking-tight">{data.label}</h1>
            <Pill tone={status.tone} solid>{data.busy ? "批改中" : status.label}</Pill>
            {data.busy && <Loader2 size={14} className="animate-spin text-ink-3" />}
            {data.flags.map((flag) => (
              <Tip key={flag} label={flagOf(flag).note || flag}>
                <span><Pill tone={flagOf(flag).tone}>{flagOf(flag).label}</Pill></span>
              </Tip>
            ))}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {data.members.map((m) => m.student_id && <Tag key={m.key}>{data.members.length > 1 ? `${m.name} ` : "学号 "}{m.student_id}</Tag>)}
            {data.class_name && <Tag>{data.class_name}</Tag>}
            <Tip label={`原始压缩包的校验码：${data.archive_hash}`}>
              <span><Tag>原始文件已存档</Tag></span>
            </Tip>
            {data.reviewer && <Tag>确认人 {data.reviewer}</Tag>}
          </div>

          <div className="mt-5 grid grid-cols-[repeat(auto-fit,minmax(105px,1fr))] gap-4">
            {data.rubric.categories.map((category) => {
              const scores = data.scores.filter((s) => s.category === category.id);
              const resolved = scores.length > 0 && scores.every((s) => (s.teacher_score ?? s.suggested_score) !== null);
              const points = scores.reduce((sum, s) => sum + (s.teacher_score ?? s.suggested_score ?? s.resolved_points), 0);
              return (
                <div key={category.id} className="min-w-0">
                  <div className="truncate text-[11px] text-ink-3" title={category.title}>{category.title}</div>
                  <div className="num mb-1.5 mt-0.5 text-[13px]">
                    <span className="font-semibold">{scores.length ? fmtScore(points, 1) : "—"}</span>
                    <span className="text-ink-3"> / {category.max_score}</span>
                    {!resolved && scores.length > 0 && <span className="ml-1 text-[11px] text-ink-3">未评完</span>}
                  </div>
                  <Meter value={points} max={category.max_score} partial={!resolved} tone={resolved ? "accent" : "warn"} />
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex w-[232px] shrink-0 flex-col justify-between gap-3 border-l border-line pl-6">
          <div className="space-y-2">
            {approved ? (
              <Button className="w-full" icon={<Undo2 size={15} />} onClick={() => setReturning(true)}>
                撤销确认
              </Button>
            ) : (
              <>
              {waiting.length > 0 && !locked && (
                <Button className="w-full" variant="primary" icon={<PencilLine size={15} />} onClick={() => onScore(waiting[0].id)}>
                  去评分 · 还有 {waiting.length} 项
                </Button>
              )}
              <Tip label={blocker ?? reminder ?? "各项分数无误后，确认为正式成绩"}>
                <span className="block">
                  <Button
                    className="w-full"
                    variant={waiting.length > 0 && !locked ? "secondary" : "primary"}
                    icon={<BadgeCheck size={15} />}
                    disabled={Boolean(blocker)}
                    loading={approve.isPending}
                    onClick={() => approve.mutate()}
                  >
                    确认成绩
                  </Button>
                </span>
              </Tip>
              </>
            )}
            <Button className="w-full" variant="ghost" icon={<UsersRound size={15} />} onClick={() => setPersonal(true)}>
              个人调整分
              {data.personal_adjustments.length > 0 && <span className="num text-ink-3">· {data.personal_adjustments.length}</span>}
            </Button>
            <Button className="w-full" variant="ghost" icon={<Pencil size={15} />} onClick={() => setRoster(true)}>
              成员名单
              <span className="num text-ink-3">· {data.members.length}</span>
            </Button>
          </div>
          <p className="text-[11px] leading-relaxed text-ink-3">
            {approved
              ? "成绩已确认。需要修改时请先撤销确认。"
              : blocker
                ? `${blocker}，暂时不能确认成绩。`
                : reminder
                  ? `${reminder}，不影响确认；撤销确认后可以随时补评。`
                  : "各项都已有分数，确认前仍可逐项修改。"}
          </p>
        </div>
      </div>

      {(waiting.length > 0 || otherReasons.length > 0 || data.import_error || data.pipeline_error) && !approved && (
        <div className="border-t border-line bg-surface-2/50 px-6 py-3">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs">
            <span className="font-medium text-ink-2">{waiting.length > 0 ? "等您处理" : "提醒"}</span>
            {waiting.map((score) => (
              <button
                key={score.id}
                disabled={Boolean(locked)}
                onClick={() => onScore(score.id)}
                className="group inline-flex items-center gap-1.5 rounded-md border border-warn/40 bg-warn/10 px-2 py-1 font-medium text-ink transition-colors hover:border-accent hover:bg-accent-soft disabled:opacity-60"
              >
                {score.title}
                <span className="font-normal text-ink-2">· {score.suggested_score === null ? "去评分" : "去核对"}</span>
                <ArrowRight size={12} className="text-ink-3 transition-transform group-hover:translate-x-0.5 group-hover:text-accent" />
              </button>
            ))}
            {data.import_error && <Tag>压缩包没有通过安全检查，未能导入</Tag>}
            {data.pipeline_error && <Tag>这份作业没有处理完，可以重新批改</Tag>}
            {otherReasons.map((reason) => <Tag key={reason}>{plainReason(reason)}</Tag>)}
          </div>
        </div>
      )}

      <ReturnDialog open={returning} onOpenChange={setReturning} data={data} onDone={refresh} />
      <PersonalDialog open={personal} onOpenChange={setPersonal} data={data} locked={locked} onDone={refresh} />
      {roster && <MembersDialog onOpenChange={setRoster} data={data} locked={locked} onDone={refresh} />}
    </Card>
  );
}

function ReturnDialog({
  open,
  onOpenChange,
  data,
  onDone,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  data: SubmissionDetail;
  onDone: (updated: SubmissionDetail) => void;
}) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: () => post<SubmissionDetail>(`/submissions/${data.submission_id}/return`, { reason: reason.trim() }),
    onSuccess: (updated) => {
      onDone(updated);
      toast("ok", `已撤销 ${data.label} 的成绩确认，可以重新改分`);
      setReason("");
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`撤销 ${data.label} 的成绩确认`}
      description="撤销后可以重新改分，已经填写的分数都会保留。"
    >
      <Field label="原因" hint="必填，会保存在操作记录里">
        <Textarea autoFocus rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
      {data.status === "EXPORTED" && (
        <div className="mt-3"><Notice>这份成绩已经导出过。撤销后需要重新确认并再次导出，之前导出的文件不会自动更新。</Notice></div>
      )}
      {mutation.error && <div className="mt-3"><ErrorNote error={mutation.error} /></div>}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
        <Button variant="danger" loading={mutation.isPending} disabled={!reason.trim()} onClick={() => mutation.mutate()}>
          撤销确认
        </Button>
      </div>
    </Dialog>
  );
}

// 成员名单默认取自提交的报告；读错或漏人时由教师在这里更正，更正后的名单不会再被自动覆盖。
function MembersDialog({
  onOpenChange,
  data,
  locked,
  onDone,
}: {
  onOpenChange: (open: boolean) => void;
  data: SubmissionDetail;
  locked: string | null;
  onDone: (updated: SubmissionDetail) => void;
}) {
  const toast = useToast();
  const blank = { key: "", name: "", student_id: "", role: "" };
  const [members, setMembers] = useState(data.members.length ? data.members : [blank]);
  const [className, setClassName] = useState(data.class_name);
  const [groupNo, setGroupNo] = useState(data.group_no);
  const filled = members.filter((m) => m.name.trim() || m.student_id.trim());
  const ids = filled.map((m) => m.student_id.trim()).filter(Boolean);
  const problem = filled.some((m) => !m.name.trim())
    ? "每位成员都要填姓名"
    : ids.some((id) => !/^[A-Za-z0-9_-]{1,32}$/.test(id))
      ? "学号只能包含字母、数字、_ 或 -"
      : new Set(ids).size !== ids.length
        ? "学号不能重复"
        : null;
  const edit = (index: number, patch: Partial<(typeof members)[number]>) =>
    setMembers(members.map((m, i) => (i === index ? { ...m, ...patch } : m)));
  const mutation = useMutation({
    mutationFn: () =>
      post<SubmissionDetail>(`/submissions/${data.submission_id}/members`, {
        members: filled,
        class_name: className,
        group_no: groupNo,
      }),
    onSuccess: (updated) => {
      onDone(updated);
      toast("ok", "成员名单已更新");
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title="成员名单"
      description="名单默认取自提交的实验报告，由学生自己填写。读错或漏人时可以在这里更正，成绩表和导出的成绩单会按这份名单逐人列出。"
      width={600}
    >
      {locked ? (
        <Notice>{locked}。</Notice>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-[1fr_1fr_1.2fr_28px] gap-2 text-[11px] text-ink-3">
            <span>姓名</span>
            <span>学号</span>
            <span>分工（选填）</span>
            <span />
          </div>
          {members.map((m, index) => (
            <div key={index} className="grid grid-cols-[1fr_1fr_1.2fr_28px] items-center gap-2">
              <Input value={m.name} onChange={(e) => edit(index, { name: e.target.value })} maxLength={40} aria-label="姓名" />
              <Input value={m.student_id} onChange={(e) => edit(index, { student_id: e.target.value })} maxLength={32} className="num" aria-label="学号" />
              <Input value={m.role} onChange={(e) => edit(index, { role: e.target.value })} maxLength={80} aria-label="分工" />
              <button
                onClick={() => setMembers(members.filter((_, i) => i !== index))}
                className="grid size-7 place-items-center rounded-md text-ink-3 transition-colors hover:bg-surface-2 hover:text-ink"
                title="移除这位成员"
                aria-label="移除这位成员"
              >
                <X size={14} />
              </button>
            </div>
          ))}
          <Button size="sm" variant="ghost" icon={<Plus size={14} />} disabled={members.length >= 20} onClick={() => setMembers([...members, blank])}>
            添加成员
          </Button>
          <div className="grid grid-cols-2 gap-3 pt-1">
            <Field label="班级">
              <Input value={className} onChange={(e) => setClassName(e.target.value)} maxLength={40} />
            </Field>
            <Field label="小组编号">
              <Input value={groupNo} onChange={(e) => setGroupNo(e.target.value)} maxLength={40} />
            </Field>
          </div>
          {problem && <p className="text-xs text-ink-3">{problem}</p>}
          {mutation.error && <ErrorNote error={mutation.error} />}
          <div className="flex justify-end">
            <Button variant="primary" loading={mutation.isPending} disabled={Boolean(problem)} onClick={() => mutation.mutate()}>
              保存名单
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

function PersonalDialog({
  open,
  onOpenChange,
  data,
  locked,
  onDone,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  data: SubmissionDetail;
  locked: string | null;
  onDone: (updated: SubmissionDetail) => void;
}) {
  const toast = useToast();
  const [alias, setAlias] = useState("");
  const [adjustment, setAdjustment] = useState("");
  const [reason, setReason] = useState("");
  // 同一成员多次调整时，以最后一条为准（与导出逻辑一致）。
  const latest = [...new Map(data.personal_adjustments.map((p) => [p.student_alias, p])).values()];
  const nameOf = (key: string) => {
    const member = data.members.find((m) => m.key === key);
    return member ? [member.name, member.student_id].filter(Boolean).join(" ") : key;
  };
  const value = Number(adjustment);
  const valid = /^[A-Za-z0-9_-]{1,64}$/.test(alias) && adjustment.trim() !== "" && Number.isFinite(value) && reason.trim();
  const mutation = useMutation({
    mutationFn: () =>
      post<SubmissionDetail>(`/submissions/${data.submission_id}/personal`, {
        student_alias: alias,
        adjustment: value,
        reason: reason.trim(),
      }),
    onSuccess: (updated) => {
      onDone(updated);
      toast("ok", `已记录 ${nameOf(alias)} 的个人调整 ${value > 0 ? "+" : ""}${value}`);
      setAlias("");
      setAdjustment("");
      setReason("");
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="个人调整分"
      description="用于体现答辩和个人表现的差异，只能由教师填写。个人调整单独记录，不会改动小组分。"
      width={520}
    >
      {latest.length > 0 ? (
        <table className="mb-5 w-full text-[13px]">
          <thead>
            <tr className="text-left text-[11px] text-ink-3">
              <th className="pb-1.5 font-normal">成员</th>
              <th className="pb-1.5 text-right font-normal">小组分</th>
              <th className="pb-1.5 text-right font-normal">调整</th>
              <th className="pb-1.5 text-right font-normal">个人最终</th>
            </tr>
          </thead>
          <tbody>
            {latest.map((p) => (
              <tr key={p.student_alias} className="border-t border-line" title={`${p.actor}：${p.reason}`}>
                <td className="py-2 text-xs">{nameOf(p.student_alias)}</td>
                <td className="num py-2 text-right text-ink-2">{data.proposed_total === null ? "待定" : fmtScore(data.proposed_total)}</td>
                <td className="num py-2 text-right">{p.teacher_adjustment > 0 ? "+" : ""}{p.teacher_adjustment}</td>
                <td className="num py-2 text-right font-semibold">
                  {data.proposed_total === null ? "—" : fmtScore(data.proposed_total + p.teacher_adjustment)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="mb-5 rounded-lg bg-surface-2 px-3 py-2.5 text-[13px] text-ink-3">尚无个人调整，成员成绩与小组分一致。</p>
      )}
      {locked ? (
        <Notice>{locked}。</Notice>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            {data.members.length > 0 ? (
              <Field label="成员" hint="名单取自提交的报告">
                <select
                  value={alias}
                  onChange={(e) => setAlias(e.target.value)}
                  className="h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-ink transition-colors focus:border-accent focus:outline-none"
                >
                  <option value="">请选择</option>
                  {data.members.map((m) => (
                    <option key={m.key} value={m.key}>{nameOf(m.key)}</option>
                  ))}
                </select>
              </Field>
            ) : (
              <Field label="学号" hint="报告里没有成员名单，请填学号">
                <Input value={alias} onChange={(e) => setAlias(e.target.value)} placeholder="例如 2025101001" className="num" />
              </Field>
            )}
            <Field label="调整分" hint="可为负数">
              <Input value={adjustment} onChange={(e) => setAdjustment(e.target.value)} inputMode="decimal" placeholder="例如 -2" className="num" />
            </Field>
          </div>
          <Field label="原因" hint="必填，会保存在操作记录里">
            <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="例如：答辩中未能说明自己负责的模块" />
          </Field>
          {mutation.error && <ErrorNote error={mutation.error} />}
          <div className="flex justify-end">
            <Button variant="primary" loading={mutation.isPending} disabled={!valid} onClick={() => mutation.mutate()}>
              记录调整
            </Button>
          </div>
        </div>
      )}
    </Dialog>
  );
}
