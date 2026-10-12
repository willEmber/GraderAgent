import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, BadgeCheck, Loader2, Undo2, UsersRound } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { Meter, ScoreRing } from "../components/charts";
import {
  Button, Card, Dialog, ease, ErrorNote, Field, Input, Notice, Page, Pill, Skeleton, Tabs, Tag, Textarea, Tip, useToast,
} from "../components/ui";
import { get, post, type SubmissionDetail } from "../lib/api";
import { flagOf, fmtScore, shortId, submissionStatus } from "../lib/format";
import { EvidenceTab, HistoryTab, MaterialsTab, PlanTab } from "./submission/OtherTabs";
import { ScoresTab } from "./submission/ScoresTab";
import { type TabId, useWorkbenchNav } from "./submission/shared";
import { TestsTab } from "./submission/TestsTab";

export function SubmissionPage() {
  const { id = "" } = useParams();
  const nav = useWorkbenchNav();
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
  const locked = data.busy ? "正在批改，完成后才能修改" : approved ? "已批准的成绩不能直接修改，请先退回" : null;
  const tabs: { id: TabId; label: string; count?: number }[] = [
    { id: "scores", label: "评分", count: data.scores.length },
    { id: "tests", label: "测试", count: data.teacher_tests.length },
    { id: "evidence", label: "证据", count: data.evidence.length },
    { id: "materials", label: "材料" },
    { id: "plan", label: "适配计划" },
    { id: "history", label: "流水线与审计" },
  ];

  return (
    <Page>
      <Link
        to={data.batch_ids.length ? `/batches/${data.batch_ids[data.batch_ids.length - 1]}` : "/batches"}
        className="mb-4 inline-flex items-center gap-1 text-xs text-ink-3 hover:text-ink"
      >
        <ArrowLeft size={13} /> 返回批次
      </Link>
      <Summary data={data} locked={locked} approved={approved} />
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
          {nav.tab === "scores" && <ScoresTab data={data} locked={locked} />}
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

function Summary({ data, locked, approved }: { data: SubmissionDetail; locked: string | null; approved: boolean }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [returning, setReturning] = useState(false);
  const [personal, setPersonal] = useState(false);
  const status = submissionStatus[data.status];
  const unresolved = data.scores.filter((s) => (s.teacher_score ?? s.suggested_score) === null);
  const mustReview = data.scores.filter((s) => s.review_status === "NEEDS_REVIEW" && s.teacher_score === null);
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
      toast("ok", `${data.group_alias} 已批准，总分 ${fmtScore(updated.proposed_total)}`);
    },
    onError: (e) => toast("error", e.message),
  });

  const blocker = data.busy
    ? "正在批改"
    : data.scores.length === 0
      ? "尚无评分结果"
      : mustReview.length
        ? `还有 ${mustReview.length} 个子项需要教师评分`
        : null;

  return (
    <Card rise={false} className="relative overflow-hidden">
      <div className="flex items-stretch gap-8 p-6">
        <ScoreRing total={data.proposed_total} resolved={resolvedPoints} unresolved={unresolved.length} />

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="num text-[26px] font-semibold leading-none tracking-tight">{data.group_alias}</h1>
            <Pill tone={status.tone} solid>{data.busy ? "批改中" : status.label}</Pill>
            {data.busy && <Loader2 size={14} className="animate-spin text-ink-3" />}
            {data.flags.map((flag) => (
              <Tip key={flag} label={flagOf(flag).note || flag}>
                <span><Pill tone={flagOf(flag).tone}>{flagOf(flag).label}</Pill></span>
              </Tip>
            ))}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {data.draft && <Tag>Rubric 草稿</Tag>}
            {data.asset_provenance === "synthetic_development" && <Tag>合成测试资产</Tag>}
            {data.model && <Tag mono>{data.model}</Tag>}
            <Tip label={`原包 SHA-256 ${data.archive_hash}`}>
              <span><Tag mono>包 {data.archive_hash.slice(0, 10)}</Tag></span>
            </Tip>
            <Tag mono>{shortId(data.submission_id)}</Tag>
            {data.reviewer && <Tag>复核人 {data.reviewer}</Tag>}
          </div>

          <div className="mt-5 grid grid-cols-5 gap-4">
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
                    {!resolved && scores.length > 0 && <span className="ml-1 text-[11px] text-ink-3">待定</span>}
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
                退回重评
              </Button>
            ) : (
              <Tip label={blocker ?? "确认全部子项后批准为正式成绩"}>
                <span className="block">
                  <Button
                    className="w-full"
                    variant="primary"
                    icon={<BadgeCheck size={15} />}
                    disabled={Boolean(blocker)}
                    loading={approve.isPending}
                    onClick={() => approve.mutate()}
                  >
                    批准成绩
                  </Button>
                </span>
              </Tip>
            )}
            <Button className="w-full" variant="ghost" icon={<UsersRound size={15} />} onClick={() => setPersonal(true)}>
              个人调整分
              {data.personal_adjustments.length > 0 && <span className="num text-ink-3">· {data.personal_adjustments.length}</span>}
            </Button>
          </div>
          <p className="text-[11px] leading-relaxed text-ink-3">
            {approved
              ? "已批准。需要修改时先退回，退回原因会写入审计。"
              : blocker
                ? `${blocker}，暂不能批准。`
                : "全部子项已有分数。批准后才可导出，批准前仍可逐项修改。"}
          </p>
        </div>
      </div>

      {(data.manual_review_reasons.length > 0 || data.import_error || data.pipeline_error) && !approved && (
        <div className="border-t border-line bg-surface-2/50 px-6 py-3">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs">
            <span className="font-medium text-ink-2">需人工处理</span>
            {data.import_error && <Tag>导入被拒绝：{data.import_error}</Tag>}
            {data.pipeline_error && <Tag>流水线异常 {data.pipeline_error}（平台问题）</Tag>}
            {data.manual_review_reasons.map((reason) => <Tag key={reason}>{reason}</Tag>)}
          </div>
        </div>
      )}

      <ReturnDialog open={returning} onOpenChange={setReturning} data={data} onDone={refresh} />
      <PersonalDialog open={personal} onOpenChange={setPersonal} data={data} locked={locked} onDone={refresh} />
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
      toast("ok", `${data.group_alias} 已退回，可重新改分或重跑`);
      setReason("");
      onOpenChange(false);
    },
  });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`退回 ${data.group_alias}`}
      description="退回后状态变为待复核，已有的教师分与自动原分都会保留。"
    >
      <Field label="退回原因" hint="必填，写入审计记录">
        <Textarea autoFocus rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
      </Field>
      {data.status === "EXPORTED" && (
        <div className="mt-3"><Notice>这份成绩已导出过。退回后需重新批准并再次导出，旧导出文件不会自动撤回。</Notice></div>
      )}
      {mutation.error && <div className="mt-3"><ErrorNote error={mutation.error} /></div>}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
        <Button variant="danger" loading={mutation.isPending} disabled={!reason.trim()} onClick={() => mutation.mutate()}>
          确认退回
        </Button>
      </div>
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
      toast("ok", `已记录 ${alias} 的个人调整 ${value > 0 ? "+" : ""}${value}`);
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
      description="答辩与个人表现只能由教师输入。个人调整与小组分分开记录，不覆盖小组原分。"
      width={520}
    >
      {latest.length > 0 ? (
        <table className="mb-5 w-full text-[13px]">
          <thead>
            <tr className="text-left text-[11px] text-ink-3">
              <th className="pb-1.5 font-normal">成员代号</th>
              <th className="pb-1.5 text-right font-normal">小组分</th>
              <th className="pb-1.5 text-right font-normal">调整</th>
              <th className="pb-1.5 text-right font-normal">个人最终</th>
            </tr>
          </thead>
          <tbody>
            {latest.map((p) => (
              <tr key={p.student_alias} className="border-t border-line" title={`${p.actor}：${p.reason}`}>
                <td className="py-2 font-mono text-xs">{p.student_alias}</td>
                <td className="num py-2 text-right text-ink-2">{data.proposed_total === null ? "未决" : fmtScore(data.proposed_total)}</td>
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
            <Field label="成员代号" hint="字母、数字、_ 或 -">
              <Input value={alias} onChange={(e) => setAlias(e.target.value)} placeholder={`${data.group_alias}_P001`} className="font-mono" />
            </Field>
            <Field label="调整分" hint="可为负数">
              <Input value={adjustment} onChange={(e) => setAdjustment(e.target.value)} inputMode="decimal" placeholder="例如 -2" className="num" />
            </Field>
          </div>
          <Field label="原因" hint="必填，写入审计记录">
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
