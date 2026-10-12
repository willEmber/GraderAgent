import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Boxes, CheckCircle2, FileStack, Gauge, Hourglass } from "lucide-react";
import { Link } from "react-router";
import { CountUp, Meter, StackedBar, Stat, TestLegend, TestMatrix } from "../components/charts";
import { AuditList } from "../components/AuditList";
import { Button, Card, Empty, ErrorNote, Page, PageHeader, Pill, Skeleton, Stagger } from "../components/ui";
import { get, type Overview as OverviewData, type SubmissionStatus, type TestStatus } from "../lib/api";
import { flagOf, submissionStatus, testStatus } from "../lib/format";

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
        title="批改进度一览"
        description="建议分由程序按冻结 Rubric 汇总；未决项不会被折算成 0 分，正式成绩以教师批准为准。"
        actions={
          <Link to="/batches">
            <Button variant="primary" icon={<Boxes size={15} />}>查看批次</Button>
          </Link>
        }
      />

      {data.counts.submissions === 0 ? (
        <Card rise={false}>
          <Empty
            icon={<FileStack size={20} />}
            title="工作区里还没有提交"
            action={
              <Link to={data.counts.assignments ? "/batches" : "/assignments"}>
                <Button variant="primary" icon={<ArrowRight size={15} />}>
                  {data.counts.assignments ? "新建批次并导入" : "先冻结作业配置"}
                </Button>
              </Link>
            }
          >
            先在“作业配置”冻结 Rubric 与测试套件，再到“批次”上传学生提交的 ZIP。
          </Empty>
        </Card>
      ) : (
        <Stagger className="grid grid-cols-12 gap-4">
          <Card className="col-span-3">
            <Stat
              label="提交总数"
              value={<CountUp value={data.counts.submissions} />}
              sub={`${data.counts.batches} 个批次 · ${data.counts.assignments} 份冻结配置`}
              icon={<FileStack size={16} />}
            />
          </Card>
          <Card className="col-span-3">
            <Stat
              label="待教师复核"
              value={<CountUp value={status("NEEDS_REVIEW") + status("READY_FOR_REVIEW")} />}
              sub={`其中 ${status("READY_FOR_REVIEW")} 份各子项已齐备`}
              icon={<Hourglass size={16} />}
            />
          </Card>
          <Card className="col-span-3">
            <Stat
              label="已批准"
              value={<CountUp value={status("APPROVED") + status("EXPORTED")} />}
              sub={`已导出 ${status("EXPORTED")} 份`}
              icon={<CheckCircle2 size={16} />}
            />
          </Card>
          <Card className="col-span-3">
            <Stat
              label="平均总分"
              value={
                data.average_total === null ? (
                  <span className="text-ink-3">未决</span>
                ) : (
                  <CountUp value={data.average_total} digits={1} />
                )
              }
              sub={
                data.resolved_count
                  ? `仅统计总分已确定的 ${data.resolved_count} 份`
                  : "尚无总分已确定的提交"
              }
              icon={<Gauge size={16} />}
            />
          </Card>

          <Card
            className="col-span-8"
            title="教师独立测试矩阵"
            hint="每格是一次教师复跑的结果；学生自报的通过记录不计入此处。"
            actions={<TestLegend />}
          >
            <div className="px-5 pb-5 pt-4">
              {data.matrix.length ? (
                <TestMatrix cases={data.test_cases} rows={data.matrix} />
              ) : (
                <Empty title="还没有执行过测试">运行批次后，这里按提交列出 CORE 用例结果。</Empty>
              )}
            </div>
          </Card>

          <div className="col-span-4 flex flex-col gap-4">
            <Card title="提交状态">
              <div className="px-5 pb-5 pt-4">
                <StackedBar
                  segments={(Object.keys(submissionStatus) as SubmissionStatus[]).map((key) => ({
                    key,
                    label: submissionStatus[key].label,
                    value: status(key),
                    tone: submissionStatus[key].tone,
                  }))}
                />
              </div>
            </Card>
            <Card title="异常标记" hint="标记说明发生了什么，并不等同于学生失败。" className="flex-1">
              <div className="space-y-3 px-5 pb-5 pt-4">
                {flags.length === 0 && <div className="text-[13px] text-ink-3">没有异常标记。</div>}
                {flags.map(([flag, count]) => {
                  const info = flagOf(flag);
                  return (
                    <div key={flag} className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <Pill tone={info.tone}>{info.label}</Pill>
                        <div className="mt-1 text-xs text-ink-3">{info.note}</div>
                      </div>
                      <span className="num text-lg font-semibold">{count}</span>
                    </div>
                  );
                })}
              </div>
            </Card>
          </div>

          <Card
            className="col-span-4"
            title="五大类平均得分率"
            hint="只统计该大类全部子项已确定的提交。"
          >
            <div className="space-y-4 px-5 pb-5 pt-4">
              {data.category_rates.length === 0 && (
                <div className="text-[13px] text-ink-3">尚无大类分数完全确定的提交。</div>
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

          <Card className="col-span-3" title="测试结果分布" hint="全部提交的 CORE 用例合计。">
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

          <Card className="col-span-5" title="近期操作" hint="导入、改分、批准与导出都会留下审计记录。">
            <div className="max-h-[280px] overflow-y-auto px-5 pb-4 pt-3">
              <AuditList events={data.recent_audit.slice(0, 12)} />
            </div>
          </Card>
        </Stagger>
      )}
    </Page>
  );
}
