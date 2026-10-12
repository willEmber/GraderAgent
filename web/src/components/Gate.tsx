import clsx from "clsx";
import { Calculator, FileArchive, Lock, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState, type FormEvent } from "react";
import { login } from "../lib/api";
import { Logo } from "./Shell";
import { Button, ease, ErrorNote, Field, Input } from "./ui";

const STEPS = [
  {
    icon: FileArchive,
    label: "导入作业",
    title: "批量导入学生作业",
    text: "上传学生提交的压缩包，自动找出其中的源码、实验报告和 AI 交互记录，不要求固定的目录或文件名。",
  },
  {
    icon: ShieldCheck,
    label: "隔离运行",
    title: "在隔离环境中编译和测试",
    text: "从源码重新编译，在不能联网、接触不到本机文件的隔离环境里运行教师的测试，不运行学生自带的程序文件。",
  },
  {
    icon: Sparkles,
    label: "AI 审阅",
    title: "AI 辅助审阅材料",
    text: "AI 分析每份程序的操作方式，对照源码、报告和测试结果逐项给出建议分，每一条都附带可以核对的依据。",
  },
  {
    icon: Calculator,
    label: "汇总评分",
    title: "按评分标准汇总分数",
    text: "总分由系统按评分标准计算，不由 AI 直接给出；证据不足的项目留给教师判断，不会按 0 分处理。",
  },
  {
    icon: UserCheck,
    label: "教师确认",
    title: "教师复核、确认并导出",
    text: "教师可以查看依据、修改分数、填写答辩与个人表现，确认后导出成绩表，所有修改都有记录。",
  },
];

const STEP_MS = 3200;

export function Gate({ onReady }: { onReady: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username.trim(), password);
      onReady();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative grid min-h-screen overflow-hidden lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
      <div aria-hidden className="pointer-events-none absolute inset-0">
        <div className="gate-grid absolute inset-0" />
        <div className="gate-orb absolute -left-40 -top-40 size-[560px] rounded-full" style={{ background: "var(--accent)" }} />
        <div
          className="gate-orb absolute -bottom-52 left-1/3 size-[520px] rounded-full"
          style={{ background: "var(--good)", animationDelay: "-9s" }}
        />
      </div>

      <motion.div
        initial="hidden"
        animate="show"
        variants={{ show: { transition: { staggerChildren: 0.08 } } }}
        className="relative hidden flex-col justify-between px-14 py-12 lg:flex"
      >
        <motion.div variants={rise}>
          <Logo />
        </motion.div>
        <div className="max-w-[600px]">
          <motion.div variants={rise} className="eyebrow mb-4 flex items-center gap-2 text-accent">
            <span className="relative flex size-1.5">
              <span className="absolute inset-0 animate-ping rounded-full bg-accent opacity-70" />
              <span className="relative size-1.5 rounded-full bg-accent" />
            </span>
            C 语言综合实践作业 · AI 辅助批改
          </motion.div>
          <motion.h1 variants={rise} className="text-[40px] font-semibold leading-[1.15] tracking-tight">
            <span className="gate-title">GraderAgent</span>
            <br />
            让每一分都有据可查
          </motion.h1>
          <motion.p variants={rise} className="mt-4 max-w-[520px] text-[15px] leading-relaxed text-ink-2">
            批量导入学生作业，自动编译、测试并整理证据，给出逐项建议分，由教师复核确认后导出成绩。
          </motion.p>
          <motion.div variants={rise}>
            <Workflow />
          </motion.div>
        </div>
        <motion.div variants={rise} className="flex items-center gap-2 text-xs text-ink-3">
          <Lock size={13} />
          学生作业和成绩只保存在本机；发给 AI 的材料会先隐去学生的姓名和学号。
        </motion.div>
      </motion.div>

      <div className="relative grid place-items-center px-4 py-10">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, ease, delay: 0.15 }}
          className="gate-frame relative w-full max-w-[400px] rounded-[15px] p-px"
        >
          <form onSubmit={submit} className="card relative border-0 p-7">
            <div className="lg:hidden">
              <Logo />
            </div>
            <h2 className="mt-7 text-xl font-semibold tracking-tight lg:mt-0">登录 GraderAgent</h2>
            <p className="mt-1.5 text-[13px] text-ink-3">登录后可导入作业、查看批改结果并确认成绩。</p>
            <div className="mt-6 space-y-4">
              <Field label="账号">
                <Input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoFocus />
              </Field>
              <Field label="密码">
                <Input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                />
              </Field>
              {error != null && <ErrorNote error={error} />}
              <Button variant="primary" type="submit" loading={busy} disabled={!username.trim() || !password} className="w-full">
                登录
              </Button>
            </div>
          </form>
        </motion.div>
      </div>
    </div>
  );
}

const rise = {
  hidden: { opacity: 0, y: 14 },
  show: { opacity: 1, y: 0, transition: { duration: 0.55, ease } },
};

// 批改流程示意：依次点亮五个环节并显示说明，鼠标停在某一环节时暂停轮播。
function Workflow() {
  const reduced = useReducedMotion();
  const [active, setActive] = useState(0);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (reduced || paused) return;
    const timer = setInterval(() => setActive((n) => (n + 1) % STEPS.length), STEP_MS);
    return () => clearInterval(timer);
  }, [reduced, paused]);

  const step = STEPS[active];
  return (
    <div className="mt-10" onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}>
      <div className="relative flex justify-between">
        <div className="absolute inset-x-[22px] top-[21px] h-px bg-line-strong" />
        <motion.div
          className="absolute left-[22px] top-[21px] h-px origin-left bg-accent"
          style={{ width: "calc(100% - 44px)" }}
          animate={{ scaleX: active / (STEPS.length - 1) }}
          transition={{ duration: 0.6, ease }}
        />
        {STEPS.map((item, index) => {
          const Icon = item.icon;
          const on = index === active;
          const done = index < active;
          return (
            <button
              key={item.label}
              type="button"
              onMouseEnter={() => setActive(index)}
              onFocus={() => setActive(index)}
              className="relative flex w-[72px] flex-col items-center gap-2.5 first:items-start last:items-end"
            >
              <span className="relative grid size-11 place-items-center">
                {on && <span className="orbit absolute -inset-[3px] rounded-full" />}
                <span
                  className={clsx(
                    "relative grid size-11 place-items-center rounded-full border bg-surface-1 transition-colors duration-500",
                    on ? "border-accent text-accent" : done ? "border-line-strong text-ink-2" : "border-line text-ink-3",
                  )}
                  style={on ? { boxShadow: "0 0 26px -6px var(--accent)" } : undefined}
                >
                  <Icon size={18} />
                </span>
              </span>
              <span className={clsx("text-xs transition-colors duration-300", on ? "font-medium text-ink" : "text-ink-3")}>
                {item.label}
              </span>
            </button>
          );
        })}
      </div>
      <div className="card mt-6 h-[104px] overflow-hidden px-5 py-4">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={active}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.25, ease }}
          >
            <div className="flex items-center gap-2 text-[13px] font-semibold">
              <span className="num text-xs font-medium text-accent">0{active + 1}</span>
              {step.title}
            </div>
            <p className="mt-1.5 text-[13px] leading-relaxed text-ink-2">{step.text}</p>
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
