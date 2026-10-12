import { Link } from "react-router";
import type { AuditEvent } from "../lib/api";
import { auditLabel, fmtRelative, fmtTime, reasonLabel } from "../lib/format";
import { Tag } from "./ui";

const systemActors = new Set(["local", "system"]);

export function AuditList({ events, detail }: { events: AuditEvent[]; detail?: boolean }) {
  if (!events.length) return <div className="py-6 text-center text-[13px] text-ink-3">暂无记录</div>;
  return (
    <ol className="relative">
      <span aria-hidden className="absolute bottom-2 left-[5px] top-2 w-px bg-line" />
      {events.map((event) => (
        <li key={event.id} className="relative flex gap-3 py-2 pl-5">
          <span
            aria-hidden
            className="absolute left-0 top-[14px] size-[11px] rounded-full border-2 border-surface-1"
            style={{ background: systemActors.has(event.actor) ? "var(--idle)" : "var(--accent)" }}
          />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
              <span className="font-medium">{auditLabel[event.action] ?? event.action}</span>
              {event.group_alias && (
                <Link to={`/submissions/${event.target}`} className="num text-ink-2 hover:text-accent">
                  {event.group_alias}
                </Link>
              )}
              <Tag>{systemActors.has(event.actor) ? "系统" : event.actor}</Tag>
            </div>
            <div className="mt-0.5 truncate text-xs text-ink-3" title={reasonLabel(event.reason)}>
              {reasonLabel(event.reason)}
            </div>
            {detail && (event.before != null || event.after != null) && <Diff event={event} />}
          </div>
          <time className="num shrink-0 pt-0.5 text-[11px] text-ink-3" title={fmtTime(event.time)}>
            {fmtRelative(event.time)}
          </time>
        </li>
      ))}
    </ol>
  );
}

// 改分记录展示前后值；自动建议分不会被覆盖，变化的只有教师分。
function Diff({ event }: { event: AuditEvent }) {
  const show = (value: unknown) => {
    if (value == null) return "—";
    if (typeof value === "object") {
      const score = value as { teacher_score?: number | null; title?: string };
      if ("teacher_score" in score)
        return `${score.title ?? ""} 教师分 ${score.teacher_score ?? "未填"}`;
      return JSON.stringify(value).slice(0, 160);
    }
    return String(value).slice(0, 160);
  };
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 font-mono text-[11px] text-ink-2">
      <span className="rounded bg-surface-2 px-1.5 py-0.5">{show(event.before)}</span>
      <span className="text-ink-3">→</span>
      <span className="rounded bg-surface-2 px-1.5 py-0.5">{show(event.after)}</span>
    </div>
  );
}
