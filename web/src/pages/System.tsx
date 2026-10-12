import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleAlert, CircleDashed, RefreshCw, Sparkles } from "lucide-react";
import { useState } from "react";
import { AuditList } from "../components/AuditList";
import { Button, Card, ErrorNote, Page, PageHeader, Skeleton, Stagger, Tag } from "../components/ui";
import { type AuditEvent, type Doctor, get } from "../lib/api";
import { MODEL_DISPLAY_NAME } from "../lib/format";

const checks: { key: string; label: string; note: string }[] = [
  { key: "gcc", label: "C 语言编译器", note: "用来把学生的源码重新编译成程序" },
  { key: "bwrap", label: "隔离运行组件", note: "让学生程序在独立环境中运行" },
  { key: "sandbox_isolation", label: "隔离环境", note: "学生程序运行时不能联网，也接触不到本机的其他文件" },
  { key: "llm_configured", label: "AI 模型", note: "用于分析程序的操作方式和评阅报告" },
  { key: "llm_connected", label: "AI 模型连接", note: "点击“测试 AI 连接”后显示结果，测试时不会发送学生作业" },
];

export function System() {
  const [llm, setLlm] = useState(false);
  const doctor = useQuery({
    queryKey: ["doctor", llm],
    queryFn: () => get<Doctor>(`/system/doctor${llm ? "?llm=true" : ""}`),
    staleTime: 30_000,
  });
  const audit = useQuery({ queryKey: ["audit"], queryFn: () => get<AuditEvent[]>("/audit?limit=200") });

  return (
    <Page>
      <PageHeader
        eyebrow="系统状态"
        title="系统状态与操作记录"
        description="查看批改所需的各项功能是否正常，以及所有人做过的操作。学生作业和成绩只保存在本机。"
        actions={
          <>
            <Button icon={<Sparkles size={15} />} disabled={llm && doctor.isFetching} onClick={() => setLlm(true)}>
              测试 AI 连接
            </Button>
            <Button icon={<RefreshCw size={15} className={doctor.isFetching ? "animate-spin" : ""} />} onClick={() => doctor.refetch()}>
              重新检查
            </Button>
          </>
        }
      />
      <Stagger className="grid grid-cols-12 gap-4">
        <Card className="col-span-5 self-start" title="功能检查">
          <div className="px-5 pb-5 pt-3">
            {doctor.error && <ErrorNote error={doctor.error} />}
            {!doctor.data && !doctor.error && <Skeleton className="h-56" />}
            {doctor.data && (
              <ul className="divide-y divide-line">
                {checks.map((check) => {
                  const value = doctor.data.checks[check.key];
                  const unknown = value === undefined;
                  return (
                    <li key={check.key} className="flex items-start gap-3 py-3">
                      {unknown ? (
                        <CircleDashed size={17} className="mt-0.5 shrink-0 text-ink-3" />
                      ) : value ? (
                        <CheckCircle2 size={17} className="mt-0.5 shrink-0 text-good" />
                      ) : (
                        <CircleAlert size={17} className="mt-0.5 shrink-0 text-bad" />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-3 text-[13px] font-medium">
                          {check.label}
                          <span className="text-xs font-normal text-ink-3">{unknown ? "未测试" : value ? "正常" : "异常"}</span>
                        </div>
                        <div className="mt-0.5 text-xs text-ink-3">{check.note}</div>
                        {check.key === "llm_connected" && value === false && (
                          <div className="mt-1 text-[11px] text-ink-2">连接失败，请检查网络或联系管理员。</div>
                        )}
                        {check.key === "llm_configured" && value && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1">
                            <span className="text-[11px] text-ink-3">当前模型</span>
                            <Tag>{MODEL_DISPLAY_NAME}</Tag>
                          </div>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </Card>
        <Card className="col-span-7" title="操作记录" hint="最近 200 条。记录一旦产生就不能修改或删除。">
          <div className="max-h-[640px] overflow-y-auto px-5 pb-4 pt-3">
            {audit.error && <ErrorNote error={audit.error} />}
            {audit.data ? <AuditList events={audit.data} /> : <Skeleton className="h-64" />}
          </div>
        </Card>
      </Stagger>
    </Page>
  );
}
