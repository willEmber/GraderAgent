import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Boxes, CheckCircle2, FileStack, Gauge, Hourglass } from "lucide-react";
import { Link } from "react-router";
import { CountUp, Meter, StackedBar, Stat, TestLegend, TestMatrix } from "../components/charts";
import { AuditList } from "../components/AuditList";
import { SystemStatus } from "../components/SystemStatus";
import { Button, Card, Empty, ErrorNote, Page, PageHeader, Pill, Skeleton, Stagger } from "../components/ui";
import { get, type Overview as OverviewData, type SubmissionStatus, type TestStatus } from "../lib/api";
import { flagOf, submissionStatus, testStatus } from "../lib/format";

const STAT_LINK = "block rounded-[14px] transition-colors hover:bg-surface-2";

export function Overview() {
  const { data, error } = useQuery({
    queryKey: ["overview"],
    queryFn: () => get<OverviewData>("/overview"),
  });

  if (error) return <Page><ErrorNote error={error} /></Page>;
  if (!data)
    return (
      <Page>
        <Skeleton className="mb-7 h-12 w-72" />
        <div className="grid grid-cols-4 gap-4">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-[118px]" />)}
        </div>
        <Skeleton className="mt-4 h-80" />
      </Page>
    );

  const status = (key: SubmissionStatus) => data.status_counts[key] ?? 0;
  const flags = Object.entries(data.flag_counts).sort((a, b) => b[1] - a[1]);

  return (
    <Page>
      <PageHeader
        eyebrow="总览"
        title="批改进度"
        description="分数由系统按评分标准自动汇总；证据不足的项目不会按 0 分计算，正式成绩以教师确认为准。"
        actions={
          <Link to="/homework">
            <Button variant="primary" icon={<Boxes size={15} />}>管理作业</Button>
          </Link>
        }
      />

      <SystemStatus />

      {data.counts.submissions === 0 ? (
        <Card rise={false}>
          <Empty
            icon={<FileStack size={20} />}
            title="还没有导入任何作业"
            action={
              <Link to={data.counts.assignments ? "/homework" : "/assignments"}>
                <Button variant="primary" icon={<ArrowRight size={15} />}>
                  {data.counts.assignments ? "导入学生作业" : "先设置评分标准"}
                </Button>
              </Link>
            }
          >
            先在“评分标准”页启用评分标准，再到“作业管理”上传学生提交的压缩包。
          </Empty>
        </Card>
      ) : (
        <Stagger className="grid grid-cols-12 gap-4">
          <Card className="col-span-3">
            <Stat
              label="作业总数"
              value={<CountUp value={data.counts.submissions} />}
              sub="在“作业管理”里上传或删除"
              icon={<FileStack size={16} />}
            />
          </Card>
          <Card className="col-span-3">
            <Link to="/homework?view=list&filter=PENDING" className={STAT_LINK} title="查看这些作业">
            <Stat
              label="待教师处理"
              value={<CountUp value={status("NEEDS_REVIEW") + status("READY_FOR_REVIEW")} />}
              sub={`其中 ${status("READY_FOR_REVIEW")} 份只差确认`}
              icon={<Hourglass size={16} />}
            />
            </Link>
          </Card>
          <Card className="col-span-3">
            <Link to="/homework?view=list&filter=DONE" className={STAT_LINK} title="查看这些作业">
            <Stat
              label="已确认成绩"
              value={<CountUp value={status("APPROVED") + status("EXPORTED")} />}
              sub={`已导出 ${status("EXPORTED")} 份`}
              icon={<CheckCircle2 size={16} />}
            />
            </Link>
          </Card>
          <Card className="col-span-3">
            <Stat
              label="平均总分"
              value={
                data.average_total === null ? (
                  <span className="text-ink-3">待定</span>
                ) : (
                  <CountUp value={data.average_total} digits={1} />
                )
              }
              sub={
                data.resolved_count
                  ? `只统计总分已确定的 ${data.resolved_count} 份`
                  : "还没有总分已确定的作业"
              }
              icon={<Gauge size={16} />}
            />
          </Card>

          <Card
            className="col-span-8"
            title="测试结果一览"
            hint="每一格是系统独立运行一项测试的结果，学生自己声称的“通过”不计入。"
            actions={<TestLegend />}
          >
            <div className="px-5 pb-5 pt-4">
              {data.matrix.length ? (
                <TestMatrix cases={data.test_cases} rows={data.matrix} />
              ) : (
                <Empty title="还没有测试结果">开始批改后，这里会列出每份作业的测试结果。</Empty>
              )}
            </div>
          </Card>

          <div className="col-span-4 flex flex-col gap-4">
            <Card title="作业状态">
              <div className="px-5 pb-5 pt-4">
                <StackedBar
                  segments={(Object.keys(submissionStatus) as SubmissionStatus[]).map((key) => ({
                    key,
                    label: submissionStatus[key].label,
                    value: status(key),
                    tone: submissionStatus[key].tone,
                    to: `/homework?view=list&filter=${key}`,
                  }))}
                />
              </div>
            </Card>
            <Card title="需要留意的情况" hint="这些提示说明处理中遇到了什么，并不都代表学生做错了。" className="flex-1">
              <div className="space-y-3 px-5 pb-5 pt-4">
                {flags.length === 0 && <div className="text-[13px] text-ink-3">一切正常。</div>}
                {flags.map(([flag, count]) => {
                  const info = flagOf(flag);
                  return (
                    <Link key={flag} to="/homework?view=list&filter=FLAGGED" className="-mx-2 flex items-start justify-between gap-3 rounded-lg px-2 py-1 transition-colors hover:bg-surface-2">
                      <div className="min-w-0">
                        <Pill tone={info.tone}>{info.label}</Pill>
                        <div className="mt-1 text-xs text-ink-3">{info.note}</div>
                      </div>
                      <span className="num text-lg font-semibold">{count}</span>
                    </Link>
                  );
                })}
              </div>
            </Card>
          </div>

          <Card
            className="col-span-4"
            title="各部分平均得分率"
            hint="只统计该部分分数已全部确定的作业。"
          >
            <div className="space-y-4 px-5 pb-5 pt-4">
              {data.category_rates.length === 0 && (
                <div className="text-[13px] text-ink-3">还没有分数完全确定的作业。</div>
              )}
              {data.category_rates.map((category) => (
                <div key={category.id}>
                  <div className="mb-1.5 flex items-baseline justify-between gap-3 text-[13px]">
                    <span className="truncate">{category.title}</span>
                    <span className="num shrink-0 text-ink-2">
                      <span className="font-semibold text-ink">{(category.rate * 100).toFixed(0)}%</span>
                      <span className="ml-1.5 text-xs text-ink-3">{category.count} 份</span>
                    </span>
                  </div>
                  <Meter value={category.rate} />
                </div>
              ))}
            </div>
          </Card>

          <Card className="col-span-3" title="测试结果分布" hint="全部作业的测试结果合计。">
            <div className="px-5 pb-5 pt-4">
              <StackedBar
                segments={(Object.keys(testStatus) as TestStatus[]).map((key) => ({
                  key,
                  label: testStatus[key].label,
                  value: data.test_status_counts[key] ?? 0,
                  tone: testStatus[key].tone,
                }))}
              />
            </div>
          </Card>

          <Card className="col-span-5" title="近期操作" hint="导入、改分、确认与导出都会留下记录。">
            <div className="max-h-[280px] overflow-y-auto px-5 pb-4 pt-3">
              <AuditList events={data.recent_audit.slice(0, 12)} />
            </div>
          </Card>
        </Stagger>
      )}
    </Page>
  );
}
