import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowDown, ArrowUpRight, ChevronDown, Trophy } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { Meter } from "../components/charts";
import { Card, ease, Empty, ErrorNote, Pill, Skeleton, Tip } from "../components/ui";
import { get, type GradeItem, type GradeRow, type GradeSheet, type SubmissionStatus } from "../lib/api";
import { averageHint, fmtScore, levelInfo, submissionStatus, testStatus } from "../lib/format";

// 状态标签直接通向这份作业的评阅页，提示里说明进去能做什么。
const ENTER: Record<SubmissionStatus, string> = {
  IMPORTED: "查看这份作业",
  NEEDS_REVIEW: "去评阅：查看依据并给未评的项目评分",
  READY_FOR_REVIEW: "去确认：核对分数并确认成绩",
  APPROVED: "查看已确认的成绩",
  EXPORTED: "查看已导出的成绩",
};

/** 成绩表：按总分排名，逐部分列出得分；展开一行可看每个评分项的得分与评价。 */
export function GradeTable({ batchId, refreshKey }: { batchId: string; refreshKey: unknown }) {
  const { data, error } = useQuery({
    queryKey: ["grades", batchId, refreshKey],
    queryFn: () => get<GradeSheet>(`/batches/${batchId}/grades`),
  });
  const [sort, setSort] = useState<string>("rank");
  const [open, setOpen] = useState<string | null>(null);

  const rows = useMemo(() => {
    if (!data) return [];
    if (sort === "rank") return data.rows;
    const points = (row: GradeRow) => row.categories.find((c) => c.id === sort)?.points ?? -1;
    return [...data.rows].sort((a, b) => points(b) - points(a));
  }, [data, sort]);

  // 各部分平均分只统计该部分已评完的作业。
  const averages = useMemo(() => {
    const result = new Map<string, { value: number; count: number }>();
    data?.categories.forEach((category) => {
      const done = data.rows.flatMap((r) => r.categories.filter((c) => c.id === category.id && c.resolved));
      if (done.length) result.set(category.id, { value: done.reduce((n, c) => n + c.points, 0) / done.length, count: done.length });
    });
    return result;
  }, [data]);

  if (error) return <ErrorNote error={error} />;
  if (!data) return <Skeleton className="h-96" />;
  if (!data.rows.some((r) => r.graded))
    return (
      <Card rise={false}>
        <Empty icon={<Trophy size={20} />} title="还没有成绩">批改完成后，这里会列出每个小组各部分的得分、评价和排名。</Empty>
      </Card>
    );

  const pending = data.stats.provisional;
  const columns = { gridTemplateColumns: `56px 176px repeat(${data.categories.length}, minmax(80px, 1fr)) 104px 104px 28px` };
  return (
    <Card
      rise={false}
      title="成绩表与排名"
      hint={
        pending
          ? `按总分从高到低排名。提醒：有 ${pending} 份作业还有项目未评，暂按已评出的分数计，标有“暂计”。`
          : "按总分从高到低排名，分数相同的名次并列。"
      }
      actions={
        <dl className="flex shrink-0 gap-6 text-right">
          {[
            ["最高分", data.stats.highest],
            ["平均分", data.stats.average],
            ["最低分", data.stats.lowest],
          ].map(([label, value]) => (
            <div key={label as string}>
              <dt className="text-[11px] text-ink-3">{label}</dt>
              <dd className="num text-[17px] font-semibold leading-tight">{value === null ? "—" : fmtScore(value as number, 1)}</dd>
            </div>
          ))}
        </dl>
      }
    >
      <div className="overflow-x-auto px-2 pb-2 pt-4">
        <div className="min-w-[1080px]" role="table" aria-label="成绩表">
          <div role="row" style={columns} className="grid items-end gap-3 px-3 pb-2 text-[11px] text-ink-3">
            <SortHeader label="排名" active={sort === "rank"} onClick={() => setSort("rank")} />
            <span>成员</span>
            {data.categories.map((category) => (
              <SortHeader
                key={category.id}
                label={category.title}
                sub={`满分 ${category.max_score}`}
                active={sort === category.id}
                onClick={() => setSort(sort === category.id ? "rank" : category.id)}
              />
            ))}
            <span className="text-right">总分</span>
            <span>状态</span>
            <span />
          </div>

          {rows.map((row) => (
            <motion.div key={row.id} layout transition={{ duration: 0.35, ease }} className="border-t border-line">
              <div
                role="row" style={columns}
                onClick={() => setOpen(open === row.id ? null : row.id)}
                className={clsx(
                  "grid w-full cursor-pointer items-center gap-3 px-3 py-3 text-left transition-colors hover:bg-surface-2",
                  open === row.id && "bg-surface-2",
                )}
              >
                <Rank rank={row.rank} graded={row.graded} />
                <Who row={row} />
                {data.categories.map((category) => {
                  const cell = row.categories.find((c) => c.id === category.id);
                  return (
                    <span key={category.id} className="min-w-0">
                      {cell && cell.items.length ? (
                        <>
                          <span className="num text-[13px]">
                            <span className={clsx("font-semibold", !cell.resolved && "text-ink-2")}>{fmtScore(cell.points, 1)}</span>
                            {!cell.resolved && <span className="ml-1 text-[11px] text-ink-3">未评完</span>}
                          </span>
                          <span className="mt-1.5 block pr-3">
                            <Meter value={cell.points} max={category.max_score} partial={!cell.resolved} tone={cell.resolved ? "accent" : "warn"} />
                          </span>
                        </>
                      ) : (
                        <span className="text-ink-3">—</span>
                      )}
                    </span>
                  );
                })}
                <span className="num text-right">
                  {row.ranking_score === null ? (
                    <Tip label="尚未批改">
                      <span className="text-[13px] text-ink-3">待定</span>
                    </Tip>
                  ) : row.provisional ? (
                    <Tip label={`还有 ${row.unresolved_items} 项未评，这里只计入已评出的 ${fmtScore(row.ranking_score, 1)} 分；补评后总分会更新`}>
                      <span className="inline-block leading-tight">
                        <span className="block text-[19px] font-semibold tracking-tight text-ink-2">{fmtScore(row.ranking_score, 1)}</span>
                        <span className="block text-[11px] text-ink-3">暂计 · {row.unresolved_items} 项未评</span>
                      </span>
                    </Tip>
                  ) : (
                    <span className="text-[19px] font-semibold tracking-tight">{fmtScore(row.total, 1)}</span>
                  )}
                </span>
                <span>
                  <Tip label={ENTER[row.status]}>
                    <Link
                      to={`/submissions/${row.id}`}
                      onClick={(e) => e.stopPropagation()}
                      aria-label={`${row.label}：${ENTER[row.status]}`}
                      className="group/enter inline-flex items-center gap-1 rounded-full text-ink-3 hover:text-accent"
                    >
                      <Pill tone={submissionStatus[row.status].tone}>{submissionStatus[row.status].label}</Pill>
                      <ArrowUpRight size={13} className="transition-transform group-hover/enter:-translate-y-0.5 group-hover/enter:translate-x-0.5" />
                    </Link>
                  </Tip>
                </span>
                <button
                  aria-expanded={open === row.id}
                  aria-label={open === row.id ? "收起各部分得分" : "展开各部分得分"}
                  className="grid size-6 place-items-center rounded-md text-ink-3 hover:text-ink"
                >
                  <ChevronDown size={15} className={clsx("transition-transform", open === row.id && "rotate-180")} />
                </button>
              </div>
              <AnimatePresence initial={false}>
                {open === row.id && (
                  <motion.div
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: "auto", opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.3, ease }}
                    className="overflow-hidden"
                  >
                    <Detail row={row} sheet={data} />
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          ))}

          <div role="row" style={columns} className="grid items-center gap-3 border-t border-line-strong px-3 py-3 text-xs text-ink-2">
            <span />
            <span className="font-medium">平均</span>
            {data.categories.map((category) => {
              const average = averages.get(category.id);
              return (
                <Tip key={category.id} label={average ? averageHint(data.stats.ranked, data.stats.provisional) : "这一部分还没有评完的作业"}>
                  <span className="num">
                    {average ? (
                      <>
                        <span className="font-semibold text-ink">{fmtScore(average.value, 1)}</span>
                        <span className="ml-1 text-ink-3">{Math.round((average.value / category.max_score) * 100)}%</span>
                      </>
                    ) : (
                      "—"
                    )}
                  </span>
                </Tip>
              );
            })}
            <span className="num text-right font-semibold text-ink">{data.stats.average === null ? "—" : fmtScore(data.stats.average, 1)}</span>
            <span className="text-ink-3">{data.stats.ranked} 份已评</span>
            <span />
          </div>
        </div>
      </div>
    </Card>
  );
}

// 成员姓名与学号取自提交的实验报告；报告里没有成员表时显示上传的文件名。
function Who({ row }: { row: GradeRow }) {
  if (!row.members.length)
    return (
      <Tip label="没能从报告里读到成员名单，这里显示的是上传的文件名">
        <span className="block truncate text-[13px] font-semibold text-ink-2">{row.label}</span>
      </Tip>
    );
  return (
    <span className="min-w-0 space-y-0.5">
      {row.members.map((m) => (
        <span key={m.key} className="flex items-baseline gap-2">
          <span className="shrink-0 text-[13px] font-semibold">{m.name}</span>
          <span className="num truncate text-[11px] text-ink-3">{m.student_id}</span>
        </span>
      ))}
    </span>
  );
}

function SortHeader({ label, sub, active, onClick }: { label: string; sub?: string; active: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} className={clsx("min-w-0 text-left transition-colors hover:text-ink", active && "text-ink")} title={`按“${label}”从高到低排列`}>
      <span className="flex items-center gap-1">
        <span className="truncate">{label}</span>
        {active && <ArrowDown size={11} className="shrink-0 text-accent" />}
      </span>
      {sub && <span className="num block text-[10px] text-ink-3">{sub}</span>}
    </button>
  );
}

function Rank({ rank, graded }: { rank: number | null; graded: boolean }) {
  if (rank === null)
    return (
      <Tip label={graded ? "总分待定" : "尚未批改"}>
        <span className="grid size-7 place-items-center rounded-full border border-dashed border-line-strong text-xs text-ink-3">–</span>
      </Tip>
    );
  return (
    <span
      className={clsx(
        "num grid size-7 place-items-center rounded-full text-xs font-semibold",
        rank === 1 ? "bg-accent text-accent-ink" : rank <= 3 ? "border border-accent/50 bg-accent-soft text-ink" : "bg-surface-3 text-ink-2",
      )}
    >
      {rank}
    </span>
  );
}

// 一句话概括某一部分：测试通过情况、材料评阅结果、还有几项待评。
function summarize(items: GradeItem[]): string {
  const tests = items.flatMap((i) => i.tests);
  const findings = items.flatMap((i) => i.findings).filter((f) => f.level !== "insufficient_evidence");
  const waiting = items.filter((i) => i.score === null).length;
  const parts: string[] = [];
  if (tests.length) parts.push(`测试 ${tests.filter((t) => t.status === "PASS").length}/${tests.length} 项通过`);
  if (findings.length) {
    const counts = new Map<string, number>();
    findings.forEach((f) => counts.set(f.level, (counts.get(f.level) ?? 0) + 1));
    parts.push("材料评阅：" + [...counts].map(([level, n]) => `${(levelInfo[level]?.label ?? "已评阅")} ${n} 项`).join("、"));
  }
  if (waiting) parts.push(`${waiting} 项待教师评分`);
  return parts.join(" · ") || "暂无评价";
}

function Detail({ row, sheet }: { row: GradeRow; sheet: GradeSheet }) {
  return (
    <div className="border-t border-line bg-bg/40 px-5 py-5">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-[13px] font-semibold">
          {row.label} 各部分得分与评价
          {row.rank !== null && <span className="ml-2 font-normal text-ink-3">第 {row.rank} 名 / 共 {sheet.stats.ranked} 份{row.provisional ? "（暂计）" : ""}</span>}
        </h3>
        <Link to={`/submissions/${row.id}`} className="inline-flex items-center gap-1 text-xs text-ink-2 hover:text-accent">
          查看依据并评分 <ArrowUpRight size={13} />
        </Link>
      </div>
      {row.members.length > 0 && (
        <p className="mb-4 text-xs text-ink-2">
          {[row.class_name, row.group_no && `小组 ${row.group_no}`].filter(Boolean).map((text) => (
            <span key={text as string} className="mr-3 text-ink-3">{text}</span>
          ))}
          {row.members.map((m) => (
            <span key={m.key} className="mr-3">
              <span className="font-medium text-ink">{m.name}</span>
              {m.student_id && <span className="num ml-1">{m.student_id}</span>}
              {m.role && <span className="ml-1 text-ink-3">{m.role}</span>}
            </span>
          ))}
        </p>
      )}
      {!row.graded && <p className="text-[13px] text-ink-3">这份作业还没有批改。</p>}
      <div className="grid grid-cols-2 gap-x-8 gap-y-6">
        {sheet.categories.map((category) => {
          const cell = row.categories.find((c) => c.id === category.id);
          if (!cell || !cell.items.length) return null;
          return (
            <section key={category.id} className="min-w-0">
              <header className="flex items-baseline justify-between gap-3 border-b border-line pb-2">
                <h4 className="truncate text-[13px] font-semibold">{category.title}</h4>
                <span className="num shrink-0 text-[13px]">
                  <span className="text-[15px] font-semibold">{fmtScore(cell.points, 1)}</span>
                  <span className="text-ink-3"> / {category.max_score}</span>
                  {!cell.resolved && <span className="ml-1 text-[11px] text-ink-3">未评完</span>}
                </span>
              </header>
              <p className="mt-2 text-xs text-ink-2">{summarize(cell.items)}</p>
              <ul className="mt-2 space-y-2.5">
                {cell.items.map((item) => (
                  <li key={item.id} className="grid grid-cols-[1fr_64px] gap-3 text-[13px]">
                    <div className="min-w-0">
                      <div className="font-medium">{item.title}</div>
                      <ItemComment item={item} />
                    </div>
                    <div className="num text-right">
                      {item.score === null ? <span className="text-ink-3">待评</span> : <span className="font-semibold">{fmtScore(item.score)}</span>}
                      <span className="text-xs text-ink-3"> / {item.max_score}</span>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
    </div>
  );
}

function ItemComment({ item }: { item: GradeItem }) {
  const failed = item.tests.filter((t) => t.status !== "PASS");
  const reviewed = item.findings.filter((f) => f.level !== "insufficient_evidence");
  return (
    <div className="mt-1 space-y-1 text-xs leading-relaxed text-ink-2">
      {item.tests.length > 0 && (
        <p>
          测试 {item.tests.length - failed.length}/{item.tests.length} 项通过
          {failed.length > 0 && <>；{failed.map((t) => `${t.title}（${testStatus[t.status].label}）`).join("、")}</>}
        </p>
      )}
      {reviewed.map((finding, index) => (
        <p key={index}>
          <span className="mr-1.5 font-medium text-ink">{levelInfo[finding.level]?.label ?? "材料评阅"}</span>
          {finding.rationale}
        </p>
      ))}
      {item.findings.length > reviewed.length && item.teacher_score === null && <p className="text-ink-3">材料依据不足，系统未给出评价，需教师查看。</p>}
      {item.teacher_only && item.teacher_score === null && <p className="text-ink-3">含答辩与个人表现，需教师填写。</p>}
      {item.teacher_reason && (
        <p>
          <span className="mr-1.5 font-medium text-ink">教师评语</span>
          {item.teacher_reason}
        </p>
      )}
    </div>
  );
}
