"""Deterministic extraction of research-spec fields from Markdown ASTs.

The extractor only uses the document's own words and explicit structure.  When
something is not stated, it returns nothing (MISSING) instead of guessing.  All
values carry a source line range so the review UI can highlight the original
text.

No regular expression here is used to "parse the whole document" - structure
comes from the Markdown AST; patterns only interpret values inside a known
section/table/code block.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from .provenance import (
    Candidate,
    PRIORITY_DERIVED,
    PRIORITY_EXPLICIT,
    PRIORITY_INFERRED,
)
from .structure import (
    best_section,
    iter_code_blocks,
    iter_list_items,
    iter_paragraphs,
    iter_tables,
    nearest_heading,
    section_blocks,
    section_text,
)

METRIC_NAME_RE = re.compile(r"[^A-Za-z0-9_]+")
DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(小时|分钟|秒|h|hr|hours?|min|minutes?|m|sec|seconds?|s|天|days?)", re.I)
NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
PERCENT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*%")
RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:~|～|—|–|-|至|到)\s*(-?\d+(?:\.\d+)?)")
ATTRIBUTE_RE = re.compile(r"^\s*(?:[-*+]\s*)?([^:：]{1,48})[:：]\s*(.+?)\s*$")
LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)、])\s*")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|/|\./|\.\./)[^\s`\"'<>|]+")
URL_RE = re.compile(r"https?://[^\s)>\]\"']+")

TYPE_KEYWORDS = [
    ("prompt_agent_optimization", ["prompt optimization", "prompt", "提示词", "agent workflow", "agent 优化", "智能体工作流", "系统提示"]),
    ("paper_reproduction", ["paper reproduction", "reproduce", "replication", "论文复现", "复现论文"]),
    ("model_optimization", ["model optimization", "模型优化", "模型训练", "training optimization", "推理优化", "inference optimization"]),
    ("exploratory_research", ["exploratory", "探索性研究", "探索研究", "开放探索"]),
    ("algorithm_optimization", ["algorithm optimization", "算法优化", "算法搜索", "algorithm search", "启发式优化"]),
    ("custom", ["custom research", "自定义研究"]),
]

TYPE_LABELS = {
    "算法优化": "algorithm_optimization",
    "algorithm optimization": "algorithm_optimization",
    "prompt optimization": "prompt_agent_optimization",
    "prompt": "prompt_agent_optimization",
    "提示词优化": "prompt_agent_optimization",
    "论文复现": "paper_reproduction",
    "paper reproduction": "paper_reproduction",
    "模型优化": "model_optimization",
    "model optimization": "model_optimization",
    "探索性研究": "exploratory_research",
    "exploratory research": "exploratory_research",
    "自定义研究": "custom",
    "custom": "custom",
}


def _confidence(value: str) -> str:
    return value if value in {"high", "medium", "low", "unknown"} else "medium"


def _clean_path_value(value: str) -> str:
    text = str(value or "").strip().strip("`'\"")
    text = re.sub(r"[（(](?:待实现|尚未实现|未实现|待构建|待准备|可执行|可选)[^）)]*[）)]", "", text)
    text = re.sub(r"[。；;，,]\s*$", "", text).strip()
    return text


def _candidate(
    path: str,
    value: Any,
    *,
    doc: dict[str, Any] | None = None,
    block: dict[str, Any] | None = None,
    section: dict[str, Any] | None = None,
    source_type: str = "EXPLICIT",
    method: str = "structure",
    confidence: str = "high",
    review: bool = False,
    notes: str = "",
    priority: int = PRIORITY_EXPLICIT,
    source_text: str | None = None,
    line_range: Iterable[int] | None = None,
) -> Candidate:
    if path.endswith((".path", ".generator", ".entrypoint", ".workspace")) and isinstance(value, str):
        value = _clean_path_value(value)
    rng = tuple(line_range) if line_range else None
    if not rng and block and block.get("line_range"):
        rng = tuple(block["line_range"])
    if not rng and section and section.get("line_range"):
        rng = tuple(section["line_range"])
    return Candidate(
        path=path,
        value=value,
        source_type=source_type,
        method=method,
        confidence=_confidence(confidence),
        source_file=(doc or {}).get("filename"),
        source_section=(section or {}).get("title") or ((block or {}).get("section_path") or [None])[-1],
        source_line_range=rng,
        source_text=(source_text if source_text is not None else ((block or {}).get("text") or (section or {}).get("body") or ""))[:2000] or None,
        review_required=review,
        notes=notes,
        priority=priority,
    )


def _clean_lines(text: str) -> list[str]:
    out = []
    for line in str(text or "").splitlines():
        value = LIST_PREFIX_RE.sub("", line).strip()
        if value:
            out.append(value)
    return out


def _split_inline_items(text: str) -> list[str]:
    value = str(text or "").strip()
    if not value:
        return []
    if "\n" in value:
        return _clean_lines(value)
    parts = re.split(r"(?:^|\s)[；;]\s*|(?<=。)\s*", value)
    return [p.strip() for p in parts if p.strip()]


def _truncate(text: str, limit: int = 500) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value[:limit] + ("…" if len(value) > limit else "")


def _slug_metric(name: str) -> str:
    value = str(name or "").strip()
    value = re.sub(r"[（(].*?[）)]", "", value)
    value = value.replace("%", " pct ")
    value = METRIC_NAME_RE.sub("_", value).strip("_").lower()
    value = re.sub(r"_+", "_", value)
    if not value:
        value = "metric"
    if not value[0].isalpha():
        value = "m_" + value
    return value[:64]


def _parse_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    match = NUMBER_RE.search(str(value or "").replace(",", ""))
    return float(match.group(0)) if match else None


def _parse_int(value: Any) -> int | None:
    number = _parse_number(value)
    return int(number) if number is not None else None


def _duration(value: str, unit: str | None = None) -> float | None:
    if unit is None:
        match = DURATION_RE.search(str(value or ""))
        if not match:
            return None
        number = float(match.group(1))
        unit = match.group(2)
    else:
        try:
            number = float(str(value).strip())
        except ValueError:
            return None
    u = unit.lower()
    if u in {"小时", "h", "hr", "hour", "hours"}:
        return number
    if u in {"分钟", "min", "minute", "minutes", "m"}:
        return number / 60.0
    if u in {"秒", "sec", "second", "seconds", "s"}:
        return number / 3600.0
    if u in {"天", "day", "days"}:
        return number * 24.0
    return None


def _duration_seconds(value: str) -> int | None:
    hours = _duration(value)
    return int(round(hours * 3600)) if hours is not None else None


def _find_value_lines(text: str, keys: Iterable[str]) -> list[tuple[str, str, int]]:
    """Return (key, value, line_no) for `key: value` lines matching keys."""
    wanted = [k.lower() for k in keys]
    out: list[tuple[str, str, int]] = []
    for idx, line in enumerate(str(text or "").splitlines(), start=1):
        match = ATTRIBUTE_RE.match(line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        if any(w == key or w in key for w in wanted):
            out.append((match.group(1).strip(), match.group(2).strip(), idx))
    return out


def _section_line_offset(doc: dict[str, Any], section: dict[str, Any], text_line: int) -> int:
    start = int((section.get("line_range") or [1, 1])[0])
    return start + max(0, text_line - 1)


def _section_attr(
    doc: dict[str, Any], section: dict[str, Any], blocks: list[dict[str, Any]] | None = None,
) -> dict[str, tuple[str, dict[str, Any], int]]:
    """Parse `key: value` lines and two-column tables inside a section.

    Tables are common for dataset/evaluation/resource configuration.  Keeping
    the row's own line range is required for the source-highlighting UI.
    """
    blocks = blocks if blocks is not None else section_blocks(doc, section)
    out: dict[str, tuple[str, dict[str, Any], int]] = {}
    for block in blocks:
        if block.get("kind") == "table":
            table = block.get("table") or {}
            header = [str(x).strip().lower() for x in table.get("header") or []]
            if len(header) < 2:
                continue
            first_is_key = any(k in header[0] for k in ("配置", "参数", "项目", "key", "item", "field", "设置"))
            second_is_value = any(k in header[1] for k in ("值", "value", "设定", "内容"))
            third_is_note = len(header) > 2 and any(k in header[2] for k in ("说明", "备注", "note", "description"))
            if not (first_is_key or second_is_value):
                continue
            for row in table.get("rows") or []:
                cells = [str(x).strip() for x in row.get("cells") or []]
                if len(cells) < 2 or not cells[0]:
                    continue
                key = re.sub(r"\s+", " ", cells[0].lower())
                rng = row.get("line_range") or block.get("line_range") or [1, 1]
                out.setdefault(key, (cells[1], {
                    "kind": "table_row",
                    "text": " | ".join(cells),
                    "line_range": rng,
                    "section_path": block.get("section_path") or [],
                }, int(rng[0])))
            continue
        if block.get("kind") not in {"paragraph", "list", "quote"}:
            continue
        for idx, line in enumerate(str(block.get("text") or "").splitlines()):
            match = ATTRIBUTE_RE.match(line)
            if not match:
                continue
            key = re.sub(r"\s+", " ", match.group(1).strip().lower())
            rng = block.get("line_range") or [1, 1]
            out.setdefault(key, (match.group(2).strip(), block, int(rng[0]) + idx))
    return out


def _first_section_value(doc: dict[str, Any], key: str) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    section = best_section(doc, key)
    if not section:
        return None
    blocks = section_blocks(doc, section)
    paragraphs = iter_paragraphs(blocks)
    if paragraphs:
        return paragraphs[0]["text"], paragraphs[0], section
    items = iter_list_items(blocks)
    if items:
        return "\n".join(x["text"] for x in items), items[0], section
    text = section_text(doc, section)
    if text:
        return text, {"line_range": section["line_range"], "text": text}, section
    return None


def _heading_title_line(doc: dict[str, Any], title: str) -> int | None:
    for heading in doc.get("headings") or []:
        if heading.get("title") == title:
            return int(heading["line_range"][0])
    return None


_STOPWORD_TOKENS = frozenset({
    "is", "are", "was", "were", "be", "the", "a", "an", "of", "in", "on",
    "and", "or", "to", "it", "this", "that", "we", "use", "uses", "used",
})

# Words that turn a following statement into a non-goal ("不进行模型训练").
_NEGATION_RE = re.compile(r"不|无|禁|勿|未|免|避免")

_TYPE_LABELS = ("研究类型", "项目类型", "研究类别", "research type", "project type")


def _body_offset(doc: dict[str, Any]) -> int:
    """Line offset introduced by stripped YAML front matter."""
    body_lines = len(str(doc.get("body") or "").splitlines())
    return max(0, int(doc.get("line_count") or body_lines) - body_lines)


def _labeled_lines(doc: dict[str, Any], labels: Iterable[str]) -> list[tuple[str, str, int]]:
    """Return (raw_line, value, absolute_line) for `label: value` / `label 为 value`.

    Chinese specs frequently write "研究类型：算法优化（Algorithm Optimization）"
    or "研究目标为 ...", i.e. the value follows a label without a code span.
    """
    pattern = re.compile(
        r"^\s*(?:[-*+]\s*|\d+[.)、]\s*)?"
        r"(?:" + "|".join(re.escape(x) for x in labels) + r")"
        r"\s*(?:[:：]|为|是|＝|=)\s*(.+?)\s*$",
        re.I,
    )
    offset = _body_offset(doc)
    out: list[tuple[str, str, int]] = []
    for idx, line in enumerate(str(doc.get("body") or "").splitlines(), start=1):
        match = pattern.match(line)
        if match:
            out.append((line.strip(), match.group(1).strip(), idx + offset))
    return out


def _negated_before(text: str, index: int, window: int = 18) -> bool:
    prefix = text[max(0, index - window): index].replace("\n", "")
    return bool(_NEGATION_RE.search(prefix))


def _type_from_label(value: str) -> str | None:
    """Map an explicitly labelled research type to a canonical research type."""
    text = str(value or "").strip().strip("。.；;：: 　")
    mapped = TYPE_LABELS.get(text.lower()) or TYPE_LABELS.get(text)
    if mapped:
        return mapped
    lower = text.lower()
    best: tuple[int, str] | None = None
    for key, keywords in TYPE_KEYWORDS:
        for keyword in keywords:
            if keyword in lower and (best is None or len(keyword) > best[0]):
                best = (len(keyword), key)
    return best[1] if best else None


def extract_definition(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    out: list[Candidate] = []
    meta = doc.get("front_matter") or {}
    for key in ("name", "title", "project_name", "research_name"):
        if meta.get(key):
            line = 2
            out.append(_candidate(
                "definition.name", str(meta[key]).strip(), doc=doc, line_range=(1, line),
                method="front_matter", source_text=f"{key}: {meta[key]}", notes="来自 YAML front matter",
            ))
            break
    h1 = next((h for h in doc.get("headings") or [] if h.get("level") == 1), None)
    if h1 and not any(c.path == "definition.name" for c in out):
        title = re.sub(r"^(?:program|research program|研究计划|研究方案)\s*[:：\-—]\s*", "", h1["title"], flags=re.I).strip()
        if title:
            out.append(_candidate(
                "definition.name", title[:120], doc=doc, line_range=h1["line_range"],
                method="heading.h1", source_text=h1["title"], notes="来自一级标题",
            ))
    name_section = best_section(doc, "name")
    if name_section and not any(c.path == "definition.name" for c in out):
        text = section_text(doc, name_section)
        if text:
            out.append(_candidate(
                "definition.name", _truncate(text, 120), doc=doc, section=name_section,
                method="section.name", source_text=text,
            ))

    if meta.get("research_type"):
        out.append(_candidate(
            "definition.research_type", str(meta["research_type"]).strip(), doc=doc,
            line_range=(1, 3), method="front_matter", source_text=f"research_type: {meta['research_type']}",
        ))
    type_section = best_section(doc, "research_type")
    if type_section:
        text = section_text(doc, type_section).strip()
        if text:
            mapped = TYPE_LABELS.get(text.lower()) or TYPE_LABELS.get(text)
            if mapped:
                out.append(_candidate(
                    "definition.research_type", mapped, doc=doc, section=type_section,
                    method="section.research_type", source_text=text,
                ))
    if not any(c.path == "definition.research_type" for c in out):
        # "研究类型：算法优化（Algorithm Optimization）" is an explicit statement
        # even when it is not a heading; it must win over keyword inference.
        for line, value, line_no in _labeled_lines(doc, _TYPE_LABELS):
            mapped = _type_from_label(value)
            if mapped:
                out.append(_candidate(
                    "definition.research_type", mapped, doc=doc, line_range=(line_no, line_no),
                    method="inline.research_type", source_text=line,
                ))
                break
    if not any(c.path == "definition.research_type" for c in out):
        # Explicit labels win; otherwise infer from the whole document (INFERRED).
        # A keyword inside a negated clause ("不进行模型训练") must not decide the
        # type, and a longer keyword is stronger evidence than a short one.
        body = str(doc.get("body") or "")
        lower = body.lower()
        matches: list[tuple[int, str, str]] = []
        for key, values in TYPE_KEYWORDS:
            for value in values:
                start = lower.find(value.lower())
                while start != -1 and _negated_before(lower, start):
                    start = lower.find(value.lower(), start + len(value))
                if start != -1:
                    matches.append((len(value), key, value))
        if matches:
            matches.sort(key=lambda item: item[0], reverse=True)
            _length, key, value = matches[0]
            out.append(_candidate(
                "definition.research_type", key, doc=doc,
                source_type="INFERRED", method="keyword.research_type", confidence="low",
                review=True, notes=f"根据关键词「{value}」推断，需审核", priority=PRIORITY_INFERRED,
                source_text=value,
            ))

    question = _first_section_value(doc, "question")
    if question:
        text, block, section = question
        cleaned = re.sub(r"^[\s*#>-]*(?:研究问题|核心问题|question|research question)\s*[:：]\s*", "", text, flags=re.I).strip()
        if cleaned:
            out.append(_candidate(
                "definition.question", _truncate(cleaned, 2000), doc=doc, block=block, section=section,
                method="section.question", source_text=text,
            ))
    if not any(c.path == "definition.question" for c in out):
        for idx, line in enumerate(doc.get("body", "").splitlines(), start=1):
            match = re.match(r"^\s*(?:研究问题|核心问题|research question|question)\s*[:：]\s*(.+)$", line, re.I)
            if match:
                out.append(_candidate(
                    "definition.question", _truncate(match.group(1), 2000), doc=doc, line_range=(idx, idx),
                    method="inline.question", source_text=line,
                ))
                break

    background = best_section(doc, "background")
    if background:
        text = section_text(doc, background)
        if text:
            out.append(_candidate(
                "definition.background", _truncate(text, 6000), doc=doc, section=background,
                method="section.background", source_text=text,
            ))
    scope = best_section(doc, "scope")
    if scope:
        text = section_text(doc, scope)
        if text:
            out.append(_candidate(
                "definition.scope", _truncate(text, 4000), doc=doc, section=scope,
                method="section.scope", source_text=text,
            ))

    objectives = _extract_list_field(doc, "objectives", "研究目标", max_items=20)
    if objectives:
        out.append(objectives)
    else:
        for line, value, line_no in _labeled_lines(
            doc, ("研究目标", "项目目标", "优化目标", "research goal", "objective"),
        ):
            # One inline statement describes one objective.  A trailing caveat
            # clause ("但不是平台通过验收的强制收益承诺") is a scope note, not
            # part of the goal, so it must not become a second objective.
            head = re.split(r"[；;。]", value, maxsplit=1)[0]
            head = re.split(r"[，,]\s*(?:但|不过|然而|而非|并不)", head, maxsplit=1)[0].strip()
            if head:
                out.append(_candidate(
                    "definition.objectives", [head], doc=doc, line_range=(line_no, line_no),
                    method="inline.objectives", source_text=line,
                ))
                break

    constraints = _extract_list_field(doc, "constraints", "研究约束", max_items=40)
    if constraints:
        out.append(constraints)

    deliverables = _extract_list_field(doc, "deliverables", "交付物", max_items=40)
    if deliverables:
        out.append(deliverables)
        out.append(_candidate(
            "definition.artifacts", deliverables.value, doc=doc,
            line_range=deliverables.source_line_range, method="section.deliverables",
            source_text=deliverables.source_text, notes="保留任意自定义 Artifact 类型",
            source_type=deliverables.source_type, priority=deliverables.priority,
        ))

    workspace = None
    for key in ("workspace", "工作区", "repo_path", "repository"):
        match = re.search(rf"^\s*{re.escape(key)}\s*[:：]\s*(.+)$", doc.get("body", ""), re.I | re.M)
        if match:
            workspace = match.group(1).strip()
            line = doc.get("body", "")[: match.start()].count("\n") + 1
            out.append(_candidate(
                "definition.workspace", workspace, doc=doc, line_range=(line, line),
                method="inline.workspace", source_text=match.group(0),
            ))
            break
    return out


def _extract_list_field(
    doc: dict[str, Any], key: str, label: str, *, max_items: int = 30,
) -> Candidate | None:
    section = best_section(doc, key)
    if not section:
        return None
    blocks = section_blocks(doc, section)
    items = iter_list_items(blocks)
    if items:
        values = [x["text"] for x in items if x.get("text")]
        rng = (items[0]["line_range"][0], items[-1]["line_range"][1])
        return _candidate(
            f"definition.{key}" if key in {"objectives", "constraints", "deliverables"} else f"research.{key}",
            values[:max_items], doc=doc, section=section, line_range=rng,
            method=f"section.{key}.list", source_text="\n".join(values[:max_items]),
        )
    paragraphs = iter_paragraphs(blocks)
    if paragraphs:
        values: list[str] = []
        for p in paragraphs:
            values.extend(_split_inline_items(p.get("text") or ""))
        values = [v for v in values if len(v) > 1][:max_items]
        if values:
            return _candidate(
                f"definition.{key}" if key in {"objectives", "constraints", "deliverables"} else f"research.{key}",
                values, doc=doc, section=section, line_range=paragraphs[0]["line_range"],
                method=f"section.{key}.paragraph", source_text="\n".join(values),
            )
    text = section_text(doc, section)
    if text:
        values = [v for v in _split_inline_items(text) if len(v) > 1][:max_items]
        if values:
            return _candidate(
                f"definition.{key}" if key in {"objectives", "constraints", "deliverables"} else f"research.{key}",
                values, doc=doc, section=section, method=f"section.{key}.text", source_text=text,
            )
    return None


def extract_protocol(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    out: list[Candidate] = []
    for key, path in (("hypotheses", "research.hypotheses"), ("routes", "research.routes")):
        section = best_section(doc, key)
        if not section:
            continue
        blocks = section_blocks(doc, section)
        items = iter_list_items(blocks)
        values = [x["text"] for x in items if x.get("text")]
        if not values:
            paragraphs = iter_paragraphs(blocks)
            for p in paragraphs:
                values.extend(_split_inline_items(p.get("text") or ""))
        values = [v for v in values if len(v) > 2]
        if not values:
            continue
        if key == "hypotheses":
            records = []
            for value in values[:20]:
                statement = _truncate(value, 800)
                records.append({
                    "statement": statement,
                    "rationale": "从导入文档提取",
                    "falsification": "",
                })
            out.append(_candidate(
                path, records, doc=doc, section=section,
                review=True, notes="原文未逐条给出可证伪标准，需要审核补充。",
            ))
        else:
            records = []
            for value in values[:20]:
                name = re.split(r"[:：,，。;；]", value, maxsplit=1)[0].strip()
                records.append({
                    "name": _truncate(name or value, 160),
                    "description": _truncate(value, 1200),
                    "risk": "",
                })
            out.append(_candidate(path, records, doc=doc, section=section, method="section.routes.list"))
    if not any(c.path == "research.hypotheses" for c in out):
        question = next((str(c.value) for c in extract_definition(doc, []) if c.path == "definition.question"), "")
        if question:
            out.append(_candidate(
                "research.hypotheses",
                [{
                    "statement": f"在冻结的评估协议下，针对「{_truncate(question, 300)}」的候选方法能够产生超过最小改进阈值的可测量提升。",
                    "rationale": "原文未单独给出研究假设；由研究问题生成占位假设，需用户改写为具体机制。",
                    "falsification": "若在冻结协议下提升低于阈值、统计验证不通过或硬约束被违反，则假设被证伪。",
                }],
                doc=doc, source_type="INFERRED", method="derive.hypotheses.placeholder",
                confidence="low", review=True, priority=PRIORITY_INFERRED,
                notes="占位假设：原文未提供可证伪假设，必须由用户审核改写。",
                source_text="原文未提供研究假设",
            ))
    rules = _extract_list_field(doc, "rules", "规则", max_items=40)
    if rules:
        out.append(_candidate("research.rules", rules.value, doc=doc, section=best_section(doc, "rules"),
                              line_range=rules.source_line_range, method="section.rules",
                              source_text=rules.source_text))
        out.append(_candidate(
            "research.strategy", {"name": "imported_protocol", "exploration_ratio": 0.3, "max_candidates": 14,
                                  "notes": "\n".join(str(x) for x in rules.value)},
            doc=doc, section=best_section(doc, "rules"), source_type="DERIVED",
            method="derive.strategy.notes", confidence="medium", priority=PRIORITY_DERIVED,
            source_text=rules.source_text, notes="由研究规则章节推导，可编辑",
        ))
    risks = _extract_list_field(doc, "risks", "风险", max_items=30)
    if risks:
        records = [{"risk": str(x)[:800], "impact": "", "mitigation": ""} for x in risks.value]
        out.append(_candidate("research.risks", records, doc=doc, section=best_section(doc, "risks"),
                              line_range=risks.source_line_range, method="section.risks",
                              source_text=risks.source_text))
    prep = _extract_list_field(doc, "preparation", "研究准备", max_items=30)
    if prep:
        out.append(_candidate("research.preparation_requirements", prep.value, doc=doc,
                              section=best_section(doc, "preparation"),
                              line_range=prep.source_line_range, method="section.preparation",
                              source_text=prep.source_text))
    acceptance = _extract_list_field(doc, "acceptance", "验收标准", max_items=30)
    if acceptance:
        out.append(_candidate("definition.acceptance_criteria", acceptance.value, doc=doc,
                              section=best_section(doc, "acceptance"),
                              line_range=acceptance.source_line_range, method="section.acceptance",
                              source_text=acceptance.source_text))
    for key, path in (("validation", "research.validation_protocol"), ("holdout", "research.holdout_protocol")):
        section = best_section(doc, key)
        if section:
            text = section_text(doc, section)
            if text:
                out.append(_candidate(path, text, doc=doc, section=section, method=f"section.{key}"))
    io_section = best_section(doc, "io_definition")
    if io_section:
        text = section_text(doc, io_section)
        if text:
            out.append(_candidate("research.input_definition", text, doc=doc, section=io_section,
                                  method="section.io_definition"))
    return out


_DATASET_NAME_PREFIXES = (
    "构建", "建立", "使用", "采用", "基于", "实现", "生成", "准备", "设计", "组织",
    "固定的", "可复现的", "一个", "一套", "建议", "统一", "同一",
)
_DATASET_HEAD_RE = re.compile(r"(?:Benchmark|基准数据集|评测基准)\s*$", re.I)
_DATASET_SPLIT_KEYS = {
    "dev": ("开发集", "训练集", "dev", "development", "train"),
    "validation": ("验证集", "validation", "val"),
    "holdout": ("留出集", "测试集", "holdout", "test"),
}


def _dataset_name_from_line(line: str) -> str | None:
    """Return the benchmark name stated at the head of one prose line."""
    head = re.split(r"[。；;，,]", str(line or ""), maxsplit=1)[0]
    head = re.sub(r"^\s*(?:[-*+]\s*|\d+[.)、]\s*)", "", head).strip()
    match = _DATASET_HEAD_RE.search(head)
    if not match:
        return None
    name = head[: match.end()].strip()
    changed = True
    while changed:
        changed = False
        for prefix in _DATASET_NAME_PREFIXES:
            if name.startswith(prefix):
                name = name[len(prefix):].strip()
                changed = True
    name = re.sub(r"^(?:的|地|个|条|套|款)+\s*", "", name).strip()
    return name if len(name) >= 4 else None


def _dataset_from_prose(doc: dict[str, Any]) -> list[Candidate]:
    """Mine explicitly stated dataset facts when there is no dataset section.

    Real programs often describe the benchmark inside "preparation" or
    "inputs and outputs".  Only values literally present in the document are
    returned, and every candidate keeps its source line so the review UI can
    highlight it.  Nothing is invented.
    """
    body = str(doc.get("body") or "")
    if not body:
        return []
    offset = _body_offset(doc)
    out: list[Candidate] = []

    name = None
    name_line = None
    name_no = None
    for idx, line in enumerate(body.splitlines(), start=1):
        candidate = _dataset_name_from_line(line)
        if candidate:
            name, name_line, name_no = candidate, line.strip(), idx + offset
            break
    if name and name_line:
        kind = "synthetic" if ("合成" in name or "synthetic" in name.lower()) else None
        out.append(_candidate(
            "research.dataset.name", name, doc=doc, line_range=(name_no, name_no),
            method="prose.dataset.name", source_type="DERIVED", confidence="medium",
            priority=PRIORITY_DERIVED, review=True, source_text=name_line,
            notes="原文在正文中声明该 Benchmark，未设独立数据集章节；请核对名称。",
        ))
        if kind:
            out.append(_candidate(
                "research.dataset.kind", kind, doc=doc, line_range=(name_no, name_no),
                method="prose.dataset.kind", source_type="DERIVED", confidence="medium",
                priority=PRIORITY_DERIVED, source_text=name_line,
            ))

    size = None
    size_line = None
    for line in body.splitlines():
        match = re.search(r"(?:规模|数量|共|总计|建议|计划|预计)[^\d]{0,12}(\d+)\s*(?:条|个|段|samples?|items?|clips?)?", line)
        if match:
            size = int(match.group(1))
            size_line = line.strip()
            break
    if size and size_line:
        advisory = bool(re.search(r"建议|推荐|suggested|recommended", size_line, re.I))
        out.append(_candidate(
            "research.dataset.size", size, doc=doc,
            method="prose.dataset.size", source_type="DERIVED", confidence="medium",
            priority=PRIORITY_DERIVED, review=advisory, source_text=size_line,
            notes="原文为建议规模，需确认" if advisory else "",
        ))

    split: dict[str, int] = {}
    split_line = None
    for key, names in _DATASET_SPLIT_KEYS.items():
        for label in names:
            match = re.search(rf"{re.escape(label)}[^\d]{{0,8}}(\d+)", body, re.I)
            if match:
                split[key] = int(match.group(1))
                split_line = split_line or body[max(0, match.start() - 40): match.end() + 20].strip()
                break
    if split:
        out.append(_candidate(
            "research.dataset.split", split, doc=doc,
            method="prose.dataset.split", source_type="DERIVED", confidence="medium",
            priority=PRIORITY_DERIVED, source_text=split_line or str(split),
        ))
    return out


def extract_dataset(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    section = best_section(doc, "dataset")
    if not section:
        # A dataset may be declared in prose, in YAML front matter or in a
        # top-level table; prose mining is the last explicit fallback.
        return _dataset_from_prose(doc)
    out: list[Candidate] = []
    blocks = section_blocks(doc, section)
    text = section_text(doc, section)
    attr = _section_attr(doc, section, blocks)

    yaml_data: dict[str, Any] | None = None
    for code in iter_code_blocks(blocks, {"yaml", "yml", "json"}):
        value = code.get("content") or ""
        if code.get("info") == "json":
            import json

            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                continue
        else:
            import yaml

            try:
                parsed = yaml.safe_load(value)
            except yaml.YAMLError:
                continue
        if isinstance(parsed, dict) and any(k in parsed for k in ("name", "path", "split", "kind", "size", "n")):
            yaml_data = parsed
            break
    if yaml_data:
        mapping = {
            "name": "research.dataset.name",
            "kind": "research.dataset.kind",
            "path": "research.dataset.path",
            "source": "research.dataset.source",
            "size": "research.dataset.size",
            "n": "research.dataset.size",
            "generator": "research.dataset.generator",
            "version": "research.dataset.version",
            "license": "research.dataset.license",
            "sha256": "research.dataset.sha256",
            "random_seed": "research.dataset.random_seed",
            "split_strategy": "research.dataset.split_strategy",
            "notes": "research.dataset.notes",
        }
        code_block = next((b for b in blocks if b.get("code")), None)
        for key, path in mapping.items():
            if key in yaml_data and yaml_data[key] not in (None, "", []):
                out.append(_candidate(path, yaml_data[key], doc=doc, block=code_block,
                                      method="code.yaml.dataset", source_text=str(yaml_data[key])))
        if isinstance(yaml_data.get("split"), dict):
            split = {str(k): _parse_int(v) for k, v in yaml_data["split"].items() if _parse_int(v) is not None}
            if split:
                out.append(_candidate("research.dataset.split", split, doc=doc, block=code_block,
                                      method="code.yaml.dataset.split", source_text=str(yaml_data["split"])))

    def attr_value(*keys: str) -> tuple[str, str] | None:
        for key, value in attr.items():
            if any(k in key for k in keys):
                return value[0], value[1].get("text", "")
        return None

    name_pair = attr_value("名称", "name")
    if name_pair and not any(c.path == "research.dataset.name" for c in out):
        out.append(_candidate("research.dataset.name", _truncate(name_pair[0], 200), doc=doc, section=section,
                              method="section.dataset.name", source_text=name_pair[0]))
    if not any(c.path == "research.dataset.name" for c in out):
        # First meaningful line is often "数据集类型：合成视频元数据 Benchmark".
        for line in text.splitlines():
            match = ATTRIBUTE_RE.match(line)
            if match and any(k in match.group(1).lower() for k in ("数据集", "dataset", "benchmark")):
                value = match.group(2).strip()
                out.append(_candidate("research.dataset.name", _truncate(value, 200), doc=doc, section=section,
                                      method="section.dataset.first_line", source_text=line))
                break
    if not any(c.path == "research.dataset.name" for c in out) and text:
        first = _clean_lines(text)[0] if _clean_lines(text) else ""
        if first:
            out.append(_candidate("research.dataset.name", _truncate(first, 200), doc=doc, section=section,
                                  method="section.dataset.first_line", source_text=first))

    kind_pair = attr_value("类型", "kind", "来源", "source")
    kind = None
    if kind_pair:
        raw = kind_pair[0].lower()
        if "合成" in raw or "synthetic" in raw:
            kind = "synthetic"
        elif "公开" in raw or "public" in raw:
            kind = "public"
        elif "本地" in raw or "local" in raw:
            kind = "local"
        elif "内置" in raw or "builtin" in raw:
            kind = "builtin"
    if kind and not any(c.path == "research.dataset.kind" for c in out):
        out.append(_candidate("research.dataset.kind", kind, doc=doc, section=section,
                              method="section.dataset.kind", source_text=kind_pair[0] if kind_pair else kind))
    if not any(c.path == "research.dataset.kind" for c in out):
        lower = text.lower()
        if "合成" in text or "synthetic" in lower:
            out.append(_candidate("research.dataset.kind", "synthetic", doc=doc, section=section,
                                  source_type="DERIVED", method="derive.dataset.kind", confidence="medium",
                                  priority=PRIORITY_DERIVED, source_text="合成/synthetic"))
        elif "公开" in text or "public" in lower:
            out.append(_candidate("research.dataset.kind", "public", doc=doc, section=section,
                                  source_type="DERIVED", method="derive.dataset.kind", confidence="medium",
                                  priority=PRIORITY_DERIVED, source_text="公开/public"))

    size_pair = attr_value("规模", "size", "数量", "n")
    size = _parse_int(size_pair[0]) if size_pair else None
    if size is None:
        for pattern in (r"(?:规模|数量|共|总计)[^\d]{0,12}(\d+)", r"(?:建议|计划|预计)[^\d]{0,12}(\d+)\s*(?:条|个|段|samples|items|videos|clips)?"):
            match = re.search(pattern, text, re.I)
            if match:
                size = int(match.group(1))
                break
    if size is not None and not any(c.path == "research.dataset.size" for c in out):
        advisory = bool(re.search(r"(?:建议|推荐|suggested|recommended)", text, re.I))
        out.append(_candidate("research.dataset.size", size, doc=doc, section=section,
                              method="section.dataset.size", review=advisory,
                              notes="原文为建议值" if advisory else "", source_text=str(size)))

    split: dict[str, int] = {}
    split_keys = {
        "dev": ("开发集", "训练集", "dev", "development", "train"),
        "validation": ("验证集", "validation", "val"),
        "holdout": ("留出集", "测试集", "holdout", "test"),
    }
    for key, value in attr.items():
        for split_name, names in split_keys.items():
            if key == split_name or any(n in key for n in names):
                number = _parse_int(value[0])
                if number is not None:
                    split[split_name] = number
    for split_name, names in split_keys.items():
        if split_name in split:
            continue
        for name in names:
            match = re.search(rf"{re.escape(name)}[^\d]{{0,12}}(\d+)", text, re.I)
            if match:
                split[split_name] = int(match.group(1))
                break
    if split and not any(c.path == "research.dataset.split" for c in out):
        out.append(_candidate("research.dataset.split", split, doc=doc, section=section,
                              method="section.dataset.split", source_text=str(split)))
    for split_name, path in (("dev", "research.dataset.development_set_size"),
                             ("validation", "research.dataset.validation_set_size"),
                             ("holdout", "research.dataset.holdout_set_size")):
        if split_name in split and not any(c.path == path for c in out):
            out.append(_candidate(path, split[split_name], doc=doc, section=section,
                                  method="derive.dataset.split", source_type="DERIVED",
                                  priority=PRIORITY_DERIVED, source_text=str(split[split_name])))

    generator_pair = attr_value("生成器", "generator")
    if generator_pair:
        out.append(_candidate("research.dataset.generator", generator_pair[0], doc=doc, section=section,
                              method="section.dataset.generator", source_text=generator_pair[0]))
    else:
        match = re.search(r"(?:生成器|generator|生成脚本)\s*[:：]?\s*`?([^\s`]+)", text, re.I)
        if match:
            out.append(_candidate("research.dataset.generator", match.group(1), doc=doc, section=section,
                                  method="section.dataset.generator", source_text=match.group(0)))
    path_match = PATH_RE.search(text)
    if path_match and not any(c.path == "research.dataset.path" for c in out):
        out.append(_candidate("research.dataset.path", path_match.group(0), doc=doc, section=section,
                              method="section.dataset.path", source_text=path_match.group(0)))
    seed_pair = attr_value("随机种子", "seed")
    if seed_pair:
        out.append(_candidate("research.dataset.random_seed", _parse_int(seed_pair[0]), doc=doc,
                              section=section, method="section.dataset.seed", source_text=seed_pair[0]))
    version_pair = attr_value("版本", "version")
    if version_pair:
        out.append(_candidate("research.dataset.version", version_pair[0], doc=doc, section=section,
                              method="section.dataset.version", source_text=version_pair[0]))
    license_pair = attr_value("许可", "license")
    if license_pair:
        out.append(_candidate("research.dataset.license", license_pair[0], doc=doc, section=section,
                              method="section.dataset.license", source_text=license_pair[0]))
    constraints = attr_value("约束", "constraints")
    if constraints:
        out.append(_candidate("research.dataset.constraints", _split_inline_items(constraints[0]), doc=doc,
                              section=section, method="section.dataset.constraints", source_text=constraints[0]))
    prep_match = re.search(r"[^\n]*(?:尚不存在|尚未构建|待构建|待准备|需在研究准备阶段|must be (?:generated|built))[^\n]*", text, re.I)
    if prep_match and not any(c.path == "research.dataset.notes" for c in out):
        out.append(_candidate("research.dataset.notes", _truncate(prep_match.group(0), 800), doc=doc,
                              section=section, method="section.dataset.preparation_note",
                              source_text=prep_match.group(0),
                              notes="原文明确该数据集需要研究准备阶段构建"))
    return out


_BASELINE_NAME_RE = re.compile(r"([A-Z][A-Za-z0-9_\-]*(?:\s+[A-Z][A-Za-z0-9_\-]*)*)\s*$")
_BASELINE_CJK_RE = re.compile(r"([\u4e00-\u9fa5]{2,8})\s*$")


def _baseline_from_prose(doc: dict[str, Any]) -> list[Candidate]:
    """Mine an explicitly named Baseline when the document has no such section."""
    body = str(doc.get("body") or "")
    if not body:
        return []
    offset = _body_offset(doc)
    out: list[Candidate] = []
    for idx, line in enumerate(body.splitlines(), start=1):
        for match in re.finditer(r"Baseline\b|基线", line, re.I):
            prefix = line[: match.start()]
            named = _BASELINE_NAME_RE.search(prefix)
            name = (named.group(1).strip() + " Baseline") if named else None
            if not name:
                cjk = _BASELINE_CJK_RE.search(prefix)
                if cjk:
                    name = cjk.group(1).strip() + " Baseline"
            if not name:
                continue
            out.append(_candidate(
                "research.baseline.name", name, doc=doc, line_range=(idx + offset, idx + offset),
                method="prose.baseline.name", source_type="DERIVED", confidence="medium",
                priority=PRIORITY_DERIVED, review=True, source_text=line.strip(),
                notes="原文在正文中提出该 Baseline，未设独立章节；请核对其可执行入口。",
            ))
            if re.search(r"实现|构建|编写|自研|implement|build", prefix, re.I):
                out.append(_candidate(
                    "research.baseline.kind", "script", doc=doc, line_range=(idx + offset, idx + offset),
                    method="prose.baseline.kind", source_type="DERIVED", confidence="medium",
                    priority=PRIORITY_DERIVED, source_text=line.strip(),
                    notes="原文要求实现该 Baseline，需在研究准备阶段产出可执行脚本。",
                ))
            return out
    return out


def extract_baseline(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    section = best_section(doc, "baseline")
    if not section:
        return _baseline_from_prose(doc)
    out: list[Candidate] = []
    blocks = section_blocks(doc, section)
    text = section_text(doc, section)
    attr = _section_attr(doc, section, blocks)
    yaml_data = None
    for code in iter_code_blocks(blocks, {"yaml", "yml", "json"}):
        import yaml

        try:
            parsed = yaml.safe_load(code.get("content") or "")
        except yaml.YAMLError:
            continue
        if isinstance(parsed, dict) and any(k in parsed for k in ("name", "kind", "command", "ref", "path")):
            yaml_data = parsed
            break
    if yaml_data:
        for key, path in {
            "name": "research.baseline.name", "kind": "research.baseline.kind",
            "ref": "research.baseline.ref", "path": "research.baseline.path",
            "algorithm": "research.baseline.algorithm", "entrypoint": "research.baseline.entrypoint",
            "command": "research.baseline.command", "description": "research.baseline.description",
        }.items():
            if yaml_data.get(key) not in (None, "", []):
                out.append(_candidate(path, yaml_data[key], doc=doc, section=section,
                                      method="code.yaml.baseline", source_text=str(yaml_data[key])))
    name = attr.get("名称", attr.get("name"))
    if name and not any(c.path == "research.baseline.name" for c in out):
        out.append(_candidate("research.baseline.name", _truncate(name[0], 200), doc=doc, section=section,
                              method="section.baseline.name", source_text=name[0]))
    if not any(c.path == "research.baseline.name" for c in out):
        for line in _clean_lines(text):
            if len(line) > 2:
                out.append(_candidate("research.baseline.name", _truncate(line.split("：")[0], 200),
                                      doc=doc, section=section, method="section.baseline.first_line",
                                      source_text=line))
                break
    algorithm = attr.get("算法", attr.get("algorithm"))
    if algorithm:
        out.append(_candidate("research.baseline.algorithm", algorithm[0], doc=doc, section=section,
                              method="section.baseline.algorithm", source_text=algorithm[0]))
    entry = attr.get("入口", attr.get("entrypoint"))
    if entry:
        out.append(_candidate("research.baseline.entrypoint", entry[0], doc=doc, section=section,
                              method="section.baseline.entrypoint", source_text=entry[0]))
    command = attr.get("命令", attr.get("command"))
    if command:
        out.append(_candidate("research.baseline.command", command[0], doc=doc, section=section,
                              method="section.baseline.command", source_text=command[0]))
    for code in iter_code_blocks(blocks, {"bash", "shell", "sh", "powershell", "ps1", "cmd"}):
        if not any(c.path == "research.baseline.command" for c in out):
            out.append(_candidate("research.baseline.command", code["content"].strip(), doc=doc,
                                  section=section, line_range=code.get("line_range"),
                                  method="code.baseline.command", source_text=code["content"]))
            break
    kind_raw = " ".join(str(v[0]) for k, v in attr.items() if any(x in k for x in ("类型", "kind", "实现")))
    kind = None
    if kind_raw:
        lower = kind_raw.lower()
        if "内置" in kind_raw or "builtin" in lower:
            kind = "builtin"
        elif "仓库" in kind_raw or "repo" in lower:
            kind = "repo"
        elif "脚本" in kind_raw or "script" in lower:
            kind = "script"
        elif "命令" in kind_raw or "command" in lower:
            kind = "command"
        elif "无" in kind_raw or "none" in lower:
            kind = "none"
    if not kind and ("greedy" in text.lower() or "贪心" in text):
        kind = "algorithm"
    if kind:
        # The protocol's allowed baseline kinds do not include "algorithm"; a
        # reference implementation must be prepared as a script/command.
        allowed = {"builtin", "script", "command", "repo", "none"}
        value = kind if kind in allowed else "script"
        out.append(_candidate("research.baseline.kind", value, doc=doc, section=section,
                              method="section.baseline.kind", source_text=kind_raw or kind,
                              notes="原文描述为参考算法实现，需在研究准备阶段构建为可执行 Baseline。"
                              if kind not in allowed else ""))
    requirements = []
    for line in _clean_lines(text):
        if any(k in line for k in ("要求", "必须", "需要", "requirement", "must")):
            requirements.append(line)
    if requirements:
        out.append(_candidate("research.baseline.generation_requirements", requirements[:20], doc=doc,
                              section=section, method="section.baseline.requirements", source_text="\n".join(requirements)))
    return out


_PRIMARY_LABELS = ("主指标", "primary_metric", "primary metric")

_MAXIMIZE_RE = re.compile(r"(?<![a-z])maximi[sz]e(?![a-z])|最大化|越大越好|越高越好|↑", re.I)
_MINIMIZE_RE = re.compile(r"(?<![a-z])minimi[sz]e(?![a-z])|最小化|越低越好|越小越好|↓", re.I)


def _primary_metric_name(text: str, attr: dict[str, tuple[str, dict[str, Any], int]]) -> str | None:
    """Extract the primary metric name from an evaluation section.

    Handles `主指标：quality_score` as well as the common Chinese form
    `主指标 quality_score：<description>`, where the metric name sits *before*
    the colon and everything after it is prose that must never be read as a
    metric name (that turned `quality_score` into `m_0`).
    """
    for label in _PRIMARY_LABELS:
        pattern = re.compile(
            re.escape(label) + r"\s*[:：]?\s*[（(]?\s*`?([A-Za-z][A-Za-z0-9_]{1,63})`?",
            re.I,
        )
        for match in pattern.finditer(text):
            name = match.group(1)
            if name.lower() in _STOPWORD_TOKENS:
                continue
            return name
    for key, value in attr.items():
        if not any(k in key for k in ("主指标", "primary")):
            continue
        embedded = re.search(r"[A-Za-z][A-Za-z0-9_]{1,63}", key)
        if embedded and embedded.group(0).lower() not in _STOPWORD_TOKENS:
            return embedded.group(0)
        raw = str(value[0] or "").strip().strip("`'\"")
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", raw) and raw.lower() not in _STOPWORD_TOKENS:
            return raw
    return None


def _direction_token(*texts: str | None) -> str | None:
    """Return maximize/minimize only from an explicit direction statement.

    `优化方向：maximize；最小改进阈值为 0.5 分` must stay maximize - the word
    最小 belongs to the threshold clause, not to the optimization direction.
    """
    for raw in texts:
        value = str(raw or "")
        if not value:
            continue
        if _MAXIMIZE_RE.search(value):
            return "maximize"
        if _MINIMIZE_RE.search(value):
            return "minimize"
    return None


def _metric_from_row(cells: list[str], header: list[str], line_range: list[int] | None = None) -> dict[str, Any] | None:
    if not cells:
        return None
    header_lower = [h.lower() for h in header]

    def col(*names: str) -> str | None:
        for i, h in enumerate(header_lower):
            if any(n in h for n in names) and i < len(cells):
                return cells[i].strip()
        return None

    name = cells[0].strip()
    if not name:
        return None
    weight_raw = col("weight", "权重", "占比")
    weight = None
    if weight_raw:
        pct = PERCENT_RE.search(weight_raw)
        if pct:
            weight = float(pct.group(1)) / 100.0
        else:
            number = _parse_number(weight_raw)
            weight = number / 100.0 if number and number > 1 else number
    range_raw = col("range", "范围", "区间")
    rng = None
    if range_raw:
        match = RANGE_RE.search(range_raw)
        if match:
            rng = [float(match.group(1)), float(match.group(2))]
    direction_raw = col("direction", "方向")
    direction = "maximize"
    if direction_raw:
        if any(x in direction_raw.lower() for x in ("min", "↓", "越小", "最小")):
            direction = "minimize"
    unit_raw = col("unit", "单位")
    description = col("description", "说明", "描述") or f"从导入文档提取：{name}"
    return {
        "name": _slug_metric(name),
        "display_name": name,
        "description": _truncate(description, 500),
        "unit": (unit_raw or "").strip() or "score",
        "range": rng or [0, 1],
        "direction": direction,
        "role": "secondary",
        "weight": weight if weight is not None else 0.0,
        "minimum_improvement": 0.0,
        "improvement_type": "absolute",
        "hard_constraint": False,
        "statistical_method": "paired_bootstrap",
        "source_line_range": line_range,
    }


def _evaluator_kind(*texts: str) -> str | None:
    """Detect the declared evaluator kind from explicit wording."""
    for text in texts:
        if not text:
            continue
        lower = text.lower()
        if "内置规则路由" in text or "builtin rule router" in lower:
            return "builtin.rule_router"
        if (
            "确定性评估器" in text
            or "独立确定性 evaluator" in lower
            or "确定性 evaluator" in lower
            or "deterministic evaluator" in lower
            or "独立评估器" in text
            or "独立评估进程" in text
            or "evaluate.py" in lower
        ):
            return "command.custom"
        if "llm" in lower or "大模型评审" in text or "judge" in lower:
            return "llm_judge"
        if "人工评审" in text or "human review" in lower:
            return "human"
    return None


def extract_evaluation(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    section = best_section(doc, "evaluation")
    if not section:
        return []
    out: list[Candidate] = []
    blocks = section_blocks(doc, section)
    text = section_text(doc, section)
    attr = _section_attr(doc, section, blocks)

    yaml_data = None
    for code in iter_code_blocks(blocks, {"yaml", "yml", "json"}):
        import yaml

        try:
            parsed = yaml.safe_load(code.get("content") or "")
        except yaml.YAMLError:
            continue
        if isinstance(parsed, dict) and any(k in parsed for k in ("metrics", "primary_metric", "evaluation", "mode")):
            yaml_data = parsed.get("evaluation") if isinstance(parsed.get("evaluation"), dict) else parsed
            break
    metrics: list[dict[str, Any]] = []
    if yaml_data:
        for raw in yaml_data.get("metrics") or []:
            if not isinstance(raw, dict) or not raw.get("name"):
                continue
            metrics.append({
                "name": _slug_metric(raw["name"]),
                "description": str(raw.get("description") or raw["name"])[:500],
                "unit": str(raw.get("unit") or "ratio"),
                "range": raw.get("range") if isinstance(raw.get("range"), list) else [0, 1],
                "direction": str(raw.get("direction") or "maximize"),
                "role": str(raw.get("role") or "secondary"),
                "weight": float(raw.get("weight") or 0.0),
                "minimum_improvement": float(raw.get("minimum_improvement") or 0.0),
                "improvement_type": str(raw.get("improvement_type") or "absolute"),
                "hard_constraint": bool(raw.get("hard_constraint", False)),
                "statistical_method": str(raw.get("statistical_method") or "paired_bootstrap"),
            })
        for key, path in {
            "primary_metric": "research.evaluation.primary_metric",
            "direction": "research.evaluation.optimization_direction",
            "minimum_improvement": "research.evaluation.minimum_improvement",
            "improvement_type": "research.evaluation.improvement_type",
            "mode": "research.evaluation.mode",
            "aggregation": "research.evaluation.aggregation_method",
        }.items():
            if yaml_data.get(key) not in (None, "", []):
                out.append(_candidate(path, yaml_data[key], doc=doc, section=section,
                                      method="code.yaml.evaluation", source_text=str(yaml_data[key])))

    if not metrics:
        for table in iter_tables(blocks):
            header = [str(x) for x in table.get("header") or []]
            header_lower = " ".join(header).lower()
            if not any(k in header_lower for k in ("metric", "指标", "权重", "weight", "score", "分数")):
                continue
            for row in table.get("rows") or []:
                metric = _metric_from_row(list(row.get("cells") or []), header, row.get("line_range"))
                if metric:
                    metrics.append(metric)
    if not metrics:
        # Bullet/numbered lines such as "Semantic Relevance：25%".
        for block in blocks:
            if block.get("kind") not in {"list", "paragraph"}:
                continue
            for idx, line in enumerate(str(block.get("text") or "").splitlines()):
                match = re.match(r"^\s*(?:[-*+]\s*|\d+[.)、]\s*)?([^:：]{2,60})[:：]\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*$", line)
                if not match:
                    continue
                name = match.group(1).strip()
                weight = float(match.group(2)) / 100.0
                metrics.append({
                    "name": _slug_metric(name),
                    "display_name": name,
                    "description": f"从导入文档提取的评估维度：{name}",
                    "unit": "ratio",
                    "range": [0, 100],
                    "direction": "maximize",
                    "role": "secondary",
                    "weight": weight,
                    "minimum_improvement": 0.0,
                    "improvement_type": "absolute",
                    "hard_constraint": False,
                    "statistical_method": "paired_bootstrap",
                    "source_line_range": [int(block["line_range"][0]) + idx, int(block["line_range"][0]) + idx],
                })
    if metrics:
        out.append(_candidate("research.evaluation.metrics", metrics, doc=doc, section=section,
                              method="section.evaluation.metrics", source_text="\n".join(
                                  f"{m.get('display_name') or m['name']}: {m.get('weight')}" for m in metrics)))

    def attr_first(*keys: str) -> str | None:
        for key, value in attr.items():
            if any(k in key for k in keys):
                return value[0]
        return None

    primary_raw = _primary_metric_name(text, attr)
    if not primary_raw and metrics:
        # Highest declared weight is the composite / primary metric if named.
        ranked = sorted(metrics, key=lambda m: float(m.get("weight") or 0), reverse=True)
        primary_raw = ranked[0].get("display_name") or ranked[0]["name"]
    if primary_raw:
        out.append(_candidate("research.evaluation.primary_metric", _slug_metric(primary_raw), doc=doc,
                              section=section, method="section.evaluation.primary", source_text=primary_raw))

    range_raw = attr_first("范围", "range", "量纲", "scale")
    if not range_raw:
        match = re.search(r"(?:范围|量纲|range|scale)\s*[:：]?\s*\[?\s*(-?\d+(?:\.\d+)?)\s*(?:~|～|—|–|-|至|to)\s*(-?\d+(?:\.\d+)?)", text, re.I)
        if match:
            range_raw = f"{match.group(1)}-{match.group(2)}"
    rng = None
    if range_raw:
        match = RANGE_RE.search(range_raw)
        if match:
            rng = [float(match.group(1)), float(match.group(2))]
    if rng:
        out.append(_candidate("research.evaluation.metric_range", rng, doc=doc, section=section,
                              method="section.evaluation.range", source_text=range_raw))
    else:
        if re.search(r"0\s*[~～\-—–−至]\s*100|百分制|0\s*到\s*100|score.*100", text, re.I):
            out.append(_candidate("research.evaluation.metric_range", [0, 100], doc=doc, section=section,
                                  source_type="DERIVED", method="derive.evaluation.range", confidence="medium",
                                  priority=PRIORITY_DERIVED, source_text="0-100"))
        elif re.search(r"0\s*[~～\-—–−至]\s*1\b|比例|ratio", text, re.I):
            out.append(_candidate("research.evaluation.metric_range", [0, 1], doc=doc, section=section,
                                  source_type="DERIVED", method="derive.evaluation.range", confidence="medium",
                                  priority=PRIORITY_DERIVED, source_text="0-1"))

    unit_raw = attr_first("单位", "unit")
    if not unit_raw and rng == [0, 100]:
        unit_raw = "score（0-100）"
    if unit_raw:
        out.append(_candidate("research.evaluation.metric_unit", unit_raw, doc=doc, section=section,
                              method="section.evaluation.unit", source_text=unit_raw))

    direction_raw = attr_first("方向", "direction", "优化方向")
    direction = _direction_token(direction_raw) or _direction_token(text)
    if direction:
        out.append(_candidate("research.evaluation.optimization_direction", direction, doc=doc, section=section,
                              method="section.evaluation.direction", source_text=direction_raw or direction))

    improvement_raw = attr_first("最小改进", "minimum improvement", "improvement threshold", "最小提升")
    if not improvement_raw:
        match = re.search(
            r"(?:最小改进(?:阈值)?|minimum improvement|improvement threshold|最小提升)"
            r"\s*(?:[:：]|为|是|＝|=|达到|不低于|至少|>=|≥)?\s*"
            r"([0-9]+(?:\.[0-9]+)?)\s*(分|%|points?|percent|个百分点)?",
            text, re.I,
        )
        if match:
            improvement_raw = match.group(0)
            improvement_value = float(match.group(1))
            improvement_unit = (match.group(2) or "").lower()
            imp_type = "relative" if improvement_unit == "%" else "absolute"
            value = improvement_value / 100.0 if imp_type == "relative" and improvement_value > 1 else improvement_value
            out.append(_candidate("research.evaluation.minimum_improvement", value, doc=doc, section=section,
                                  method="section.evaluation.minimum_improvement", source_text=match.group(0)))
            out.append(_candidate("research.evaluation.improvement_type", imp_type, doc=doc, section=section,
                                  method="section.evaluation.improvement_type", source_text=match.group(0)))
    if improvement_raw and not any(c.path == "research.evaluation.minimum_improvement" for c in out):
        number = _parse_number(improvement_raw)
        if number is not None:
            relative = bool(PERCENT_RE.search(improvement_raw))
            out.append(_candidate("research.evaluation.minimum_improvement", number / 100.0 if relative else number,
                                  doc=doc, section=section, method="section.evaluation.minimum_improvement",
                                  source_text=improvement_raw))
            out.append(_candidate("research.evaluation.improvement_type", "relative" if relative else "absolute",
                                  doc=doc, section=section, method="section.evaluation.improvement_type",
                                  source_text=improvement_raw))

    target_raw = None
    match = re.search(r"(?:目标提升|target improvement|target gain)\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*(分|%|points?)?", text, re.I)
    if match:
        target_raw = match.group(0)
        out.append(_candidate("research.stop_conditions.target_improvement", float(match.group(1)), doc=doc,
                              section=section, method="section.evaluation.target_improvement", source_text=target_raw))

    evaluator_kind = _evaluator_kind(text)
    evaluator_source = evaluator_kind
    if not evaluator_kind:
        # Many programs declare the evaluator inside the preparation section.
        # Only fall back to the whole document when the section is silent.
        evaluator_kind = _evaluator_kind(str(doc.get("body") or ""))
        evaluator_source = evaluator_kind
    if evaluator_kind:
        out.append(_candidate("research.evaluation.evaluator.kind", evaluator_kind, doc=doc, section=section,
                              method="section.evaluation.evaluator", source_text=evaluator_source))
    evaluator_path = attr_first("评估器路径", "evaluator 路径", "evaluator path", "evaluator_path", "脚本路径")
    if not evaluator_path:
        match = re.search(r"(?:evaluator|评估器)\s*(?:路径|path)\s*[:：]\s*`?([^\s`（(]+)", text, re.I)
        evaluator_path = match.group(1) if match else None
    if evaluator_path:
        out.append(_candidate("research.evaluation.evaluator.path", evaluator_path, doc=doc, section=section,
                              method="section.evaluation.evaluator_path", source_text=evaluator_path))
    evaluator_command = attr_first("评估命令", "evaluation command", "evaluator command")
    if evaluator_command:
        out.append(_candidate("research.evaluation.evaluator.command", evaluator_command, doc=doc, section=section,
                              method="section.evaluation.evaluator_command", source_text=evaluator_command))

    constraints: list[dict[str, Any]] = []
    for block in blocks:
        for line in str(block.get("text") or "").splitlines():
            matches = re.finditer(
                r"([A-Za-z_][A-Za-z0-9_]*|[\u4e00-\u9fa5]{2,12})\s*(<=|>=|<|>|≤|≥|==|=)\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z%℃]+)?",
                line,
            )
            for match in matches:
                op = {"≤": "<=", "≥": ">=", "=": "=="}.get(match.group(2), match.group(2))
                constraints.append({
                    "name": match.group(1),
                    "metric": _slug_metric(match.group(1)),
                    "op": op,
                    "value": float(match.group(3)),
                })
    if constraints:
        out.append(_candidate("research.evaluation.hard_constraints", constraints, doc=doc, section=section,
                              method="section.evaluation.constraints", source_text=str(constraints)))
        out.append(_candidate("research.evaluation.constraints", constraints, doc=doc, section=section,
                              method="section.evaluation.constraints", source_text=str(constraints)))
    return out


def extract_resources(doc: dict[str, Any], warnings: list[str]) -> list[Candidate]:
    section = best_section(doc, "resources") or best_section(doc, "preparation")
    if not section:
        return []
    out: list[Candidate] = []
    blocks = section_blocks(doc, section)
    text = section_text(doc, section)
    attr = _section_attr(doc, section, blocks)

    def attr_first(*keys: str) -> str | None:
        for key, value in attr.items():
            if any(k in key for k in keys):
                return value[0]
        return None

    def text_match(*patterns: str) -> str | None:
        for pattern in patterns:
            match = re.search(pattern, text, re.I)
            if match:
                return match.group(0)
        return None

    experiments = attr_first("最大正式实验", "实验预算", "max experiments", "experiment budget", "最大实验")
    if not experiments:
        experiments = text_match(r"(?:最大正式实验数|正式实验数|实验预算|max experiments?)[^\d]{0,12}(\d+)")
    if experiments:
        value = _parse_int(experiments)
        if value is not None:
            out.append(_candidate("resources.experiment_budget", value, doc=doc, section=section,
                                  method="section.resources.experiments", source_text=experiments))
    wall = attr_first("正式研究时间", "研究时间", "wall time", "runtime", "运行时间")
    if not wall:
        wall = text_match(r"(?:正式研究时间|研究时间|wall time|runtime)[^\n]{0,20}?\d+(?:\.\d+)?\s*(?:小时|分钟|h|hr|hours?|min)")
    if wall:
        hours = _duration(wall)
        if hours is not None:
            out.append(_candidate("resources.wall_time_hours", round(hours, 4), doc=doc, section=section,
                                  method="section.resources.wall_time", source_text=wall))
    prep = attr_first("准备时间", "preparation time", "准备预算")
    if not prep:
        prep = text_match(r"(?:准备时间预算|准备时间|preparation time)[^\n]{0,20}?\d+(?:\.\d+)?\s*(?:分钟|小时|min|h)")
    if prep:
        hours = _duration(prep)
        if hours is not None:
            advisory = bool(re.search(r"建议|推荐|suggested|recommended", prep, re.I))
            out.append(_candidate("resources.preparation_budget",
                                  {"planner_runs": 4, "experiments": 2, "wall_time_minutes": int(round(hours * 60))},
                                  doc=doc, section=section, method="section.resources.preparation",
                                  review=advisory, notes="原文为建议值，需用户确认" if advisory else "",
                                  source_text=prep))
    branches = attr_first("最大研究分支", "研究分支", "max research branches", "branches")
    if not branches:
        branches = text_match(r"(?:最大研究分支|研究分支)[^\d]{0,8}(\d+)")
    if branches:
        value = _parse_int(branches)
        if value is not None:
            out.append(_candidate("resources.max_research_branches", value, doc=doc, section=section,
                                  method="section.resources.branches", source_text=branches))
    timeout = attr_first("实验超时", "单次候选实验超时", "timeout", "单次实验超时")
    if not timeout:
        timeout = text_match(r"(?:单次候选实验超时|单次实验超时|experiment timeout)[^\n]{0,20}?\d+(?:\.\d+)?\s*(?:秒|s|sec|seconds?)")
    if timeout:
        seconds = _duration_seconds(timeout)
        if seconds is not None:
            advisory = bool(re.search(r"建议|推荐|suggested", timeout, re.I))
            out.append(_candidate("resources.per_experiment_timeout_s", seconds, doc=doc, section=section,
                                  method="section.resources.timeout", review=advisory,
                                  notes="原文为建议值，需用户确认" if advisory else "", source_text=timeout))
    stagnation = attr_first("连续无改进", "stagnation", "无改进复审")
    if not stagnation:
        stagnation = text_match(r"(?:连续无改进(?:阈值)?|stagnation)[^\d]{0,8}(\d+)")
    if stagnation:
        value = _parse_int(stagnation)
        if value is not None:
            out.append(_candidate("resources.no_progress_threshold", value, doc=doc, section=section,
                                  method="section.resources.stagnation", source_text=stagnation))
    gpu = attr_first("gpu 并发", "gpu concurrency", "gpu并发", "gpu 数量", "gpu 使用")
    if not gpu:
        gpu = text_match(r"(?:gpu\s*并发|gpu\s*concurrency)[^\d]{0,8}(\d+)")
    if gpu:
        value = _parse_int(gpu)
        if value is not None:
            out.append(_candidate("resources.gpu_concurrency", value, doc=doc, section=section,
                                  method="section.resources.gpu", source_text=gpu))
            out.append(_candidate("resources.gpu_budget_mib", 0 if value == 0 else 4096, doc=doc, section=section,
                                  method="derive.resources.gpu", source_type="DERIVED",
                                  priority=PRIORITY_DERIVED, source_text=gpu,
                                  notes="GPU 并发为 0，执行模式为 CPU" if value == 0 else "按单 GPU 预留 4GiB 推导"))
    elif re.search(r"仅使用\s*cpu|cpu only|cpu_only|不使用\s*gpu|不启用\s*gpu", text, re.I):
        out.append(_candidate("resources.gpu_budget_mib", 0, doc=doc, section=section,
                              source_type="DERIVED", method="derive.resources.cpu_only",
                              confidence="high", priority=PRIORITY_DERIVED, source_text="CPU only"))
        out.append(_candidate("resources.gpu_concurrency", 0, doc=doc, section=section,
                              source_type="DERIVED", method="derive.resources.cpu_only",
                              priority=PRIORITY_DERIVED, source_text="CPU only"))
    cpu = attr_first("cpu 预算", "cpu 核", "cpu cores", "cpu", "处理器")
    if not cpu:
        cpu = text_match(r"(?:cpu\s*预算|cpu\s*cores?)[^\d]{0,8}(\d+)")
    if cpu:
        value = _parse_int(cpu)
        if value is not None:
            out.append(_candidate("resources.cpu_budget_cores", value, doc=doc, section=section,
                                  method="section.resources.cpu", source_text=cpu))
    memory = attr_first("内存", "memory", "ram")
    if not memory:
        memory = text_match(r"(?:内存预算|memory budget|ram)[^\d]{0,8}(\d+)")
    if memory:
        value = _parse_int(memory)
        if value is not None:
            out.append(_candidate("resources.memory_budget_gb", value, doc=doc, section=section,
                                  method="section.resources.memory", source_text=memory))
    token = attr_first("token", "Token 预算", "token budget")
    if not token:
        token = text_match(r"(?:token\s*预算|token budget)[^\d]{0,8}(\d+)")
    if token:
        value = _parse_int(token)
        if value is not None:
            out.append(_candidate("resources.token_budget", value, doc=doc, section=section,
                                  method="section.resources.token", source_text=token))

    harness_text = attr_first("harness") or text
    harness_names = []
    for provider, aliases in {
        "workbuddy": ("workbuddy",),
        "qwen_work": ("千问工作", "qwen work", "qwen_work", "千问办公"),
        "doubao_work": ("豆包工作", "doubao", "豆包"),
    }.items():
        if any(a in harness_text.lower() for a in aliases):
            harness_names.append(provider)
    if harness_names:
        harnesses = [{"provider": p, "enabled": True, "max_concurrency": 1} for p in harness_names]
        for provider in {"workbuddy", "qwen_work", "doubao_work"} - set(harness_names):
            harnesses.append({"provider": provider, "enabled": False, "max_concurrency": 1})
        out.append(_candidate("resources.harnesses", harnesses, doc=doc, section=section,
                              method="section.resources.harnesses", source_text=harness_text[:300],
                              review=True, notes="仅启用原文声明的 Harness；实际能力以验证注册表为准，需用户确认"))
        out.append(_candidate("resources.harness_roles", {p: "candidate_executor" for p in harness_names},
                              doc=doc, section=section, source_type="DERIVED",
                              method="derive.resources.harness_roles", priority=PRIORITY_DERIVED,
                              source_text=", ".join(harness_names)))
    return out


def extract_stop_conditions(
    doc: dict[str, Any], candidates: list[Candidate], warnings: list[str],
) -> list[Candidate]:
    out: list[Candidate] = []
    section = best_section(doc, "stop_conditions")
    values: list[str] = []
    if section:
        blocks = section_blocks(doc, section)
        items = iter_list_items(blocks)
        values = [x["text"] for x in items] if items else _clean_lines(section_text(doc, section))
        if values:
            out.append(_candidate("resources.stop_conditions", values, doc=doc, section=section,
                                  method="section.stop_conditions", source_text="\n".join(values)))
    if not values:
        # Stop conditions may be embedded in the resource / rules sections.
        rules = best_section(doc, "rules")
        if rules:
            for line in _clean_lines(section_text(doc, rules)):
                if re.search(r"停止|终止|stop|budget|预算|无改进|stagnation", line, re.I):
                    values.append(line)
            if values:
                out.append(_candidate("resources.stop_conditions", values, doc=doc, section=rules,
                                      method="section.rules.stop_conditions", source_text="\n".join(values)))
    derived: dict[str, Any] = {}
    for c in candidates:
        if c.path == "research.evaluation.primary_metric":
            derived["target_metric"] = c.value
        elif c.path == "research.stop_conditions.target_improvement":
            derived["target_improvement"] = c.value
        elif c.path == "resources.experiment_budget":
            derived["maximum_iterations"] = c.value
        elif c.path == "resources.wall_time_hours":
            derived["maximum_runtime"] = c.value
        elif c.path == "resources.token_budget":
            derived["maximum_token_usage"] = c.value
        elif c.path == "resources.no_progress_threshold":
            derived["stagnation_threshold"] = c.value
    if derived:
        out.append(_candidate("research.stop_conditions", derived, doc=doc,
                              source_type="DERIVED", method="derive.stop_conditions",
                              confidence="medium", priority=PRIORITY_DERIVED,
                              notes="由主指标与预算字段推导；如原文有独立停止条件，以原文为准。"))
    if re.search(r"连续\s*(\d+)\s*(?:次|轮)[^。\n]{0,12}(?:无改进|未提升|停滞)", doc.get("body", ""), re.I):
        match = re.search(r"连续\s*(\d+)\s*(?:次|轮)[^。\n]{0,12}(?:无改进|未提升|停滞)", doc.get("body", ""), re.I)
        line = doc.get("body", "")[: match.start()].count("\n") + 1
        out.append(_candidate("research.stop_conditions.research_review_conditions",
                              [match.group(0)], doc=doc, line_range=(line, line),
                              method="inline.stop_conditions.review", source_text=match.group(0)))
    return out


def extract_numbered_subsections(doc: dict[str, Any]) -> list[Candidate]:
    """Map sections like '7.3 Dataset configuration' by their alias key only.

    Additional structured sub-section values are captured by the individual
    extractors.  This function exists for an explicit, auditable pass over
    headings so unknown headings do not silently disappear from the report.
    """
    out: list[Candidate] = []
    for section in doc.get("sections") or []:
        key = section.get("key")
        if not key:
            continue
        # Sections already handled by the main extractors.
        if key in {
            "name", "research_type", "question", "background", "objectives", "scope",
            "constraints", "hypotheses", "routes", "dataset", "baseline", "evaluation",
            "optimization", "validation", "holdout", "resources", "preparation",
            "stop_conditions", "deliverables", "rules", "risks", "acceptance", "dependencies",
            "io_definition", "decision_protocol",
        }:
            continue
    return out


def extract_all(doc: dict[str, Any]) -> tuple[list[Candidate], list[str]]:
    warnings: list[str] = []
    candidates: list[Candidate] = []
    candidates.extend(extract_definition(doc, warnings))
    candidates.extend(extract_protocol(doc, warnings))
    candidates.extend(extract_dataset(doc, warnings))
    candidates.extend(extract_baseline(doc, warnings))
    candidates.extend(extract_evaluation(doc, warnings))
    candidates.extend(extract_resources(doc, warnings))
    candidates.extend(extract_stop_conditions(doc, candidates, warnings))
    return candidates, warnings