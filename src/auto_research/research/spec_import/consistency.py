"""Source-grounding checks for imported research-spec candidates.

The importer must never present a value as "explicitly stated" when the value
cannot be found in the cited source text.  These checks are deliberately
conservative: an unsupported explicit value for a scientific field is dropped
(so a grounded Agent value can win), while an unsupported inferred value is
kept only for review.
"""
from __future__ import annotations

import re
from typing import Any

from .provenance import PRIORITY_INFERRED, Candidate, is_scientific_field

# Fields where a wrong explicit value changes the research meaning.
STRICT_PATHS = frozenset({
    "research.evaluation.primary_metric",
    "research.evaluation.optimization_direction",
    "research.evaluation.minimum_improvement",
    "research.evaluation.metrics",
    "research.evaluation.evaluator.kind",
    "research.dataset.name",
    "research.dataset.kind",
    "research.dataset.split",
    "research.baseline.name",
    "research.baseline.kind",
})

_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_RANGE_100_RE = re.compile(r"0\s*[~～\-—–至到]\s*100|百分制|0\s*到\s*100")

_SYNONYMS: dict[tuple[str, str], tuple[str, ...]] = {
    ("research.evaluation.optimization_direction", "maximize"): (
        "maximize", "maximise", "最大化", "越大越好", "↑",
    ),
    ("research.evaluation.optimization_direction", "minimize"): (
        "minimize", "minimise", "最小化", "越低越好", "↓",
    ),
    ("research.evaluation.evaluator.kind", "builtin.rule_router"): (
        "builtin.rule_router", "rule_router", "规则路由", "内置规则",
    ),
    ("research.evaluation.evaluator.kind", "builtin.classification"): (
        "builtin.classification", "classification", "分类器", "分类评估",
    ),
    ("research.evaluation.evaluator.kind", "builtin.evidence_check"): (
        "builtin.evidence_check", "evidence_check", "证据检查",
    ),
    ("research.evaluation.evaluator.kind", "command.custom"): (
        "command.custom", "自定义命令", "自定义评估", "自定义 evaluator",
        "独立确定性 evaluator", "独立 evaluator", "evaluate.py",
    ),
    ("research.dataset.kind", "synthetic"): ("synthetic", "合成"),
    ("research.dataset.kind", "local"): ("local", "本地"),
    ("research.dataset.kind", "public"): ("public", "公开"),
    ("research.dataset.kind", "builtin"): ("builtin", "内置"),
    ("research.baseline.kind", "script"): ("script", "脚本", "实现"),
    ("research.baseline.kind", "command"): ("command", "命令"),
    ("research.baseline.kind", "repo"): ("repo", "仓库"),
    ("research.baseline.kind", "builtin"): ("builtin", "内置"),
    ("research.baseline.kind", "none"): ("none", "无基线", "不设基线"),
}


def _normalize(text: Any) -> str:
    value = str(text or "").lower()
    for char in ("_", "-", "–", "—", "～", "~"):
        value = value.replace(char, " ")
    value = re.sub(r"[^\w\u4e00-\u9fff%.]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _numbers(text: str) -> list[float]:
    out: list[float] = []
    for token in _NUMBER_RE.findall(str(text or "")):
        try:
            out.append(float(token))
        except ValueError:
            continue
    return out


def _number_supported(value: Any, text: str) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return True
    for observed in _numbers(text):
        if abs(observed - number) < 1e-9:
            return True
        # 25% in the source can justify 0.25 in the protocol (and vice versa).
        if abs(observed / 100.0 - number) < 1e-9 or abs(observed - number * 100.0) < 1e-9:
            return True
    return False


def _text_supported(value: Any, text: str) -> bool:
    needle = _normalize(value)
    if not needle:
        return True
    haystack = _normalize(text)
    if needle in haystack:
        return True
    tokens = [token for token in needle.split() if len(token) > 1]
    return bool(tokens) and all(token in haystack for token in tokens)


def _synonym_supported(path: str, value: Any, text: str) -> bool:
    synonyms = _SYNONYMS.get((path, str(value)))
    if not synonyms:
        return False
    haystack = _normalize(text)
    raw = str(text or "")
    for item in synonyms:
        if item in {"↑", "↓"}:
            if item in raw:
                return True
            continue
        normalized = _normalize(item)
        if normalized and normalized in haystack:
            return True
    return False


def _metrics_supported(
    metrics: Any, text: str, trusted_names: set[str] | None = None,
) -> bool:
    if not isinstance(metrics, list) or not metrics:
        return False
    trusted = trusted_names or set()
    for metric in metrics:
        if not isinstance(metric, dict):
            return False
        name = metric.get("name")
        # A composite primary metric is often defined in a separate sentence
        # outside the Markdown table.  Its own grounded evidence is accepted
        # here; the per-table names must still appear in the quoted table.
        trusted_primary = (
            str(metric.get("role")) == "primary" and str(name) in trusted
        )
        if not name or (not _text_supported(name, text) and not trusted_primary):
            return False
        weight = metric.get("weight")
        if weight not in (None, 0, 0.0):
            # The primary metric is the composite itself; its 1.0 weight is
            # a protocol convention, not a number quoted in the document.
            if not (str(metric.get("role")) == "primary" and abs(float(weight) - 1.0) < 1e-9):
                if not _number_supported(weight, text):
                    return False
        rng = metric.get("range")
        if isinstance(rng, list) and len(rng) == 2 and str(metric.get("role")) == "primary":
            try:
                low, high = float(rng[0]), float(rng[1])
            except (TypeError, ValueError):
                return False
            if (low, high) == (0.0, 1.0) and _RANGE_100_RE.search(text):
                return False
            if not (_number_supported(low, text) and _number_supported(high, text)):
                return False
    return True


def _value_supported(
    path: str, value: Any, evidence: str, trusted_names: set[str] | None = None,
) -> bool:
    if value in (None, "", [], {}):
        return True
    if path == "research.evaluation.metrics":
        return _metrics_supported(value, evidence, trusted_names)
    if path == "research.dataset.split" and isinstance(value, dict):
        return all(
            _number_supported(item, evidence)
            for item in value.values()
            if isinstance(item, (int, float)) and not isinstance(item, bool)
        )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _number_supported(value, evidence)
    if path in {key[0] for key in _SYNONYMS} and _synonym_supported(path, value, evidence):
        return True
    return _text_supported(value, evidence)


def evidence_text(candidate: Candidate, doc: dict[str, Any] | None) -> str:
    parts: list[str] = []
    if candidate.source_text:
        parts.append(str(candidate.source_text))
    if doc and candidate.source_line_range:
        lines = str(doc.get("raw") or "").splitlines()
        start, end = candidate.source_line_range
        if start >= 1 and end >= start:
            parts.append("\n".join(lines[start - 1:end]))
    return "\n".join(part for part in parts if part)


def check_candidates(
    candidates: list[Candidate], doc: dict[str, Any] | None, *, strict: bool = True,
) -> tuple[list[Candidate], list[dict[str, Any]]]:
    """Return (kept_candidates, issues).

    * explicit values for scientific fields that cannot be grounded are dropped;
    * inferred values that cannot be grounded stay in the list but are marked
      for review (the scientific gate then blocks confirmation);
    * non-scientific explicit values are downgraded rather than discarded.
    """
    kept: list[Candidate] = []
    issues: list[dict[str, Any]] = []
    trusted_primary_names = {
        str(candidate.value)
        for candidate in candidates
        if candidate.path in {
            "research.optimization.primary_metric",
            "research.evaluation.primary_metric",
        }
        and isinstance(candidate.value, str)
        and candidate.value
        and candidate.source_text
        and _text_supported(candidate.value, candidate.source_text)
    }
    for candidate in candidates:
        if candidate.source_type not in {"EXPLICIT", "STRUCTURED", "INFERRED"}:
            kept.append(candidate)
            continue
        if candidate.path not in STRICT_PATHS:
            kept.append(candidate)
            continue
        evidence = evidence_text(candidate, doc)
        if not evidence.strip():
            if candidate.source_type == "INFERRED":
                candidate.review_required = True
                issues.append({
                    "path": candidate.path, "value": candidate.value,
                    "source_type": candidate.source_type, "method": candidate.method,
                    "reason": "推断值没有 source_text，无法核对原文", "dropped": False,
                })
                kept.append(candidate)
                continue
            if strict and is_scientific_field(candidate.path):
                issues.append({
                    "path": candidate.path, "value": candidate.value,
                    "source_type": candidate.source_type, "method": candidate.method,
                    "reason": "显式值没有 source_text，无法核对原文", "dropped": True,
                })
                continue
            kept.append(candidate)
            continue
        if _value_supported(candidate.path, candidate.value, evidence, trusted_primary_names):
            kept.append(candidate)
            continue
        if candidate.source_type == "INFERRED":
            candidate.review_required = True
            issues.append({
                "path": candidate.path, "value": candidate.value,
                "source_type": candidate.source_type, "method": candidate.method,
                "source_text": evidence[:500],
                "reason": "推断值无法在 source_text 中定位，需人工确认", "dropped": False,
            })
            kept.append(candidate)
            continue
        if strict and is_scientific_field(candidate.path):
            issues.append({
                "path": candidate.path, "value": candidate.value,
                "source_type": candidate.source_type, "method": candidate.method,
                "source_text": evidence[:500],
                "reason": "来源文本不支持该显式值，已从合并候选中移除", "dropped": True,
            })
            continue
        candidate.source_type = "INFERRED"
        candidate.priority = PRIORITY_INFERRED
        candidate.review_required = True
        issues.append({
            "path": candidate.path, "value": candidate.value,
            "source_type": "EXPLICIT", "method": candidate.method,
            "source_text": evidence[:500],
            "reason": "来源文本不支持该值，已降级为推断值", "dropped": False,
        })
        kept.append(candidate)
    # A grounded value wins over an ungrounded inferred duplicate for the same
    # field.  This removes spurious conflicts such as an inferred research_type
    # that appears nowhere in the document.
    grounded_paths = {
        item.path for item in kept
        if item.source_type in {"EXPLICIT", "STRUCTURED", "DERIVED"}
        or (item.source_type == "INFERRED" and not item.review_required)
    }
    kept = [
        item for item in kept
        if not (
            item.source_type == "INFERRED"
            and item.review_required
            and item.path in grounded_paths
        )
    ]
    # Agent-first metrics: a grounded Agent table that contains every metric
    # of the explicit table, with the same weights, is the coherent version
    # (it usually adds the composite primary metric).  Prefer it instead of
    # reporting a permanent conflict with a fragmented table.
    metrics = [item for item in kept if item.path == "research.evaluation.metrics"]
    agent_metrics = next(
        (item for item in metrics if item.source_type == "INFERRED" and not item.review_required),
        None,
    )
    explicit_metrics = next(
        (item for item in metrics if item.source_type in {"EXPLICIT", "STRUCTURED"}),
        None,
    )
    if agent_metrics is not None and explicit_metrics is not None:
        def metric_map(value: Any) -> dict[str, float]:
            return {
                str(metric.get("name")): float(metric.get("weight") or 0.0)
                for metric in (value or [])
                if isinstance(metric, dict) and metric.get("name")
            }

        agent_map = metric_map(agent_metrics.value)
        explicit_map = metric_map(explicit_metrics.value)
        if agent_map and set(explicit_map) <= set(agent_map) and all(
            abs(agent_map[name] - weight) < 1e-9 for name, weight in explicit_map.items()
        ):
            kept = [item for item in kept if item is not explicit_metrics]
            issues.append({
                "path": "research.evaluation.metrics",
                "value": explicit_metrics.value,
                "source_type": explicit_metrics.source_type,
                "method": explicit_metrics.method,
                "source_text": evidence_text(explicit_metrics, doc)[:500],
                "reason": "Agent 指标表包含显式表的全部指标且权重一致，采用 Agent 表",
                "dropped": True,
            })
    return kept, issues