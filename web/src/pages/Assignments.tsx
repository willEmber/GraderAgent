import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ClipboardCheck, ClipboardList, Lock } from "lucide-react";
import { useContext, useMemo, useState } from "react";
import { EChart, ThemeContext, tooltipStyle, useTokens } from "../components/charts";
import {
  Button, Card, Empty, ErrorNote, Page, PageHeader, Pill, Skeleton, Stagger, Tag, useToast,
} from "../components/ui";
import { type AssignmentDetail, type AssignmentSummary, get, post, type Rubric } from "../lib/api";
import { fmtTime } from "../lib/format";

// 五大类用固定顺序的分类色（顺序即色觉安全机制，不随筛选或排序改变）。
const CATEGORY_COLORS = {
  dark: ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181"],
  light: ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"],
};

const sourceLabel = { tests: "运行测试", finding: "材料评阅", teacher_only: "教师填写" } as const;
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
const optionalLabel: Record<string, string> = {
  independent_training: "独立训练模型",
  metrics: "准确率与召回率",
  confusion_matrix: "混淆矩阵",
  threshold_analysis: "阈值分析",
};
const expectedLabel: Record<string, string> = {
  count: "正确读出样本数量",
  reject: "识别并拒绝错误数据",
  model_unavailable: "提示尚未加载模型",
  roundtrip: "保存再加载后预测结果一致",
};

export function Assignments() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [selected, setSelected] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["assignments"], queryFn: () => get<AssignmentSummary[]>("/assignments").then((items) => items.filter((item) => item.rubric_version !== "2")) });
  const current = selected ?? list.data?.[0]?.id ?? null;
  const detail = useQuery({
    queryKey: ["assignment", current],
    queryFn: () => get<AssignmentDetail>(`/assignments/${current}`),
    enabled: Boolean(current),
  });
  const validate = useMutation({
    mutationFn: () => post<{ valid: boolean; error?: string; version?: string; tests?: number }>("/assignments/validate"),
    onSuccess: (result) =>
      result.valid
        ? toast("ok", `检查通过：共 ${result.tests} 项测试，可以启用`)
        : toast("error", `评分标准文件有问题：${result.error}`),
    onError: (e) => toast("error", e.message),
  });
  const freeze = useMutation({
    mutationFn: () => post<AssignmentSummary>("/assignments/freeze"),
    onSuccess: (frozen) => {
      queryClient.invalidateQueries({ queryKey: ["assignments"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setSelected(frozen.id);
      toast("ok", "评分标准已启用");
    },
    onError: (e) => toast("error", e.message),
  });

  return (
    <Page>
      <PageHeader
        eyebrow="评分标准"
        title="评分标准与测试项目"
        description="这里是批改所依据的分值构成和测试项目。启用后，已经上传的作业不会再受后续修改的影响。"
        actions={(
          <>
            <Button icon={<ClipboardCheck size={15} />} loading={validate.isPending} onClick={() => validate.mutate()}>
              检查评分标准
            </Button>
            <Button variant="primary" icon={<Lock size={15} />} loading={freeze.isPending} onClick={() => freeze.mutate()}>
              启用评分标准
            </Button>
          </>
        )}
      />
      {list.error && <ErrorNote error={list.error} />}
      {list.data?.length === 0 && (
        <Card rise={false}>
          <Empty icon={<ClipboardList size={20} />} title="还没有启用评分标准">
            点击“启用评分标准”，之后就可以到“作业管理”上传学生作业了。
          </Empty>
        </Card>
      )}
      {list.data && list.data.length > 1 && (
        <div className="mb-4 flex flex-wrap gap-2">
          {list.data.map((item) => (
            <button
              key={item.id}
              onClick={() => setSelected(item.id)}
              className={clsx(
                "rounded-lg border px-3 py-1.5 text-left text-xs transition-colors",
                item.id === current ? "border-accent bg-accent-soft" : "border-line bg-surface-1 hover:border-line-strong",
              )}
            >
              <span className="font-medium">{fmtTime(item.created_at)} 启用</span>
            </button>
          ))}
        </div>
      )}
      {current && !detail.data && !detail.error && <Skeleton className="h-96" />}
      {detail.error && <ErrorNote error={detail.error} />}
      {detail.data && <Detail data={detail.data} />}
    </Page>
  );
}

function Detail({ data }: { data: AssignmentDetail }) {
  const theme = useContext(ThemeContext);
  const tokens = useTokens();
  const colors = CATEGORY_COLORS[theme];
  const [focus, setFocus] = useState<string | null>(null);

  const option = useMemo(() => {
    if (!tokens.ink) return null;
    return {
      tooltip: {
        ...tooltipStyle(tokens),
        formatter: (p: { name: string; value: number }) => `${p.name}<br/><b>${p.value}</b> 分`,
      },
      series: [
        {
          type: "sunburst",
          radius: ["24%", "96%"],
          sort: undefined,
          nodeClick: false,
          emphasis: { focus: "ancestor" },
          itemStyle: { borderColor: tokens["surface-1"], borderWidth: 2, borderRadius: 4 },
          label: { color: "#fff", fontSize: 11, fontFamily: "inherit", minAngle: 12, overflow: "truncate", width: 64 },
          levels: [
            {},
            { r0: "24%", r: "52%", label: { rotate: "tangential", fontWeight: 600, width: 84 } },
            { r0: "52%", r: "80%", label: { show: false } },
            { r0: "80%", r: "96%", label: { show: false } },
          ],
          data: data.rubric.categories.map((category, index) => ({
            name: category.title,
            value: category.max_score,
            itemStyle: { color: colors[index % colors.length] },
            children: category.items.map((item) => ({
              name: item.title,
              value: item.max_score,
              itemStyle: { color: colors[index % colors.length], opacity: 0.72 },
              children: item.criteria.map((criterion) => ({
                name: `${item.title} · ${sourceLabel[criterion.source]}`,
                value: criterion.points,
                itemStyle: {
                  color: colors[index % colors.length],
                  opacity: criterion.source === "tests" ? 0.5 : criterion.source === "finding" ? 0.34 : 0.18,
                },
              })),
            })),
          })),
        },
      ],
    };
  }, [data.rubric, tokens, colors]);

  return (
    <Stagger className="grid grid-cols-12 gap-4">
      <Card className="col-span-5" title="分值构成" hint={`${fmtTime(data.created_at)} 启用${data.batch_count ? " · 正在使用" : ""}`}>
        <div className="px-3 pb-3 pt-1">
          <EChart option={option} height={380} label="分值构成：内圈为五个部分，中圈为评分项，外圈为评分方式" />
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-5 py-3 text-[11px] text-ink-3">
          <span>外圈颜色深浅表示评分方式：</span>
          <span>深 · 运行测试</span>
          <span>中 · 材料评阅</span>
          <span>浅 · 教师填写</span>
        </div>
      </Card>

      <Card className="col-span-7" title="评分项明细" hint="满分 100 分。材料评阅按完成程度给分：完整得满分，基本完整 75%，部分完成 40%，未见不得分。">
        <div className="max-h-[440px] overflow-y-auto px-5 pb-4 pt-3">
          <RubricTable rubric={data.rubric} colors={colors} focus={focus} onFocus={setFocus} />
        </div>
      </Card>

      <Card
        className="col-span-8"
        title="测试项目"
        hint={`系统会自动运行这些测试。遇到错误数据时，${data.suite.invalid_rows_policy === "reject_or_skip" ? "整个文件拒绝，或跳过错误行并给出提示，都算正确" : "程序必须拒绝整个文件"}。`}
      >
        <div className="px-5 pb-4 pt-3">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="text-left text-[11px] text-ink-3">
                <th className="pb-2 font-normal">编号</th>
                <th className="pb-2 font-normal">测试内容</th>
                <th className="pb-2 font-normal">用到的功能</th>
                <th className="pb-2 font-normal">合格要求</th>
                <th className="pb-2 font-normal">类型</th>
              </tr>
            </thead>
            <tbody>
              {data.suite.cases.map((c) => (
                <tr key={c.id} className="border-t border-line">
                  <td className="num py-2 font-mono text-xs">{c.id}</td>
                  <td className="py-2">{c.title}</td>
                  <td className="py-2 text-ink-2">{capabilityLabel[c.capability] ?? c.capability}</td>
                  <td className="py-2 text-ink-2">{expectedLabel[c.expected] ?? c.expected}</td>
                  <td className="py-2">
                    <Pill tone={c.tier === "core" ? "accent" : "idle"}>{c.tier === "core" ? "必做" : c.tier === "extended" ? "选做，不扣分" : "补充"}</Pill>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.rubric.optional_records.length > 0 && (
            <p className="mt-3 text-xs text-ink-3">
              选做内容（{data.rubric.optional_records.map((r) => optionalLabel[r] ?? r).join("、")}）只单独记录，没做也不扣分。
            </p>
          )}
        </div>
      </Card>

      <Card className="col-span-4" title="运行限制" hint="防止学生程序占用过多资源或长时间不结束。">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 px-5 pb-5 pt-4 text-xs">
          {[
            ["每次运行最长", `${data.policy.limits.wall_seconds} 秒`],
            ["计算时间上限", `${data.policy.limits.cpu_seconds} 秒`],
            ["内存上限", `${data.policy.limits.memory_mb} MB`],
            ["输出上限", `${Math.round(data.policy.limits.output_bytes / 1024)} KB`],
            ["编译最长", `${data.policy.compile_seconds} 秒`],
            ["压缩包大小上限", `${data.policy.max_archive_mb} MB`],
            ["解压后大小上限", `${data.policy.max_extracted_mb} MB`],
            ["文件数量上限", `${data.policy.max_files} 个`],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-ink-3">{label}</dt>
              <dd className="num mt-0.5 text-[13px] font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="border-t border-line px-5 py-3 text-xs text-ink-3">
          测试使用 {Object.keys(data.assets).length} 个数据文件，启用后内容已锁定，不会被改动。
        </div>
      </Card>
    </Stagger>
  );
}

function RubricTable({
  rubric,
  colors,
  focus,
  onFocus,
}: {
  rubric: Rubric;
  colors: string[];
  focus: string | null;
  onFocus: (id: string | null) => void;
}) {
  return (
    <div className="space-y-4">
      {rubric.categories.map((category, index) => (
        <div key={category.id} onMouseEnter={() => onFocus(category.id)} onMouseLeave={() => onFocus(null)}>
          <div className="flex items-center gap-2.5">
            <span className="size-2.5 rounded-[3px]" style={{ background: colors[index % colors.length] }} />
            <h3 className="flex-1 text-[13px] font-semibold">{category.title}</h3>
            <span className="num text-[13px] font-semibold">{category.max_score}</span>
          </div>
          <div className={clsx("ml-5 mt-1.5 border-l pl-3.5 transition-colors", focus === category.id ? "border-line-strong" : "border-line")}>
            {category.items.map((item) => (
              <div key={item.id} className="flex items-start justify-between gap-4 py-1.5 text-[13px]">
                <div className="min-w-0">
                  <div className="text-ink-2">{item.title}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {item.criteria.map((criterion) => (
                      <Tag key={criterion.id}>
                        {sourceLabel[criterion.source]} {criterion.points}
                        {criterion.cases.length > 0 && ` · ${criterion.cases.map((c) => c.replace("CORE-", "")).join("/")}`}
                      </Tag>
                    ))}
                  </div>
                </div>
                <span className="num shrink-0 text-ink-2">{item.max_score}</span>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
