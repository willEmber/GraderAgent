import json

from grader.domain import AdapterPlan, Artifact, ExtractorRepair
from grader.indexer import llm_artifacts
from grader.llm import Provider

INTERPRET_PROMPT = """你是 C 项目接口分析器，生成安全的外部适配计划，不修改学生源码。
sources 只写 artifact 别名（A0001.c 等），不能写宿主路径。targets 第一项是主程序。
主程序应是完成 CSV 读取、模型和预测的完整项目入口；bug/demo/自测片段属于辅助材料，不能当主程序。
primary_candidates 是静态分析提供的入口线索，优先检查这些入口的功能，不代表评分结论。
每个 target/action 必须有可回查源码引文。不要运行 Makefile 或脚本。
每条引文尽量仅复制 1–3 行连续源码，不抄整个菜单或函数；行号必须来自给定材料。
操作引文优先选实际控制分支或参数解析，避免引用菜单帮助字符串。
excerpt 必须保留源码中的反斜杠和引号，不能将 C 字符串的 \\n 改成换行或删去。
修订反馈的 actual_lines 是准确原文，可以直接复制其中短片段，不能补写原文没有的引号。
build flags 不含链接库；libs 只写库名，例如 ["m"]，不写 ["-lm"]。
CLI argv 仅含程序参数，不包含可执行文件名；menu steps 用 send 表示每行输入，expect 可省略。
requires 只用于菜单会话内的能力依赖，如 load_dataset/load_model；CLI 自包含。
requires 不会替你执行该能力本身：menu 必须写非空 steps；cli 必须写非空 argv。
即使 requires 已列出全部前置能力，当前菜单操作仍必须提供 steps；不能只返回 mode/requires/citations。
菜单动作字段形式为 {"mode":"menu","steps":[{"send":"从源码确认的菜单编号"}],"requires":[],"citations":[...]}
编号、输入路径和提示全部从源码核对，不照抄示例；不确定的动作请省略并写入 unsupported。
steps 中 expect 是发送该步输入之前等待的提示，不是发送之后的成功文字。
默认省略 expect，让系统根据输出静默发送输入。确有必要时，expect 是 Python 正则；
提示中的圆括号、方括号等必须按正则字面量转义，不能把提示文字直接当正则。
占位符只有 {csv_path}, {model_path}, {out_model_path}, {out_predictions_path}。
quit 是菜单退出，调用其他能力后系统会自动追加 quit。
predict_without_model 必须在全新进程只加载 CSV，不加载或训练模型，再执行预测。
validate 用真实的数据校验或评价入口，load_dataset 要产生可提取的样本计数。
predict_batch 应预测全部样本；输出在 CSV 文件时必须显式给 {out_predictions_path}。
实际教师 CSV 的列与样本数由 calibration_contract 提供，批量预测入口必须兼容该输入。
若预测和评价入口要求的 CSV 列不同，应从源码选择兼容当前教师输入且输出逐行概率的入口，
不能只根据命令名称判断。修订时检查失败动作及错误中的表头，不重复已证实不兼容的入口。
save_model 要在菜单里使用已加载的模型；requires=[load_model]，保存路径 {out_model_path}。
extractors 的 sample_count、probabilities、labels（预测标签，不是真实标签）、errors、invalid_rows：
如果无模型检查用首行预测而批量预测用 CSV，可以额外提供 menu_probabilities 提取菜单的首行概率；
model_errors 只匹配实际的模型不可用消息，不匹配一般数据错误或菜单说明。
regex 是 Python 正则且 group 为提取组；probabilities/labels 可以从输出 CSV 指定 column 读取，
CSV 在 stdout 中时 path=stdout，否则 path={out_predictions_path}。
errors 提取实际的错误消息，要避免匹配菜单帮助文字。sample_count 应覆盖菜单与 CLI 输出。
未能可靠识别的能力写 unsupported，不要猜测菜单编号、参数顺序或输出字段。
regex 的转义只做一次 JSON 转义，例如数字组在解码后的 pattern 中应为单个反斜杠加 d。
优先让 predict_batch 使用完整预测 CLI；模型未加载预测用真实菜单路径并省略 load_model。
训练是选做，缺少 train 不能当成必做缺失。提供的参考模型可能不兼容学生自定格式，
可指定提交中 model 角色的 model_artifact 作为候选。返回完整 AdapterPlan JSON。
"""


def interpret(
    provider: Provider,
    artifacts: list[Artifact],
    capabilities: list[str],
    feedback: list[dict] | None = None,
    calibration_contract: dict | None = None,
) -> AdapterPlan:
    relevant = [
        a
        for a in artifacts
        if a.role in {"source", "build", "model"}
        or a.role == "other"
        and a.text
        and "README" in a.relative_path.upper()
    ]
    candidates = sorted(
        [
            a
            for a in relevant
            if a.role == "source"
            and a.alias.endswith(".c")
            and "main(" in (a.text or "").replace("main (", "main(")
        ],
        key=lambda a: ("argc" in (a.text or ""), len(a.text or "")),
        reverse=True,
    )
    payload = {
        "artifacts": llm_artifacts(relevant),
        "primary_candidates": [
            {"artifact": a.alias, "line_count": len((a.text or "").splitlines())}
            for a in candidates
        ],
        "capabilities": capabilities,
        "calibration_feedback": feedback or [],
        "calibration_contract": calibration_contract or {},
    }
    system = (
        INTERPRET_PROMPT
        + "\ncapabilities 的键必须严格来自以下列表，禁止增加 evaluate 等额外能力："
        + json.dumps(capabilities)
    )
    return provider.complete("interpret", system, payload, AdapterPlan)


def repair_extractors(
    provider: Provider,
    plan: AdapterPlan,
    artifacts: list[Artifact],
    feedback: list[dict],
    contract: dict,
) -> ExtractorRepair:
    """Repair output parsing with a focused context; never change program actions."""
    sources = set(plan.targets[0].sources)
    prints = []
    for artifact in artifacts:
        if artifact.alias not in sources or artifact.text is None:
            continue
        lines = artifact.text.splitlines()
        for n, line in enumerate(lines, 1):
            if any(word in line for word in ("printf(", "puts(", "fprintf(")):
                prints.append(
                    {
                        "artifact": artifact.alias,
                        "lines": [
                            {"n": i, "text": lines[i - 1]}
                            for i in range(n, min(n + 3, len(lines) + 1))
                        ],
                    }
                )
    return provider.complete(
        "repair_extractors",
        "只修复输出提取器，不生成或修改程序操作。反馈来自合法教师输入的真实运行。"
        "sample_count 必须匹配读取和校验的实际有效样本数；不同提示使用同一个捕获组。"
        "probabilities/labels 可以从真实 CSV 表头列读取；菜单首行预测请用 menu_probabilities。"
        "model_errors 只能匹配真实的模型不可用错误，不匹配菜单帮助或一般数据错误。"
        "Python 正则使用多行模式，只做一次 JSON 转义。不能编造输出，无法确定的字段不返回。",
        {
            "calibration_contract": contract,
            "calibration_feedback": feedback,
            "current_extractors": {k: v.model_dump() for k, v in plan.extractors.items()},
            "source_prints": prints[:200],
        },
        ExtractorRepair,
    )
