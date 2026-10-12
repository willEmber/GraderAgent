import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowUpRight, Boxes, FileArchive, Plus, UploadCloud, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useRef, useState, type DragEvent } from "react";
import { Link, useNavigate } from "react-router";
import { StackedBar } from "../components/charts";
import {
  Button, Card, Dialog, Empty, ErrorNote, Field, Notice, Page, PageHeader, Skeleton, Stagger, Tag, useToast,
} from "../components/ui";
import {
  type AssignmentSummary, type BatchDetail, type BatchSummary, get, type SubmissionStatus, upload,
} from "../lib/api";
import { fmtBytes, fmtScore, fmtTime, shortId, submissionStatus } from "../lib/format";

export function Batches() {
  const [creating, setCreating] = useState(false);
  const { data, error } = useQuery({
    queryKey: ["batches"],
    queryFn: () => get<BatchSummary[]>("/batches"),
    refetchInterval: 10000,
  });

  return (
    <Page>
      <PageHeader
        eyebrow="批次"
        title="批改批次"
        description="一个批次绑定一份冻结的作业配置。导入是幂等的：同一份原包不会重复建档。"
        actions={
          <Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>
            新建批次
          </Button>
        }
      />
      {error && <ErrorNote error={error} />}
      {!data && !error && (
        <div className="grid grid-cols-3 gap-4">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-44" />)}
        </div>
      )}
      {data?.length === 0 && (
        <Card rise={false}>
          <Empty
            icon={<Boxes size={20} />}
            title="还没有批次"
            action={
              <Button variant="primary" icon={<Plus size={15} />} onClick={() => setCreating(true)}>
                新建批次
              </Button>
            }
          >
            上传学生提交的 ZIP 即可创建第一个批次。原包会原样归档并记录 SHA-256。
          </Empty>
        </Card>
      )}
      {data && data.length > 0 && (
        <Stagger className="grid grid-cols-3 gap-4">
          {data.map((batch) => (
            <Card key={batch.id} className="group transition-colors hover:border-line-strong">
              <Link to={`/batches/${batch.id}`} className="block p-5">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="eyebrow">批次</div>
                    <div className="mt-1 font-mono text-[15px] font-medium">{shortId(batch.id)}</div>
                  </div>
                  <ArrowUpRight
                    size={16}
                    className="text-ink-3 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-accent"
                  />
                </div>
                <div className="mt-5 flex items-end gap-6">
                  <div>
                    <div className="num text-[28px] font-semibold leading-none">{batch.submission_count}</div>
                    <div className="mt-1.5 text-xs text-ink-3">份提交</div>
                  </div>
                  <div>
                    <div className="num text-[28px] font-semibold leading-none">
                      {batch.average_total === null ? <span className="text-ink-3">未决</span> : fmtScore(batch.average_total, 1)}
                    </div>
                    <div className="mt-1.5 text-xs text-ink-3">
                      平均总分{batch.resolved_count ? `（${batch.resolved_count} 份已定）` : ""}
                    </div>
                  </div>
                </div>
                <div className="mt-5">
                  <StackedBar
                    height={6}
                    segments={(Object.keys(submissionStatus) as SubmissionStatus[])
                      .filter((key) => batch.status_counts[key])
                      .map((key) => ({
                        key,
                        label: submissionStatus[key].label,
                        value: batch.status_counts[key] ?? 0,
                        tone: submissionStatus[key].tone,
                      }))}
                  />
                </div>
                <div className="mt-4 flex items-center justify-between text-xs text-ink-3">
                  <span className="num">{fmtTime(batch.created_at)} 创建</span>
                  {batch.active_job ? (
                    <span className="flex items-center gap-1.5 text-ink">
                      <span className="size-1.5 animate-pulse rounded-full bg-accent" /> 运行中
                    </span>
                  ) : batch.import_errors.length ? (
                    <span>{batch.import_errors.length} 个输入被拒绝</span>
                  ) : null}
                </div>
              </Link>
            </Card>
          ))}
        </Stagger>
      )}
      <CreateBatch open={creating} onOpenChange={setCreating} />
    </Page>
  );
}

function CreateBatch({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [assignment, setAssignment] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const assignments = useQuery({
    queryKey: ["assignments"],
    queryFn: () => get<AssignmentSummary[]>("/assignments"),
    enabled: open,
  });
  const selected = assignment ?? assignments.data?.[0]?.id ?? null;

  const add = (list: FileList | File[]) => {
    const zips = Array.from(list).filter((f) => f.name.toLowerCase().endsWith(".zip"));
    if (zips.length < Array.from(list).length) toast("error", "只接受 ZIP 压缩包，其余文件已忽略");
    setFiles((current) => [
      ...current,
      ...zips.filter((f) => !current.some((c) => c.name === f.name && c.size === f.size)),
    ]);
  };

  const create = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.set("assignment_id", selected!);
      files.forEach((file) => form.append("files", file));
      return upload<BatchDetail>("/batches", form);
    },
    onSuccess: (batch) => {
      queryClient.invalidateQueries({ queryKey: ["batches"] });
      queryClient.invalidateQueries({ queryKey: ["overview"] });
      toast(
        "ok",
        `已导入 ${batch.submission_count} 份提交` +
          (batch.import_errors.length ? `，${batch.import_errors.length} 个输入被拒绝` : ""),
      );
      setFiles([]);
      onOpenChange(false);
      navigate(`/batches/${batch.id}`);
    },
  });

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    add(event.dataTransfer.files);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="新建批次"
      description="每个 ZIP 是一个小组的提交。压缩包会先做安全检查，其中的脚本与可执行文件不会被运行。"
      width={560}
    >
      <div className="space-y-5">
        <Field label="作业配置" hint="批次内评分规则不可更改">
          {assignments.data?.length === 0 ? (
            <Notice>
              还没有冻结的作业配置。请先到 <Link to="/assignments" className="underline">作业配置</Link> 页面冻结。
            </Notice>
          ) : (
            <div className="space-y-1.5">
              {assignments.data?.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setAssignment(item.id)}
                  className={clsx(
                    "flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left transition-colors",
                    selected === item.id ? "border-accent bg-accent-soft" : "border-line bg-surface-2 hover:border-line-strong",
                  )}
                >
                  <span className="min-w-0">
                    <span className="block truncate text-[13px] font-medium">{item.title}</span>
                    <span className="font-mono text-[11px] text-ink-3">{item.version}</span>
                  </span>
                  {item.draft && <Tag>Rubric 草稿</Tag>}
                </button>
              ))}
            </div>
          )}
        </Field>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={onDrop}
          onClick={() => input.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
          className={clsx(
            "flex cursor-pointer flex-col items-center rounded-xl border border-dashed px-6 py-8 text-center transition-colors",
            over ? "border-accent bg-accent-soft" : "border-line-strong hover:bg-surface-2",
          )}
        >
          <motion.div animate={{ y: over ? -4 : 0 }} className="text-ink-3">
            <UploadCloud size={26} strokeWidth={1.5} />
          </motion.div>
          <div className="mt-2 text-[13px] font-medium">拖入 ZIP，或点击选择</div>
          <div className="mt-0.5 text-xs text-ink-3">可一次选择多个小组的提交</div>
          <input
            ref={input}
            type="file"
            accept=".zip"
            multiple
            hidden
            onChange={(e) => {
              if (e.target.files) add(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {files.length > 0 && (
          <ul className="max-h-40 space-y-1 overflow-y-auto">
            <AnimatePresence initial={false}>
              {files.map((file) => (
                <motion.li
                  key={file.name + file.size}
                  layout
                  initial={{ opacity: 0, height: 0 }}
                  animate={{ opacity: 1, height: "auto" }}
                  exit={{ opacity: 0, height: 0 }}
                  className="flex items-center gap-2 overflow-hidden rounded-lg bg-surface-2 px-2.5 text-[13px]"
                >
                  <FileArchive size={14} className="shrink-0 text-ink-3" />
                  <span className="min-w-0 flex-1 truncate py-1.5">{file.name}</span>
                  <span className="num text-xs text-ink-3">{fmtBytes(file.size)}</span>
                  <button
                    aria-label="移除"
                    onClick={() => setFiles((list) => list.filter((f) => f !== file))}
                    className="text-ink-3 hover:text-ink"
                  >
                    <X size={14} />
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        )}

        {create.error && <ErrorNote error={create.error} />}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>取消</Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={!selected || files.length === 0}
            onClick={() => create.mutate()}
          >
            导入 {files.length || ""} 个压缩包
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
