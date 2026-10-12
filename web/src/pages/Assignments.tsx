import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ClipboardCheck, ClipboardList, Lock } from "lucide-react";
import { useContext, useMemo, useState } from "react";
import { EChart, ThemeContext, tooltipStyle, useTokens } from "../components/charts";
import {
  Button, Card, Empty, ErrorNote, Notice, Page, PageHeader, Pill, Skeleton, Stagger, Tag, useToast,
} from "../components/ui";
import { type AssignmentDetail, type AssignmentSummary, get, post, type Rubric } from "../lib/api";
import { fmtTime } from "../lib/format";

// 五大类用固定顺序的分类色（顺序即色觉安全机制，不随筛选或排序改变）。
const CATEGORY_COLORS = {
  dark: ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181"],
  light: ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"],
};

const sourceLabel = { tests: "教师测试", finding: "材料审查", teacher_only: "仅教师填写" } as const;
const expectedLabel: Record<string, string> = {
  count: "样本计数",
  reject: "拒绝或跳过非法输入",
  model_unavailable: "提示模型未加载",
  roundtrip: "保存重载后预测一致",
};

export function Assignments() {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [selected, setSelected] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["assignments"], queryFn: () => get<AssignmentSummary[]>("/assignments") });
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
        ? toast("ok", `配置有效：版本 ${result.version}，${result.tests} 条测试`)
        : toast("error", `配置无效：${result.error}`),
    onError: (e) => toast("error", e.message),
  });
  const freeze = useMutation({
    mutationFn: () => post<AssignmentSummary>("/assignments/freeze"),
    onSuccess: (frozen) => {
      queryClient.invalidateQueries({ queryKey: ["assignments"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      setSelected(frozen.id);
      toast("ok", `已冻结 ${frozen.version}`);
    },
    onError: (e) => toast("error", e.message),
  });

  return (
    <Page>
      <PageHeader
        eyebrow="作业配置"
        title="Rubric 与测试套件"
        description="配置冻结后带版本与哈希，批次内不可更改。修改规则需提升版本号后重新冻结。"
        actions={
          <>
            <Button icon={<ClipboardCheck size={15} />} loading={validate.isPending} onClick={() => validate.mutate()}>
              校验配置目录
            </Button>
            <Button variant="primary" icon={<Lock size={15} />} loading={freeze.isPending} onClick={() => freeze.mutate()}>
              冻结当前配置
            </Button>
          </>
        }
      />
      {list.error && <ErrorNote error={list.error} />}
      {list.data?.length === 0 && (
        <Card rise={false}>
          <Empty icon={<ClipboardList size={20} />} title="还没有冻结的配置">
            点击“冻结当前配置”，把服务端配置目录中的 Rubric、测试套件与策略固化为一个版本。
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
              <span className="font-mono font-medium">{item.version}</span>
              <span className="ml-2 text-ink-3">{fmtTime(item.created_at)}</span>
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
      <div className="col-span-12 space-y-3">
        {data.rubric.draft && (
          <Notice>
            Rubric 子项拆分仍是<b className="text-ink">草稿</b>，尚待教师书面确认；五大类权重 25 / 25 / 20 / 20 / 10 由任务书规定，不可更改。
          </Notice>
        )}
        {data.asset_provenance === "synthetic_development" && (
          <Notice>
            测试数据与参考模型是本项目生成的<b className="text-ink">合成开发资产</b>，不是教师金标准，据此得出的结果不能作为正式评分依据。
          </Notice>
        )}
      </div>

      <Card className="col-span-5" title={data.title} hint={`版本 ${data.version} · ${fmtTime(data.created_at)} 冻结 · ${data.batch_count} 个批次在用`}>
        <div className="px-3 pb-3 pt-1">
          <EChart option={option} height={380} label="Rubric 分值结构：内圈为五大类，中圈为子项，外圈为评分准则" />
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-5 py-3 text-[11px] text-ink-3">
          <span>外圈深浅：</span>
          <span>深 · 教师测试</span>
          <span>中 · 材料审查</span>
          <span>浅 · 仅教师填写</span>
        </div>
      </Card>

      <Card className="col-span-7" title="评分结构" hint={`Rubric ${data.rubric.version} · 档位 ${Object.entries(data.rubric.levels).map(([k, v]) => `${k} ×${v}`).join("  ")}`}>
        <div className="max-h-[440px] overflow-y-auto px-5 pb-4 pt-3">
          <RubricTable rubric={data.rubric} colors={colors} focus={focus} onFocus={setFocus} />
        </div>
      </Card>

      <Card
        className="col-span-8"
        title="教师测试套件"
        hint={`${data.suite.version} · 概率绝对容差 ${data.suite.probability_abs} · 非法行策略 ${data.suite.invalid_rows_policy === "reject_or_skip" ? "拒绝整文件或跳过并提示均可" : "必须拒绝整文件"}`}
      >
        <div className="px-5 pb-4 pt-3">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="text-left text-[11px] text-ink-3">
                <th className="pb-2 font-normal">用例</th>
                <th className="pb-2 font-normal">情形</th>
                <th className="pb-2 font-normal">所需能力</th>
                <th className="pb-2 font-normal">期望</th>
                <th className="pb-2 font-normal">层级</th>
              </tr>
            </thead>
            <tbody>
              {data.suite.cases.map((c) => (
                <tr key={c.id} className="border-t border-line">
                  <td className="num py-2 font-mono text-xs">{c.id}</td>
                  <td className="py-2">{c.title}</td>
                  <td className="py-2 font-mono text-xs text-ink-2">{c.capability}</td>
                  <td className="py-2 text-ink-2">{expectedLabel[c.expected] ?? c.expected}</td>
                  <td className="py-2">
                    <Pill tone={c.tier === "core" ? "accent" : "idle"}>{c.tier === "core" ? "必做" : c.tier === "extended" ? "扩展，不扣基础分" : "基础补充"}</Pill>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.rubric.optional_records.length > 0 && (
            <p className="mt-3 text-xs text-ink-3">
              选做内容只单独记录，不作为扣分项：{data.rubric.optional_records.join("、")}。
            </p>
          )}
        </div>
      </Card>

      <Card className="col-span-4" title="安全策略与限额" hint={`策略 ${data.policy_version}`}>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 px-5 pb-5 pt-4 text-xs">
          {[
            ["单次墙钟时限", `${data.policy.limits.wall_seconds} s`],
            ["CPU 时限", `${data.policy.limits.cpu_seconds} s`],
            ["内存上限", `${data.policy.limits.memory_mb} MB`],
            ["输出上限", `${Math.round(data.policy.limits.output_bytes / 1024)} KB`],
            ["编译时限", `${data.policy.compile_seconds} s`],
            ["压缩包上限", `${data.policy.max_archive_mb} MB`],
            ["解压后上限", `${data.policy.max_extracted_mb} MB`],
            ["最大压缩比", `${data.policy.max_ratio} : 1`],
            ["文件数上限", String(data.policy.max_files)],
            ["LLM 重试", `${data.policy.llm_attempts} 次`],
          ].map(([label, value]) => (
            <div key={label}>
              <dt className="text-ink-3">{label}</dt>
              <dd className="num mt-0.5 text-[13px] font-medium">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="border-t border-line px-5 py-3">
          <div className="mb-1.5 text-[11px] text-ink-3">冻结哈希</div>
          <code className="block truncate font-mono text-[11px] text-ink-2" title={data.config_hash}>{data.config_hash}</code>
          <div className="mt-2 flex flex-wrap gap-1">
            {Object.keys(data.assets).map((name) => <Tag key={name} mono>{name}</Tag>)}
          </div>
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
