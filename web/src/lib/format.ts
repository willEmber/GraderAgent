import type { StageState, SubmissionStatus, TestStatus } from "./api";

export type Tone = "good" | "warn" | "serious" | "bad" | "infra" | "idle" | "info" | "accent";

export const toneVar: Record<Tone, string> = {
  good: "var(--good)",
  warn: "var(--warn)",
  serious: "var(--serious)",
  bad: "var(--bad)",
  infra: "var(--infra)",
  idle: "var(--idle)",
  info: "var(--info)",
  accent: "var(--accent)",
};

export const submissionStatus: Record<SubmissionStatus, { label: string; tone: Tone }> = {
  IMPORTED: { label: "已导入", tone: "idle" },
  NEEDS_REVIEW: { label: "待复核", tone: "warn" },
  READY_FOR_REVIEW: { label: "可确认", tone: "info" },
  APPROVED: { label: "已批准", tone: "good" },
  EXPORTED: { label: "已导出", tone: "accent" },
};

export const testStatus: Record<TestStatus, { label: string; tone: Tone; hint: string }> = {
  PASS: { label: "通过", tone: "good", hint: "教师独立复跑通过" },
  FAIL: { label: "未通过", tone: "bad", hint: "实际执行且明确不满足" },
  REVIEW: { label: "待复核", tone: "warn", hint: "适配或证据不足，转人工" },
  NOT_RUN: { label: "未运行", tone: "idle", hint: "上游阶段未完成，不计为失败" },
  INFRA_ERROR: { label: "平台故障", tone: "infra", hint: "平台问题，不计为学生失败" },
};

// 标记只描述“发生了什么”，并注明归因；除构建失败外都不是学生失败。
export const flagInfo: Record<string, { label: string; tone: Tone; note: string }> = {
  UNSAFE_ARCHIVE: { label: "压缩包不安全", tone: "bad", note: "原包被拒绝解压，未执行" },
  MISSING_SOURCE: { label: "未找到源码", tone: "warn", note: "找不到文件不等于未完成" },
  BUILD_FAILED: { label: "编译失败", tone: "serious", note: "文档类子项仍独立评分" },
  ADAPTER_BLOCKED: { label: "适配受阻", tone: "warn", note: "批改器未找到可靠操作方式，非学生失败" },
  INFRA_ERROR: { label: "平台故障", tone: "infra", note: "沙箱或平台问题，非学生失败" },
  LLM_ERROR: { label: "模型服务异常", tone: "infra", note: "LLM 调用失败，非学生失败" },
  LLM_DISABLED: { label: "离线运行", tone: "idle", note: "未调用 LLM，接口与文档判断留待复核" },
  PLATFORM_DEPENDENCY: { label: "平台依赖", tone: "infra", note: "依赖 Windows API，不自动扣分" },
  SUSPECTED_INJECTION: { label: "疑似提示词注入", tone: "bad", note: "材料中含指令性文字，仅作证据文本" },
  PIPELINE_ERROR: { label: "流水线异常", tone: "infra", note: "批改器内部错误，非学生失败" },
};

export const flagOf = (flag: string) =>
  flagInfo[flag] ?? { label: flag, tone: "idle" as Tone, note: "" };

export const stageLabel: Record<string, string> = {
  index: "索引",
  interpret: "理解",
  execute: "执行",
  review: "审查",
  score: "评分",
};

export const stageState: Record<StageState, { label: string; tone: Tone }> = {
  complete: { label: "完成", tone: "good" },
  cached: { label: "复用缓存", tone: "info" },
  running: { label: "进行中", tone: "accent" },
  pending: { label: "等待", tone: "idle" },
  retryable: { label: "可重试", tone: "warn" },
  error: { label: "出错", tone: "bad" },
  skipped: { label: "未执行", tone: "idle" },
};

export const levelInfo: Record<string, { label: string; tone: Tone }> = {
  full: { label: "完整", tone: "good" },
  mostly: { label: "基本完整", tone: "info" },
  partial: { label: "部分", tone: "warn" },
  absent: { label: "未见", tone: "bad" },
  insufficient_evidence: { label: "证据不足", tone: "idle" },
};

export const strengthInfo: Record<string, { label: string; note: string }> = {
  direct: { label: "直接", note: "教师独立复跑或源码原文" },
  indirect: { label: "间接", note: "报告、AI 记录等可核查材料" },
  asserted: { label: "自述", note: "学生自报，未经独立复跑" },
};

export const attributionLabel: Record<string, string> = {
  student: "学生程序",
  adapter: "适配层",
  upstream: "上游阶段",
  infra: "平台",
  undetermined: "未确定",
};

export const roleLabel: Record<string, string> = {
  source: "源码",
  build: "构建",
  report: "报告",
  ai_record: "AI 记录",
  data: "数据",
  model: "模型",
  log: "日志",
  binary: "二进制",
  image: "图像",
  other: "其他",
};

export const auditLabel: Record<string, string> = {
  "submission.import": "导入提交",
  "assignment.freeze": "冻结配置",
  "assignment.freeze_request": "请求冻结",
  "batch.create": "创建批次",
  "batch.run": "启动运行",
  "review.set": "教师改分",
  "review.approve": "批准",
  "review.return": "退回",
  "review.personal": "个人调整",
  "export.request": "请求导出",
  export: "导出",
  "adapter.align_citations": "校正引文行号",
  "adapter.normalize_regex": "规范化提取器",
};

export function fmtScore(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "—";
  return Number(value.toFixed(digits)).toString();
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getMonth() + 1}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function fmtRelative(iso: string): string {
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`;
  return `${Math.floor(seconds / 86400)} 天前`;
}

export function fmtBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 ** 2).toFixed(1)} MB`;
}

export const shortId = (id: string) => id.replace(/^[a-z]+_/, "").slice(0, 8);
