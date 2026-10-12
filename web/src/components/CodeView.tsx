import clsx from "clsx";
import { useEffect, useMemo, useRef } from "react";

const KEYWORDS = new Set(
  "auto break case char const continue default do double else enum extern float for goto if inline int long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool true false NULL size_t FILE".split(" "),
);

type Token = { text: string; kind?: "comment" | "string" | "number" | "keyword" | "macro" | "call" };

const tokenColor: Record<NonNullable<Token["kind"]>, string> = {
  comment: "var(--ink-3)",
  string: "var(--good)",
  number: "var(--warn)",
  keyword: "var(--accent-strong)",
  macro: "var(--infra)",
  call: "var(--info)",
};

// 轻量 C 词法着色：逐行处理，只跨行跟踪块注释状态。学生文本始终作为纯文本节点渲染。
function tokenize(lines: string[]): Token[][] {
  let inBlock = false;
  return lines.map((line) => {
    const tokens: Token[] = [];
    let i = 0;
    const push = (text: string, kind?: Token["kind"]) => text && tokens.push({ text, kind });
    if (!inBlock && /^\s*#/.test(line)) {
      const cut = line.indexOf("//");
      push(cut < 0 ? line : line.slice(0, cut), "macro");
      if (cut >= 0) push(line.slice(cut), "comment");
      return tokens;
    }
    while (i < line.length) {
      if (inBlock) {
        const end = line.indexOf("*/", i);
        if (end < 0) {
          push(line.slice(i), "comment");
          i = line.length;
        } else {
          push(line.slice(i, end + 2), "comment");
          i = end + 2;
          inBlock = false;
        }
        continue;
      }
      const rest = line.slice(i);
      let match: RegExpExecArray | null;
      if (rest.startsWith("//")) {
        push(rest, "comment");
        break;
      }
      if (rest.startsWith("/*")) {
        inBlock = true;
        continue;
      }
      if ((match = /^"(?:\\.|[^"\\])*"?|^'(?:\\.|[^'\\])*'?/.exec(rest))) {
        push(match[0], "string");
      } else if ((match = /^(?:0[xX][\da-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?)[uUlLfF]*/.exec(rest))) {
        push(match[0], "number");
      } else if ((match = /^[A-Za-z_]\w*/.exec(rest))) {
        const word = match[0];
        push(word, KEYWORDS.has(word) ? "keyword" : /^\s*\(/.test(rest.slice(word.length)) ? "call" : undefined);
      } else {
        match = /^(?:\s+|[^\sA-Za-z_\d"'/]+|\/)/.exec(rest)!;
        push(match[0]);
      }
      i += match[0].length;
    }
    return tokens;
  });
}

export function CodeView({
  text,
  language,
  highlight,
  maxHeight = 640,
}: {
  text: string;
  language?: "c" | "plain";
  highlight?: [number, number] | null;
  maxHeight?: number;
}) {
  const container = useRef<HTMLDivElement>(null);
  const lines = useMemo(() => text.split("\n"), [text]);
  const tokens = useMemo(
    () => (language === "c" ? tokenize(lines) : lines.map((line) => [{ text: line }] as Token[])),
    [lines, language],
  );
  const width = String(lines.length).length;

  useEffect(() => {
    if (!highlight) return;
    const node = container.current?.querySelector(`[data-line="${highlight[0]}"]`);
    node?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlight, text]);

  return (
    <div
      ref={container}
      className="overflow-auto rounded-xl border border-line bg-bg font-mono text-[12.5px] leading-[1.65]"
      style={{ maxHeight, fontVariantLigatures: "none" }}
    >
      <pre className="min-w-max py-3">
        {tokens.map((line, index) => {
          const n = index + 1;
          const marked = highlight && n >= highlight[0] && n <= highlight[1];
          return (
            <div
              key={n}
              data-line={n}
              className={clsx("flex pr-4", marked && "bg-accent-soft")}
              style={marked ? { boxShadow: "inset 2px 0 0 var(--accent)" } : undefined}
            >
              <span
                className="sticky left-0 box-content shrink-0 select-none bg-bg pl-3 pr-4 text-right text-ink-3"
                style={{ width: `${width}ch`, background: marked ? "var(--surface-2)" : undefined }}
              >
                {n}
              </span>
              <code className={clsx(language !== "c" && "whitespace-pre-wrap break-all")}>
                {line.map((token, i) =>
                  token.kind ? (
                    <span key={i} style={{ color: tokenColor[token.kind] }}>
                      {token.text}
                    </span>
                  ) : (
                    token.text
                  ),
                )}
                {line.length === 0 && " "}
              </code>
            </div>
          );
        })}
      </pre>
    </div>
  );
}
