import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import clsx from "clsx";
import { AlertTriangle, Check, Loader2, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type TextareaHTMLAttributes,
} from "react";
import { calm } from "../lib/api";
import { type Tone, toneVar } from "../lib/format";

export const ease = [0.16, 1, 0.3, 1] as const;

/* ---------- 布局与入场 ---------- */

export function Page({ children }: { children: ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease }}
      className="mx-auto w-full max-w-[1440px] px-8 pb-16 pt-7"
    >
      {children}
    </motion.div>
  );
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-7 flex items-end justify-between gap-6">
      <div className="min-w-0">
        {eyebrow && <div className="eyebrow mb-2">{eyebrow}</div>}
        <h1 className="text-[26px] font-semibold leading-tight tracking-tight">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-ink-2">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

// 交错入场：父容器控制子项依次出现。
export function Stagger({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <motion.div
      className={className}
      initial="hidden"
      animate="show"
      variants={{ show: { transition: { staggerChildren: 0.05 } } }}
    >
      {children}
    </motion.div>
  );
}

export const riseItem = {
  hidden: { opacity: 0, y: 12 },
  show: { opacity: 1, y: 0, transition: { duration: 0.45, ease } },
};

export function Card({
  children,
  className,
  title,
  hint,
  actions,
  rise = true,
}: {
  children: ReactNode;
  className?: string;
  title?: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  rise?: boolean;
}) {
  return (
    <motion.section variants={rise ? riseItem : undefined} className={clsx("card", className)}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-4 px-5 pt-4">
          <div className="min-w-0">
            <h2 className="text-[13px] font-semibold tracking-tight">{title}</h2>
            {hint && <p className="mt-0.5 text-xs text-ink-3">{hint}</p>}
          </div>
          {actions}
        </header>
      )}
      {children}
    </motion.section>
  );
}

/* ---------- 基础控件 ---------- */

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
  icon?: ReactNode;
};

export function Button({
  variant = "secondary",
  size = "md",
  loading,
  icon,
  children,
  className,
  disabled,
  ...rest
}: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={clsx(
        "inline-flex select-none items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium transition-[background,border-color,transform,opacity] duration-150 active:scale-[0.98] disabled:opacity-45 disabled:active:scale-100",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-[13px]",
        variant === "primary" &&
          "bg-accent text-accent-ink shadow-[0_1px_0_rgba(255,255,255,0.25)_inset] hover:bg-accent-strong",
        variant === "secondary" &&
          "border border-line-strong bg-surface-2 text-ink hover:bg-surface-3",
        variant === "ghost" && "text-ink-2 hover:bg-surface-2 hover:text-ink",
        variant === "danger" && "border border-bad/40 bg-bad/10 text-ink hover:bg-bad/20",
        className,
      )}
    >
      {loading ? <Loader2 size={14} className="animate-spin" /> : icon}
      {children}
    </button>
  );
}

const fieldClass =
  "w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-ink placeholder:text-ink-3 transition-colors focus:border-accent focus:outline-none";

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx(fieldClass, "h-9", props.className)} />;
}

export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={clsx(fieldClass, "py-2", props.className)} />;
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 flex items-baseline justify-between text-xs font-medium text-ink-2">
        {label}
        {hint && <span className="font-normal text-ink-3">{hint}</span>}
      </span>
      {children}
    </label>
  );
}

// 状态徽标：色点 + 文字，颜色不单独承担含义；文字始终用墨色。
export function Pill({
  tone,
  children,
  solid,
  title,
}: {
  tone: Tone;
  children: ReactNode;
  solid?: boolean;
  title?: string;
}) {
  return (
    <span
      title={title}
      className="inline-flex h-[22px] items-center gap-1.5 whitespace-nowrap rounded-full border px-2 text-xs font-medium text-ink"
      style={{
        borderColor: `color-mix(in oklab, ${toneVar[tone]} 35%, transparent)`,
        background: `color-mix(in oklab, ${toneVar[tone]} ${solid ? 22 : 10}%, transparent)`,
      }}
    >
      <span className="size-1.5 rounded-full" style={{ background: toneVar[tone] }} />
      {children}
    </span>
  );
}

export function Tag({ children, mono }: { children: ReactNode; mono?: boolean }) {
  return (
    <span
      className={clsx(
        "inline-flex h-5 items-center rounded-md border border-line bg-surface-2 px-1.5 text-[11px] text-ink-2",
        mono && "font-mono",
      )}
    >
      {children}
    </span>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("shimmer", className)} />;
}

export function Empty({
  icon,
  title,
  children,
  action,
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      {icon && (
        <div className="mb-4 grid size-11 place-items-center rounded-xl border border-line bg-surface-2 text-ink-3">
          {icon}
        </div>
      )}
      <div className="font-medium">{title}</div>
      {children && <p className="mt-1 max-w-sm text-[13px] text-ink-3">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  return (
    <div className="flex items-start gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-[13px] text-ink-2">
      <AlertTriangle size={15} className="mt-0.5 shrink-0 text-ink-3" />
      <span>{calm(error)}</span>
    </div>
  );
}

export function Notice({
  tone = "warn",
  children,
}: {
  tone?: Tone;
  children: ReactNode;
}) {
  return (
    <div
      className="flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-[13px] text-ink-2"
      style={{
        borderColor: `color-mix(in oklab, ${toneVar[tone]} 30%, transparent)`,
        background: `color-mix(in oklab, ${toneVar[tone]} 7%, transparent)`,
      }}
    >
      <AlertTriangle size={15} className="mt-0.5 shrink-0" style={{ color: toneVar[tone] }} />
      <div>{children}</div>
    </div>
  );
}

/* ---------- 标签页 ---------- */

export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  id,
}: {
  tabs: { id: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
  id: string;
}) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-line">
      {tabs.map((tab) => (
        <button
          key={tab.id}
          role="tab"
          aria-selected={value === tab.id}
          onClick={() => onChange(tab.id)}
          className={clsx(
            "relative flex h-10 items-center gap-1.5 px-3 text-[13px] font-medium transition-colors",
            value === tab.id ? "text-ink" : "text-ink-3 hover:text-ink-2",
          )}
        >
          {tab.label}
          {tab.count !== undefined && (
            <span className="num rounded-full bg-surface-3 px-1.5 text-[11px] text-ink-2">
              {tab.count}
            </span>
          )}
          {value === tab.id && (
            <motion.span
              layoutId={`tab-${id}`}
              className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-accent"
              transition={{ duration: 0.3, ease }}
            />
          )}
        </button>
      ))}
    </div>
  );
}

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  id,
}: {
  options: { id: T; label: ReactNode }[];
  value: T;
  onChange: (value: T) => void;
  id: string;
}) {
  return (
    <div className="inline-flex rounded-lg border border-line bg-surface-2 p-0.5">
      {options.map((option) => (
        <button
          key={option.id}
          onClick={() => onChange(option.id)}
          aria-pressed={value === option.id}
          className={clsx(
            "relative h-7 rounded-md px-2.5 text-xs font-medium transition-colors",
            value === option.id ? "text-ink" : "text-ink-3 hover:text-ink-2",
          )}
        >
          {value === option.id && (
            <motion.span
              layoutId={`seg-${id}`}
              className="absolute inset-0 rounded-md border border-line-strong bg-surface-3"
              transition={{ duration: 0.25, ease }}
            />
          )}
          <span className="relative">{option.label}</span>
        </button>
      ))}
    </div>
  );
}

/* ---------- 对话框与提示 ---------- */

export function Dialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  width = 480,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: ReactNode;
  children: ReactNode;
  width?: number;
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <AnimatePresence>
        {open && (
          <DialogPrimitive.Portal forceMount>
            <DialogPrimitive.Overlay asChild>
              <motion.div
                className="fixed inset-0 z-40 bg-black/55 backdrop-blur-[3px]"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
              />
            </DialogPrimitive.Overlay>
            <DialogPrimitive.Content asChild>
              <motion.div
                className="card fixed left-1/2 top-[14vh] z-50 max-h-[76vh] overflow-y-auto p-6"
                style={{ width, maxWidth: "calc(100vw - 32px)", x: "-50%" }}
                initial={{ opacity: 0, y: 16, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 8, scale: 0.98 }}
                transition={{ duration: 0.25, ease }}
              >
                <div className="mb-5 flex items-start justify-between gap-4">
                  <div>
                    <DialogPrimitive.Title className="text-base font-semibold tracking-tight">
                      {title}
                    </DialogPrimitive.Title>
                    <DialogPrimitive.Description className="mt-1 text-[13px] text-ink-3">
                      {description}
                    </DialogPrimitive.Description>
                  </div>
                  <DialogPrimitive.Close
                    aria-label="关闭"
                    className="grid size-7 shrink-0 place-items-center rounded-md text-ink-3 hover:bg-surface-2 hover:text-ink"
                  >
                    <X size={15} />
                  </DialogPrimitive.Close>
                </div>
                {children}
              </motion.div>
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal>
        )}
      </AnimatePresence>
    </DialogPrimitive.Root>
  );
}

export function Tip({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          sideOffset={6}
          className="z-50 max-w-xs rounded-lg border border-line-strong bg-surface-3 px-2.5 py-1.5 text-xs text-ink shadow-xl"
        >
          {label}
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}

export const TooltipProvider = TooltipPrimitive.Provider;

/* ---------- Toast ---------- */

type Toast = { id: number; kind: "ok" | "error"; text: string };
const ToastContext = createContext<(kind: Toast["kind"], text: string) => void>(() => {});
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list, { id, kind, text }]);
    setTimeout(() => setToasts((list) => list.filter((t) => t.id !== id)), 4200);
  }, []);
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed bottom-6 right-6 z-[60] flex w-[340px] flex-col gap-2"
      >
        <AnimatePresence>
          {toasts.map((toast) => (
            <motion.div
              key={toast.id}
              layout
              initial={{ opacity: 0, y: 12, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, x: 24 }}
              transition={{ duration: 0.25, ease }}
              className="card pointer-events-auto flex items-start gap-2.5 px-3.5 py-3 text-[13px]"
            >
              <span
                className="mt-0.5 grid size-4 shrink-0 place-items-center rounded-full text-white"
                style={{ background: toast.kind === "ok" ? "var(--good)" : "var(--ink-3)" }}
              >
                {toast.kind === "ok" ? <Check size={11} strokeWidth={3} /> : <span className="text-[10px] font-bold leading-none">i</span>}
              </span>
              <span>{toast.text}</span>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}
