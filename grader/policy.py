from __future__ import annotations

import re
import string

from grader.domain import AdapterPlan, Artifact
from grader.evidence import verify_citation

PLACEHOLDERS = {"csv_path", "model_path", "out_model_path", "out_predictions_path"}


class PolicyError(ValueError):
    pass


def validate_template(value: str):
    if len(value) > 4096 or "\0" in value or "\n" in value or "\r" in value:
        raise PolicyError("oversized or multiline argument")
    try:
        fields = list(string.Formatter().parse(value))
    except ValueError as exc:
        raise PolicyError("invalid placeholder syntax") from exc
    for _, name, spec, conversion in fields:
        if name is not None and (name not in PLACEHOLDERS or spec or conversion):
            raise PolicyError("placeholder is not permitted")
    if ".." in value.split("/") or "\\" in value or value.startswith("/") or "@" == value[:1]:
        raise PolicyError("untrusted literal path")


def validate_plan(plan: AdapterPlan, artifacts: list[Artifact], capabilities: list[str]):
    by_alias = {a.alias: a for a in artifacts}

    def invalid_citations(citations):
        invalid = []
        for citation in citations:
            if verify_citation(citation, artifacts):
                continue
            artifact = by_alias.get(citation.artifact)
            lines = (artifact.text or "").splitlines() if artifact else []
            start = max(1, citation.start_line - 2)
            end = min(len(lines), citation.end_line + 2, start + 9)
            invalid.append(
                {
                    "citation": citation.model_dump(),
                    "actual_lines": [{"n": n, "text": lines[n - 1]} for n in range(start, end + 1)],
                }
            )
        return invalid

    if not plan.targets:
        raise PolicyError("no build targets")
    if len(plan.targets) > 20 or sum(len(v) for v in plan.capabilities.values()) > 100:
        raise PolicyError("adapter plan quota exceeded")
    for target in plan.targets:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", target.id):
            raise PolicyError("invalid target ID")
        for source in target.sources:
            a = by_alias.get(source)
            if a is None or a.role != "source" or not a.relative_path.endswith(".c"):
                raise PolicyError("build input must be an indexed C source")
        for flag in target.flags:
            if not re.fullmatch(
                r"-O[0-3s]|-g|-pedantic|-W(?:all|extra|error|pedantic|no-[A-Za-z0-9-]+)|-D[A-Za-z_]\w*(?:=[A-Za-z0-9_]+)?|-static",
                flag,
            ):
                raise PolicyError(f"compiler flag rejected: {flag}")
        if any(lib not in {"m"} for lib in target.libs):
            raise PolicyError("library is not permitted")
        invalid = invalid_citations(target.citations)
        if invalid:
            raise PolicyError(f"build target {target.id} has invalid citations: {invalid}")
    if set(plan.capabilities) - set(capabilities):
        raise PolicyError(
            f"unknown capabilities: {sorted(set(plan.capabilities) - set(capabilities))}; "
            f"allowed keys: {capabilities}"
        )
    for capability, actions in plan.capabilities.items():
        for action in actions:
            invalid = invalid_citations(action.citations)
            if invalid:
                raise PolicyError(f"capability {capability} has invalid citations: {invalid}")
            if set(action.requires) - set(plan.capabilities):
                raise PolicyError("missing menu prerequisite")
            if len(action.argv) > 64 or len(action.steps) > 50:
                raise PolicyError("action quota exceeded")
            for value in [*action.argv, *(s.send for s in action.steps)]:
                validate_template(value)
            for step in action.steps:
                if step.expect:
                    validate_regex(step.expect)

    def walk(capability: str, stack: set[str]):
        if capability in stack:
            raise PolicyError("cyclic capability prerequisites")
        for action in plan.capabilities.get(capability, []):
            for requirement in action.requires:
                walk(requirement, stack | {capability})

    for capability in plan.capabilities:
        walk(capability, set())
    for extractor in plan.extractors.values():
        if extractor.kind == "regex":
            if not extractor.pattern:
                raise PolicyError("empty regex extractor")
            validate_regex(extractor.pattern)
            if extractor.group > re.compile(extractor.pattern).groups:
                raise PolicyError("extractor group out of range")
        elif extractor.path not in {"stdout", "{out_predictions_path}"} or not extractor.column:
            raise PolicyError("CSV extractor path/column rejected")
    if plan.model_artifact and (
        plan.model_artifact not in by_alias or by_alias[plan.model_artifact].role != "model"
    ):
        raise PolicyError("model candidate is not an indexed model")


def validate_regex(pattern: str):
    # Prevent common catastrophic patterns. Output is bounded; uncertain regexes are blocked.
    if len(pattern) > 500 or re.search(r"\\[1-9]|\(\?[=!<]|\([^)]*[+*][^)]*\)[+*{]", pattern):
        raise PolicyError("unsafe regex pattern")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise PolicyError("invalid regular expression") from exc
