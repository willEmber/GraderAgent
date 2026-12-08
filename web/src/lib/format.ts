import type { StageState, SubmissionStatus, TestStatus } from "./api";

export function averageHint(count: number, provisional = 0): string {
  return `统计 ${count} 份提交${provisional ? `，其中 ${provisional} 份暂计` : ""}`;
}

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
  NEEDS_REVIEW: { label: "待评阅", tone: "warn" },
  READY_FOR_REVIEW: { label: "待确认", tone: "info" },
  APPROVED: { label: "已确认", tone: "good" },
  EXPORTED: { label: "已导出", tone: "accent" },
};

export const testStatus: Record<TestStatus, { label: string; tone: Tone; hint: string }> = {
  PASS: { label: "通过", tone: "good", hint: "系统独立运行，结果符合要求" },
  FAIL: { label: "未通过", tone: "bad", hint: "程序已运行，结果明确不符合要求" },
  REVIEW: { label: "需查看", tone: "warn", hint: "系统无法可靠判断，需教师查看" },
  NOT_RUN: { label: "未运行", tone: "idle", hint: "前面的步骤没有完成，不算作失败" },
  INFRA_ERROR: { label: "系统故障", tone: "infra", hint: "系统自身的问题，不算学生的错" },
};

// 提示只描述“发生了什么”，并说明是谁的问题；除编译失败外都不算学生的错。
export const flagInfo: Record<string, { label: string; tone: Tone; note: string }> = {
  UNSAFE_ARCHIVE: { label: "压缩包不安全", tone: "bad", note: "压缩包没有通过安全检查，未解压" },
  MISSING_MATERIAL: { label: "有必交材料缺失或无法读取", tone: "warn", note: "可在作业材料里核查" },
  MATERIAL_ROLE_UNCLEAR: { label: "材料类型待确认", tone: "warn", note: "请在作业材料中指定类型" },
  MATERIAL_CHANGED: { label: "材料设置已变更", tone: "warn", note: "重新批改后可确认成绩" },
  AMBIGUOUS_ENTRY: { label: "发现多个程序入口", tone: "warn", note: "请在作业材料中选择入口" },
  MISSING_SOURCE: { label: "未找到源码", tone: "warn", note: "没找到不代表没完成，请教师核对" },
  BUILD_FAILED: { label: "编译失败", tone: "serious", note: "报告等材料仍会单独评分" },
  ADAPTER_BLOCKED: { label: "无法自动运行", tone: "warn", note: "系统没有找到可靠的操作方式，不算学生的错" },
  INFRA_ERROR: { label: "系统故障", tone: "infra", note: "运行环境出了问题，不算学生的错" },
  LLM_ERROR: { label: "AI 服务异常", tone: "infra", note: "AI 服务调用失败，不算学生的错" },
  LLM_DISABLED: { label: "未使用 AI", tone: "idle", note: "本次没有使用 AI，程序操作方式与文档内容需教师查看" },
  PLATFORM_DEPENDENCY: { label: "依赖 Windows", tone: "infra", note: "程序用了 Windows 专有功能，不自动扣分" },
  SUSPECTED_INJECTION: { label: "材料含可疑指令", tone: "bad", note: "材料里有试图影响评分的文字，系统只把它当普通内容" },
  PIPELINE_ERROR: { label: "处理出错", tone: "infra", note: "系统内部错误，不算学生的错" },
};

export const flagOf = (flag: string) =>
  flagInfo[flag] ?? { label: flag, tone: "idle" as Tone, note: "" };

export const stageLabel: Record<string, string> = {
  index: "整理材料",
  interpret: "分析程序",
  execute: "运行测试",
  review: "审阅材料",
  score: "汇总评分",
};

export const stageState: Record<StageState, { label: string; tone: Tone }> = {
  complete: { label: "完成", tone: "good" },
  cached: { label: "沿用上次结果", tone: "info" },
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
  direct: { label: "可靠", note: "系统独立运行的结果或源码原文" },
  indirect: { label: "参考", note: "报告、AI 使用记录等可核对的材料" },
  asserted: { label: "学生自述", note: "学生自己的说法，系统未验证" },
};

export const attributionLabel: Record<string, string> = {
  student: "学生程序",
  adapter: "系统操作方式",
  upstream: "前面的步骤",
  infra: "系统",
  undetermined: "未确定",
};

export const roleLabel: Record<string, string> = {
  source: "源码",
  build: "构建",
  report: "报告",
  ai_record: "AI 使用记录",
  data: "数据",
  model: "模型",
  log: "日志",
  binary: "可执行文件",
  image: "图像",
  other: "其他",
};

export const auditLabel: Record<string, string> = {
  "submission.import": "导入作业",
  "assignment.freeze": "锁定评分标准",
  "assignment.freeze_request": "锁定评分标准",
  "submission.delete": "删除作业",
  "batch.create": "上传作业",
  "batch.upload": "上传作业",
  "batch.run": "开始批改",
  "review.set": "教师改分",
  "review.approve": "确认成绩",
  "review.return": "撤销确认",
  "review.personal": "个人调整",
  "review.members": "更正成员名单",
  "export.request": "导出成绩",
  export: "导出成绩",
  "adapter.align_citations": "修正引用位置",
  "adapter.normalize_regex": "调整结果识别规则",
  "adapter.repair_extractors": "调整结果识别规则",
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

// 系统自动写入的操作说明是英文短语，展示时换成中文。
const reasonText: Record<string, string> = {
  "immutable submission archive": "原始压缩包已存档",
  "teacher approval": "教师确认成绩",
  "freeze versioned configuration": "评分标准已锁定",
  "web freeze request": "在网页上锁定评分标准",
  "web run request": "在网页上开始批改",
  "web upload": "在网页上传作业",
  "valid teacher input proved sample count": "已用标准数据核对样本数量",
  "focused LLM repair independently increased calibrated capabilities": "调整后有更多功能通过了标准数据的验证",
  "unchanged quotes uniquely matched original text; corrected line numbers": "引用的原文不变，仅修正行号",
};
export const reasonLabel = (reason: string) =>
  reasonText[reason] ?? reason.replace(/^web export \((.*)\)$/, "在网页上导出成绩").replace(/^approved batch export.*$/, "已确认成绩导出");

export const shortId = (id: string) => id.replace(/^[a-z]+_/, "").slice(0, 8);
