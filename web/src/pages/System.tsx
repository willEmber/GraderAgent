import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleAlert, CircleDashed, RefreshCw, Sparkles } from "lucide-react";
import { useState } from "react";
import { AuditList } from "../components/AuditList";
import { Button, Card, ErrorNote, Page, PageHeader, Skeleton, Stagger, Tag } from "../components/ui";
import { type AuditEvent, type Doctor, get } from "../lib/api";

const checks: { key: string; label: string; note: string }[] = [
  { key: "gcc", label: "GCC 编译器", note: "学生程序一律从 .c 源码重新编译" },
  { key: "bwrap", label: "bubblewrap", note: "沙箱运行时" },
  { key: "sandbox_isolation", label: "沙箱隔离", note: "用户 / PID / 网络命名空间可用；不可用时标记平台故障，不会退回宿主直接执行" },
  { key: "llm_configured", label: "LLM 服务配置", note: "BASE_URL、API_KEY、MODEL_NAME 已填写；密钥不会显示，也不会进入沙箱" },
  { key: "llm_connected", label: "LLM 连通性", note: "向已配置的服务发送一次不含学生数据的探测请求" },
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
        eyebrow="系统"
        title="运行环境与审计"
        description="管理端只监听本机地址，凭启动时生成的一次性令牌访问。学生材料与成绩保存在本机工作区。"
        actions={
          <>
            <Button icon={<Sparkles size={15} />} disabled={llm && doctor.isFetching} onClick={() => setLlm(true)}>
              检查 LLM 连通性
            </Button>
            <Button icon={<RefreshCw size={15} className={doctor.isFetching ? "animate-spin" : ""} />} onClick={() => doctor.refetch()}>
              重新自检
            </Button>
          </>
        }
      />
      <Stagger className="grid grid-cols-12 gap-4">
        <Card className="col-span-5 self-start" title="环境自检" hint={doctor.data ? `工作区 ${doctor.data.workspace}` : undefined}>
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
                          <span className="text-xs font-normal text-ink-3">{unknown ? "未检查" : value ? "正常" : "异常"}</span>
                        </div>
                        <div className="mt-0.5 text-xs text-ink-3">{check.note}</div>
                        {check.key === "sandbox_isolation" && doctor.data.checks.sandbox_error && (
                          <div className="mt-1 font-mono text-[11px] text-ink-2">{String(doctor.data.checks.sandbox_error)}</div>
                        )}
                        {check.key === "llm_connected" && doctor.data.checks.llm_error && (
                          <div className="mt-1 font-mono text-[11px] text-ink-2">{String(doctor.data.checks.llm_error)}</div>
                        )}
                        {check.key === "llm_configured" && doctor.data.models.length > 0 && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1">
                            <span className="text-[11px] text-ink-3">候选模型（按序回退）</span>
                            {doctor.data.models.map((model) => <Tag key={model} mono>{model}</Tag>)}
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
        <Card className="col-span-7" title="全局审计日志" hint="最近 200 条，只追加不可修改。">
          <div className="max-h-[640px] overflow-y-auto px-5 pb-4 pt-3">
            {audit.error && <ErrorNote error={audit.error} />}
            {audit.data ? <AuditList events={audit.data} /> : <Skeleton className="h-64" />}
          </div>
        </Card>
      </Stagger>
    </Page>
  );
}
