import { FileCode2, TerminalSquare } from "lucide-react";
import { useSearchParams } from "react-router";
import type { Citation, Evidence, Score } from "../../lib/api";

export type TabId = "scores" | "tests" | "evidence" | "materials" | "plan" | "history";

/** 还要教师动手的评分项：没有分数，或系统建议教师核对，且教师尚未给分。 */
export const awaitsTeacher = (score: Score) =>
  score.teacher_score === null && (score.suggested_score === null || score.review_status === "NEEDS_REVIEW");

/** 工作台内的跳转都落在 URL 查询参数上，便于回退与分享定位。 */
export function useWorkbenchNav() {
  const [params, setParams] = useSearchParams();
  return {
    tab: (params.get("tab") as TabId | null) ?? "scores",
    artifact: params.get("artifact"),
    lines: params.get("lines"),
    test: params.get("test"),
    setTab: (tab: TabId) => setParams({ tab }),
    openArtifact: (alias: string, lines?: string) =>
      setParams({ tab: "materials", artifact: alias, ...(lines ? { lines } : {}) }),
    openTest: (test: string) => setParams({ tab: "tests", test }),
  };
}

const chip =
  "inline-flex max-w-full items-center gap-1 rounded-md border border-line bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-ink-2 transition-colors hover:border-accent hover:text-ink";

export function CitationChip({ citation }: { citation: Citation }) {
  const nav = useWorkbenchNav();
  const range = `${citation.start_line}-${citation.end_line}`;
  return (
    <button className={chip} onClick={() => nav.openArtifact(citation.artifact, range)} title={citation.excerpt}>
      <FileCode2 size={11} className="shrink-0" />
      <span className="truncate">
        {citation.artifact}:{citation.start_line === citation.end_line ? citation.start_line : range}
      </span>
    </button>
  );
}

export function EvidenceChip({ evidence, tests }: { evidence: Evidence; tests: Map<string, string> }) {
  const nav = useWorkbenchNav();
  const runId = (evidence as Evidence & { run_id?: string }).run_id;
  if (evidence.kind === "run" || evidence.kind === "teacher_input") {
    const test = evidence.test_id ?? (runId ? tests.get(runId) : undefined);
    return (
      <button
        className={chip}
        disabled={!test}
        onClick={() => test && nav.openTest(test)}
        title={evidence.kind === "run" ? "系统独立运行的记录" : "测试用的输入数据"}
      >
        <TerminalSquare size={11} className="shrink-0" />
        <span className="truncate">
          {evidence.kind === "run" ? "运行记录" : "测试数据"} {test ?? evidence.path.split("/").slice(-2, -1)[0] ?? evidence.path}
        </span>
      </button>
    );
  }
  return (
    <button
      className={chip}
      onClick={() => nav.openArtifact(evidence.path, evidence.line_or_section)}
      title={evidence.content_excerpt}
    >
      <FileCode2 size={11} className="shrink-0" />
      <span className="truncate">
        {evidence.path}
        {evidence.line_or_section ? `:${evidence.line_or_section}` : ""}
      </span>
    </button>
  );
}
