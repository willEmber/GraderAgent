import { Plus, Trash2 } from "lucide-react";
import { Button, Field, Input, Textarea } from "../../components/ui";
import type { MaterialRule, TaskCase, TaskConfig, TaskCriterion } from "../../lib/api";
import { fmtScore } from "../../lib/format";

export const selectClass = "h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-ink focus:border-accent focus:outline-none";

const roles: Record<string, string> = {
  report: "报告", source: "源码", data: "数据", log: "日志", ai_record: "协作记录", other: "其他材料",
};
const formats = ["pdf", "docx", "md", "txt", "c", "h", "csv", "json", "log"];

function newKey(prefix: string) {
  return `${prefix}_${crypto.getRandomValues(new Uint32Array(1))[0].toString(16)}`;
}

function remove(label: string, onClick: () => void) {
  return <Button variant="ghost" aria-label={label} onClick={onClick} icon={<Trash2 size={14} />} />;
}

export function MaterialsEditor({ rules, onChange }: { rules: MaterialRule[]; onChange: (rules: MaterialRule[]) => void }) {
  const update = (index: number, patch: Partial<MaterialRule>) =>
    onChange(rules.map((rule, i) => i === index ? { ...rule, ...patch } : rule));
  const available = Object.entries(roles).filter(([role]) => !rules.some((r) => r.role === role));
  return (
    <div className="space-y-3 border-t border-line pt-4">
      <h3 className="text-sm font-medium">提交材料</h3>
      {rules.map((rule, i) => (
        <div key={rule.role} className="space-y-2 rounded-xl border border-line p-3">
          <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto_auto] items-end gap-2">
            <Field label="名称"><Input value={rule.title} onChange={(e) => update(i, { title: e.target.value })} /></Field>
            <Field label="角色">
              <select className={selectClass} value={rule.role} onChange={(e) => update(i, { role: e.target.value })}>
                <option value={rule.role}>{roles[rule.role] ?? rule.role}</option>
                {available.map(([role, title]) => <option key={role} value={role}>{title}</option>)}
              </select>
            </Field>
            <label className="mb-2 flex items-center gap-1.5 text-xs"><input type="checkbox" checked={rule.required} onChange={(e) => update(i, { required: e.target.checked })} /> 必交</label>
            {remove("移除材料", () => onChange(rules.filter((_, j) => i !== j)))}
          </div>
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {formats.map((format) => <label key={format} className="flex items-center gap-1 text-xs text-ink-2">
              <input type="checkbox" checked={rule.formats.includes(format)}
                onChange={(e) => update(i, { formats: e.target.checked ? [...rule.formats, format] : rule.formats.filter((f) => f !== format) })} />
              {format.toUpperCase()}
            </label>)}
          </div>
        </div>
      ))}
      <Button variant="secondary" disabled={!available.length} icon={<Plus size={14} />} onClick={() => {
        const next = available[0];
        if (next) onChange([...rules, { role: next[0], title: next[1], required: true, formats: next[0] === "source" ? ["c", "h"] : ["pdf", "docx", "md"] }]);
      }}>添加材料</Button>
    </div>
  );
}

function manual(): TaskCriterion {
  return { id: newKey("criterion"), title: "", points: 5, source: "teacher_only" };
}

function item() {
  return { id: newKey("item"), title: "", criteria: [manual()] };
}

type Edit = (change: (next: TaskConfig) => void) => void;

export function RubricEditor({ config, edit }: { config: TaskConfig; edit: Edit }) {
  const groups = config.rubric.categories;
  const points = groups.reduce((sum, group) =>
    sum + group.items.reduce((total, i) => total + i.criteria.reduce((acc, c) => acc + c.points, 0), 0), 0);
  return (
    <div className="space-y-4">
      <div className="flex items-end gap-4">
        <Field label="作业满分"><Input type="number" min={0.01} step=".01" value={config.rubric.max_points} onChange={(e) => edit((next) => { next.rubric.max_points = Number(e.target.value); })} /></Field>
        <div className="pb-2 text-sm text-ink-2">已分配 {fmtScore(points)} 分</div>
        <Button variant="ghost" onClick={() => edit((next) => { next.rubric.max_points = Math.round(points * 100) / 100; })}>取分值合计</Button>
      </div>
      {groups.map((group, g) => (
        <section key={group.id} className="space-y-3 rounded-xl border border-line bg-surface-2/50 p-4">
          <div className="flex items-end gap-2">
            <div className="flex-1"><Field label="分类名称"><Input value={group.title} onChange={(e) => edit((n) => { n.rubric.categories[g].title = e.target.value; })} /></Field></div>
            {remove("移除分类", () => edit((n) => { n.rubric.categories.splice(g, 1); }))}
          </div>
          {group.items.map((score, i) => (
            <div key={score.id} className="space-y-3 rounded-lg border border-line bg-surface-1 p-3">
              <div className="flex items-end gap-2">
                <div className="flex-1"><Field label="评分项"><Input value={score.title} onChange={(e) => edit((n) => { n.rubric.categories[g].items[i].title = e.target.value; })} /></Field></div>
                {remove("移除评分项", () => edit((n) => { n.rubric.categories[g].items.splice(i, 1); }))}
              </div>
              {score.criteria.map((criterion, c) => (
                <CriterionFields key={criterion.id} config={config} value={criterion}
                  change={(x) => edit((n) => { n.rubric.categories[g].items[i].criteria[c] = x; })}
                  drop={() => edit((n) => { n.rubric.categories[g].items[i].criteria.splice(c, 1); })} />
              ))}
              <Button variant="ghost" icon={<Plus size={14} />} onClick={() => edit((n) => { n.rubric.categories[g].items[i].criteria.push(manual()); })}>加准则</Button>
            </div>
          ))}
          <Button variant="secondary" icon={<Plus size={14} />} onClick={() => edit((n) => { n.rubric.categories[g].items.push(item()); })}>加评分项</Button>
        </section>
      ))}
      <Button variant="secondary" icon={<Plus size={14} />} onClick={() => edit((n) => {
        n.rubric.categories.push({ id: newKey("category"), title: "", items: [item()] });
      })}>加分类</Button>
    </div>
  );
}

function CriterionFields({ config, value, change, drop }: {
  config: TaskConfig; value: TaskCriterion; change: (value: TaskCriterion) => void; drop: () => void;
}) {
  const update = (patch: Partial<TaskCriterion>) => change({ ...value, ...patch });
  const levels = value.levels ?? [];
  const cases = config.tests?.cases.filter((c) => c.tier !== "extended") ?? [];
  return (
    <div className="space-y-3 border-t border-line pt-3">
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)_80px_auto] items-end gap-2">
        <Field label="判分准则"><Input value={value.title} onChange={(e) => update({ title: e.target.value })} /></Field>
        <Field label="评分方式">
          <select value={value.source} className={selectClass} onChange={(e) => {
            const source = e.target.value as TaskCriterion["source"];
            update({ source, roles: source === "finding" ? config.submission.materials.slice(0, 1).map((m) => m.role) : [],
              levels: source === "finding" ? [
                { id: "full", points: value.points, description: "" }, { id: "absent", points: 0, description: "" },
              ] : [], case_points: {} });
          }}>
            <option value="teacher_only">教师填写</option>
            <option value="finding">材料评阅</option>
            <option value="tests" disabled={config.runner === "materials"}>程序测试</option>
          </select>
        </Field>
        <Field label="分值"><Input type="number" min=".01" step=".01" value={value.points} onChange={(e) => update({ points: Number(e.target.value) })} /></Field>
        {remove("移除准则", drop)}
      </div>
      <Field label="判分说明（可选）"><Input value={value.description ?? ""} placeholder="教师需核对的具体表现" onChange={(e) => update({ description: e.target.value || null })} /></Field>
      {value.source === "finding" && <>
        <div className="flex flex-wrap gap-3 text-xs">
          <span className="font-medium">引用材料</span>
          {config.submission.materials.map((m) => <label key={m.role} className="flex items-center gap-1">
            <input type="checkbox" checked={value.roles?.includes(m.role) ?? false} onChange={(e) => update({
              roles: e.target.checked ? [...(value.roles ?? []), m.role] : (value.roles ?? []).filter((r) => r !== m.role),
            })} />{m.title}
          </label>)}
        </div>
        {levels.map((level, i) => (
          <div key={level.id} className="grid grid-cols-[1fr_95px_auto] items-end gap-2">
            <Field label={`档位 ${i + 1} 的可观察表现`}><Input value={level.description} onChange={(e) => update({
              levels: levels.map((v, j) => i === j ? { ...v, description: e.target.value } : v),
            })} /></Field>
            <Field label="档位得分"><Input type="number" step=".01" min={0} max={value.points} value={level.points} onChange={(e) => update({
              levels: levels.map((v, j) => i === j ? { ...v, points: Number(e.target.value) } : v),
            })} /></Field>
            {remove("移除档位", () => update({ levels: levels.filter((_, j) => j !== i) }))}
          </div>
        ))}
        <Button variant="ghost" icon={<Plus size={14} />} disabled={levels.length >= 12} onClick={() => update({
          levels: [...levels, { id: newKey("level"), points: 0, description: "" }],
        })}>加评分档位</Button>
      </>}
      {value.source === "tests" && <div className="grid gap-2 sm:grid-cols-3">
        {cases.length === 0 && <p className="text-xs text-ink-3">在“测试与资产”添加计分用例。</p>}
        {cases.map((c) => <Field key={c.id} label={c.title || c.id} hint="用例配分">
          <Input type="number" step=".01" min="0" value={value.case_points?.[c.id] ?? ""} onChange={(e) => {
            const points = { ...value.case_points };
            if (Number(e.target.value) > 0) points[c.id] = Number(e.target.value);
            else delete points[c.id];
            update({ case_points: points });
          }} />
        </Field>)}
      </div>}
    </div>
  );
}

export function TestsEditor({ config, edit, assets }: { config: TaskConfig; edit: Edit; assets: string[] }) {
  const suite = config.tests ?? { comparator: "text_exact", cases: [] };
  const update = (index: number, patch: Partial<TaskCase>) =>
    edit((next) => { next.tests!.cases[index] = { ...suite.cases[index], ...patch }; });
  if (config.runner === "legacy_c_project") return (
    <div className="space-y-2">
      <h3 className="text-sm font-medium">课程核心用例</h3>
      <ul className="grid gap-2 text-xs sm:grid-cols-2">{suite.cases.map((c) => <li key={c.id} className="rounded-lg border border-line p-2">{c.id} · {c.title || c.id}</li>)}</ul>
    </div>
  );
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <Field label="批改方式">
          <select className={selectClass} value={config.runner} onChange={(e) => edit((next) => {
            next.runner = e.target.value === "c_stdio" ? "c_stdio" : "materials";
            next.tests = next.runner === "c_stdio" ? { comparator: "text_exact", cases: [] } : undefined;
          })}><option value="materials">文档评阅</option><option value="c_stdio">C 标准输入输出</option></select>
        </Field>
        {config.runner === "c_stdio" && <Field label="输出比较规则">
          <select className={selectClass} value={suite.comparator} onChange={(e) => edit((next) => {
            next.tests = { ...suite, comparator: e.target.value === "integer_sequence" ? "integer_sequence" : "text_exact" };
          })}><option value="text_exact">文本完全相同（统一换行）</option><option value="integer_sequence">整数顺序相同（忽略空白差异）</option></select>
        </Field>}
      </div>
      {config.runner === "c_stdio" && <>
        {suite.cases.map((c, i) => <div key={c.id} className="space-y-2 rounded-xl border border-line p-3">
          <div className="grid grid-cols-[1fr_auto_auto] items-end gap-2">
            <Field label="用例名称"><Input value={c.title ?? ""} onChange={(e) => update(i, { title: e.target.value || null })} /></Field>
            <label className="mb-2 flex items-center gap-1.5 text-xs"><input type="checkbox" checked={c.tier === "extended"} onChange={(e) => update(i, { tier: e.target.checked ? "extended" : "core" })} /> 仅反馈</label>
            {remove("移除测试用例", () => edit((next) => { next.tests!.cases.splice(i, 1); }))}
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            <CaseText label="标准输入" text={c.stdin} asset={c.input_asset} assets={assets}
              update={(stdin, input_asset) => update(i, { stdin, input_asset })} />
            <CaseText label="期望输出" text={c.expected_stdout} asset={c.expected_asset} assets={assets}
              update={(expected_stdout, expected_asset) => update(i, { expected_stdout, expected_asset })} />
          </div>
        </div>)}
        <Button variant="secondary" icon={<Plus size={14} />} onClick={() => edit((next) => {
          next.tests = { ...suite, cases: [...suite.cases, { id: newKey("case"), title: `用例 ${suite.cases.length + 1}`, stdin: "", expected_stdout: "" }] };
        })}>添加测试用例</Button>
      </>}
    </div>
  );
}

function CaseText({ label, text, asset, assets, update }: {
  label: string; text?: string | null; asset?: string | null; assets: string[];
  update: (text: string | null, asset: string | null) => void;
}) {
  return (
    <div className="space-y-1.5">
      <Field label={label}>
        <select className={selectClass} value={asset ?? ""} onChange={(e) => update(e.target.value ? null : "", e.target.value || null)}>
          <option value="">直接输入文本</option>
          {asset && !assets.includes(asset) && <option value={asset}>{asset}（缺失）</option>}
          {assets.map((name) => <option key={name}>{name}</option>)}
        </select>
      </Field>
      {!asset && <Textarea aria-label={label} rows={3} className="font-mono" value={text ?? ""} onChange={(e) => update(e.target.value, null)} />}
    </div>
  );
}
