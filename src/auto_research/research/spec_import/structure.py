"""Markdown AST parsing for research-spec import.

Uses markdown-it-py (CommonMark + tables) instead of regex-scanning the whole
document.  The parser produces a faithful, line-addressable structure:
headings at levels 1-6, paragraphs, ordered/unordered lists, tables, fenced
YAML/JSON/other code blocks, block quotes and YAML front matter.

The parser is deliberately read-only.  Code blocks are data, never commands.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

import yaml
from markdown_it import MarkdownIt

MAX_MARKDOWN_BYTES = 1024 * 1024
MAX_CODE_BLOCK_CHARS = 200_000
MAX_TABLE_ROWS = 500
MAX_TABLE_COLUMNS = 40

_HEADING_NUMBER_RE = re.compile(
    r"^\s*(?:(?:第[一二三四五六七八九十百]+[章节部分])|(?:[0-9]+(?:\.[0-9]+)*[.)、]?)|(?:[一二三四五六七八九十]+[、.)]))\s*"
)
_PUNCT_RE = re.compile(r"[\s\-_—–:：/\\|·•*#`>\[\]()（）【】{}]+")

# Canonical section keys used by the extractor.  Aliases are matched against a
# normalized heading (numbering and punctuation removed), so arbitrary document
# structures work as long as the heading carries a recognisable meaning.
SECTION_ALIASES: dict[str, list[str]] = {
    "name": ["project name", "research name", "program name", "title", "项目名称", "研究名称", "课题名称", "项目名"],
    "research_type": ["research type", "project type", "研究类型", "项目类型", "研究类别"],
    "question": [
        "research question", "core question", "question", "problem statement",
        "研究问题", "核心问题", "问题定义", "研究议题", "待回答的问题",
    ],
    "background": [
        "background", "motivation", "context", "problem background", "overview",
        "研究背景", "背景", "问题背景", "研究动机", "项目背景",
    ],
    "objectives": [
        "objective", "objectives", "goal", "goals", "research goal", "research objective",
        "研究目标", "项目目标", "优化目标", "目标", "研究目的", "目的",
    ],
    "scope": ["scope", "research scope", "in scope", "out of scope", "研究范围", "范围", "边界"],
    "constraints": [
        "constraints", "constraint", "hard constraints", "research constraints", "limitations",
        "约束", "硬约束", "研究约束", "限制", "限制条件", "边界条件",
    ],
    "hypotheses": ["hypotheses", "hypothesis", "research hypotheses", "假设", "研究假设", "待验证假设"],
    "routes": [
        "routes", "route", "research routes", "research directions", "directions", "approach",
        "approaches", "method", "methods", "methodology", "candidate algorithms", "algorithm routes",
        "技术路线", "研究路线", "研究路线图", "候选算法路线", "候选方案", "候选算法", "方法", "方案路线", "研究方向",
    ],
    "dataset": [
        "dataset", "data", "dataset specification", "dataset configuration", "data configuration",
        "benchmark", "数据集", "数据", "数据配置", "数据集配置", "数据集规范", "基准数据",
    ],
    "baseline": ["baseline", "baseline specification", "baseline configuration", "基线", "基线配置", "对照基线", "对照组"],
    "evaluation": [
        "evaluation", "evaluator", "metrics", "evaluation specification", "evaluation protocol",
        "scoring", "评估", "评估协议", "评估指标", "评价", "评分", "打分", "指标",
    ],
    "optimization": ["optimization", "optimization target", "objective function", "优化目标", "优化方向", "目标函数"],
    "validation": ["validation", "validation protocol", "statistical validation", "验证", "验证协议", "统计验证", "显著性"],
    "holdout": ["holdout", "holdout protocol", "test split", "留出集", "留出协议", "测试集", "最终验证集"],
    "resources": [
        "resources", "resource budget", "budget", "resource configuration", "compute budget",
        "资源", "资源预算", "预算", "资源与预算", "计算资源", "资源限制",
        # A combined heading such as "Harness 与资源约束" is a resource-budget
        # section; without the longer alias it loses the tie against "约束".
        "资源约束", "资源与约束", "harness 与资源约束", "resource constraints",
    ],
    "preparation": [
        "preparation", "research preparation", "preparation plan", "preparation requirements",
        "研究准备", "准备阶段", "准备计划", "准备要求", "研究准备要求",
    ],
    "stop_conditions": [
        "stop conditions", "stopping conditions", "stopping criteria", "stop criteria",
        "终止条件", "停止条件", "结束条件", "停止规则",
    ],
    "deliverables": [
        "deliverables", "deliverable", "outputs", "artifacts", "expected deliverables",
        "交付物", "最终交付物", "预期交付物", "产出物", "交付成果", "产出",
    ],
    "rules": [
        "rules", "research rules", "execution rules", "formal research rules", "protocol rules",
        "研究规则", "执行规则", "正式研究规则", "研究执行规则", "规则", "实验规则",
        "自主研究闭环", "研究闭环", "research loop",
    ],
    "risks": ["risks", "risk", "risks and uncertainties", "风险", "风险与不确定性", "风险分析", "不确定性与风险"],
    "acceptance": [
        "acceptance", "acceptance criteria", "platform acceptance", "platform acceptance criteria",
        "平台验收", "验收标准", "验收", "平台验收标准",
    ],
    "dependencies": ["dependencies", "environment", "requirements", "依赖", "依赖环境", "环境依赖", "运行环境"],
    "io_definition": ["input definition", "output definition", "inputs and outputs", "输入输出", "输入与输出", "输入定义", "输出定义"],
    "decision_protocol": ["decision protocol", "acceptance threshold", "decision rules", "决策协议", "决策规则", "接受阈值"],
}

_DATASET_ALIASES_EXTRA = ["数据集规模", "data scale", "dataset size"]


def normalize_heading(title: str) -> str:
    value = str(title or "").strip().lower()
    value = _HEADING_NUMBER_RE.sub("", value)
    value = _PUNCT_RE.sub(" ", value)
    return re.sub(r"\s+", " ", value).strip()


def _ascii_word_match(alias: str, text: str) -> bool:
    if not alias.isascii():
        return alias in text
    pattern = r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None


def match_section_key(title: str) -> tuple[str | None, int]:
    """Return (canonical_key, score). Higher score means a more specific match."""
    norm = normalize_heading(title)
    if not norm:
        return None, 0
    best: tuple[str | None, int] = (None, 0)
    for key, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            a = normalize_heading(alias)
            if not a:
                continue
            if norm == a:
                score = 100 + len(a)
            elif _ascii_word_match(a, norm):
                score = 50 + len(a)
            elif not a.isascii() and a in norm and len(a) >= 2:
                score = 40 + len(a)
            else:
                continue
            if score > best[1]:
                best = (key, score)
    return best


@dataclass
class Block:
    kind: str
    text: str
    line_range: tuple[int, int]
    section_key: str | None
    section_path: list[str]
    items: list[dict[str, Any]] = field(default_factory=list)
    table: dict[str, Any] | None = None
    code: dict[str, Any] | None = None
    quote: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "text": self.text,
            "line_range": list(self.line_range),
            "section_key": self.section_key,
            "section_path": list(self.section_path),
            "items": self.items,
            "table": self.table,
            "code": self.code,
            "quote": self.quote,
        }


@dataclass
class Section:
    key: str | None
    title: str
    level: int
    line_range: tuple[int, int]
    path: list[str]
    body: str
    blocks: list[Block] = field(default_factory=list)
    parent: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "level": self.level,
            "line_range": list(self.line_range),
            "path": list(self.path),
            "body": self.body,
            "parent": self.parent,
            "blocks": [b.as_dict() for b in self.blocks],
        }


def _inline_text(token: Any) -> str:
    if token is None:
        return ""
    children = token.children or []
    if not children:
        return str(token.content or "")
    parts: list[str] = []
    link_stack: list[str] = []
    for child in children:
        ctype = child.type
        if ctype in {"text", "code_inline", "math_inline"}:
            parts.append(child.content)
        elif ctype in {"softbreak", "hardbreak"}:
            parts.append(" ")
        elif ctype == "image":
            alt = child.attrGet("alt") or child.content or ""
            parts.append(f"[image: {alt}]" if alt else "[image]")
        elif ctype == "link_open":
            link_stack.append(str(child.attrGet("href") or ""))
        elif ctype == "link_close":
            href = link_stack.pop() if link_stack else ""
            if href:
                parts.append(f" ({href})")
        elif ctype == "html_inline":
            # Keep HTML as inert text; the UI renders it as text, never as HTML.
            parts.append(re.sub(r"<[^>]+>", "", child.content))
        else:
            if child.content:
                parts.append(child.content)
    text = "".join(parts)
    return re.sub(r"[ \t]+", " ", text).strip()


def _link_targets(token: Any) -> list[str]:
    out: list[str] = []
    if not token or not token.children:
        return out
    for child in token.children:
        if child.type == "link_open":
            href = child.attrGet("href")
            if href:
                out.append(str(href))
        elif child.type == "image":
            src = child.attrGet("src")
            if src:
                out.append(str(src))
    return out


def _line_range(token: Any, offset: int) -> tuple[int, int]:
    mapping = token.map if token is not None else None
    if not mapping:
        return (0, 0)
    start, end = int(mapping[0]), int(mapping[1])
    if end <= start:
        end = start + 1
    return (start + 1 + offset, end + offset)


def split_front_matter(text: str) -> tuple[dict[str, Any], str, int, list[str]]:
    """Return (front_matter, body, line_offset, warnings)."""
    warnings: list[str] = []
    if not text.startswith("---"):
        return {}, text, 0, warnings
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text, 0, warnings
    end = None
    for i in range(1, min(len(lines), 400)):
        if lines[i].strip() in {"---", "..."}:
            end = i
            break
    if end is None:
        warnings.append("front matter 未闭合，已按普通正文处理。")
        return {}, text, 0, warnings
    raw = "\n".join(lines[1:end])
    try:
        data = yaml.safe_load(raw) or {}
    except yaml.YAMLError as exc:
        warnings.append(f"front matter YAML 解析失败：{str(exc)[:160]}")
        return {}, "\n".join(lines[end + 1 :]), end + 1, warnings
    if not isinstance(data, dict):
        warnings.append("front matter 不是 YAML 对象，已忽略。")
        return {}, "\n".join(lines[end + 1 :]), end + 1, warnings
    return data, "\n".join(lines[end + 1 :]), end + 1, warnings


def _new_md() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable("table")
    md.enable("strikethrough")
    return md


def _heading_text(tokens: list[Any], i: int) -> tuple[str, Any]:
    inline = tokens[i + 1] if i + 1 < len(tokens) else None
    return _inline_text(inline), inline


def parse_markdown(text: str, filename: str = "program.md") -> dict[str, Any]:
    """Parse a Markdown document into a line-addressable structure."""
    if len(text.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise ValueError(f"{filename} 超过 1MB 上限")
    front_matter, body, offset, warnings = split_front_matter(text)
    md = _new_md()
    tokens = md.parse(body)
    body_lines = body.splitlines()

    headings: list[dict[str, Any]] = []
    sections: list[Section] = []
    blocks: list[Block] = []
    stack: list[Section] = []
    current: Section | None = None
    heading_index: dict[str, int] = {}

    def section_path() -> list[str]:
        return [s.title for s in stack]

    def attach(block: Block) -> None:
        nonlocal current
        if current is not None:
            block.section_key = current.key
            block.section_path = section_path()
            current.blocks.append(block)
        blocks.append(block)

    i = 0
    while i < len(tokens):
        token = tokens[i]
        ttype = token.type

        if ttype == "heading_open":
            level = int(str(token.tag).lstrip("h") or 1)
            title, inline = _heading_text(tokens, i)
            line_range = _line_range(token, offset)
            while stack and stack[-1].level >= level:
                stack.pop()
            key, _score = match_section_key(title)
            parent = len(sections) - 1 if sections else None
            sec = Section(
                key=key,
                title=title,
                level=level,
                line_range=line_range,
                path=[*section_path(), title],
                body="",
                parent=parent,
            )
            sections.append(sec)
            stack.append(sec)
            current = sec
            headings.append({
                "key": key,
                "title": title,
                "level": level,
                "line_range": list(line_range),
                "path": sec.path,
                "links": _link_targets(inline),
            })
            i += 1
            while i < len(tokens) and tokens[i].type != "heading_close":
                i += 1
            i += 1
            continue

        if ttype == "paragraph_open":
            inline = tokens[i + 1] if i + 1 < len(tokens) else None
            text_value = _inline_text(inline)
            if text_value:
                attach(Block(
                    kind="paragraph", text=text_value, line_range=_line_range(token, offset),
                    section_key=None, section_path=[],
                ))
            i += 1
            while i < len(tokens) and tokens[i].type != "paragraph_close":
                i += 1
            i += 1
            continue

        if ttype in {"bullet_list_open", "ordered_list_open"}:
            ordered = ttype == "ordered_list_open"
            start_line = token.map[0] if token.map else 0
            items: list[dict[str, Any]] = []
            j = i + 1
            depth = 1
            while j < len(tokens) and depth > 0:
                tt = tokens[j].type
                if tt in {"bullet_list_open", "ordered_list_open"}:
                    depth += 1
                elif tt in {"bullet_list_close", "ordered_list_close"}:
                    depth -= 1
                elif tt == "list_item_open":
                    item_start = tokens[j].map[0] if tokens[j].map else start_line
                    item_end = tokens[j].map[1] if tokens[j].map else item_start + 1
                    parts: list[str] = []
                    k = j + 1
                    inner_depth = 0
                    while k < len(tokens):
                        inner = tokens[k].type
                        if inner in {"bullet_list_open", "ordered_list_open", "list_item_open"}:
                            inner_depth += 1
                        elif inner in {"bullet_list_close", "ordered_list_close", "list_item_close"}:
                            if inner_depth == 0:
                                break
                            inner_depth -= 1
                        elif inner == "inline":
                            parts.append(_inline_text(tokens[k]))
                        k += 1
                    item_text = " ".join(p for p in parts if p).strip()
                    items.append({
                        "text": item_text,
                        "line_range": [item_start + 1 + offset, item_end + offset],
                    })
                j += 1
            if items:
                attach(Block(
                    kind="list",
                    text="\n".join(it["text"] for it in items),
                    line_range=(start_line + 1 + offset, (token.map[1] if token.map else start_line + 1) + offset),
                    section_key=None, section_path=[],
                    items=items,
                ))
            i = j
            continue

        if ttype == "blockquote_open":
            j = i + 1
            parts: list[str] = []
            while j < len(tokens) and tokens[j].type != "blockquote_close":
                if tokens[j].type == "inline":
                    parts.append(_inline_text(tokens[j]))
                j += 1
            attach(Block(
                kind="quote",
                text="\n".join(p for p in parts if p),
                line_range=_line_range(token, offset),
                section_key=None, section_path=[],
                quote=True,
            ))
            i = j + 1
            continue

        if ttype == "table_open":
            header: list[str] = []
            rows: list[dict[str, Any]] = []
            j = i + 1
            in_head = False
            row_cells: list[str] = []
            row_start = 0
            row_end = 0
            while j < len(tokens) and tokens[j].type != "table_close":
                tt = tokens[j].type
                if tt == "thead_open":
                    in_head = True
                elif tt == "thead_close":
                    in_head = False
                elif tt == "tr_open":
                    row_cells = []
                    row_start = tokens[j].map[0] if tokens[j].map else 0
                    row_end = tokens[j].map[1] if tokens[j].map else row_start + 1
                elif tt == "tr_close":
                    if in_head and not header:
                        header = row_cells[:MAX_TABLE_COLUMNS]
                    elif row_cells:
                        rows.append({
                            "cells": row_cells[:MAX_TABLE_COLUMNS],
                            "line_range": [row_start + 1 + offset, row_end + offset],
                        })
                elif tt == "inline" and len(row_cells) < MAX_TABLE_COLUMNS:
                    row_cells.append(_inline_text(tokens[j]))
                j += 1
            table = {
                "header": header,
                "rows": rows[:MAX_TABLE_ROWS],
                "line_range": list(_line_range(token, offset)),
                "truncated": len(rows) > MAX_TABLE_ROWS,
            }
            attach(Block(
                kind="table",
                text=" | ".join(header),
                line_range=_line_range(token, offset),
                section_key=None, section_path=[],
                table=table,
            ))
            i = j + 1
            continue

        if ttype == "fence":
            content = str(token.content or "")
            code = {
                "info": str(token.info or "").strip().split()[0].lower() if token.info else "",
                "content": content[:MAX_CODE_BLOCK_CHARS],
                "truncated": len(content) > MAX_CODE_BLOCK_CHARS,
                "line_range": list(_line_range(token, offset)),
            }
            attach(Block(
                kind="code", text=content, line_range=_line_range(token, offset),
                section_key=None, section_path=[], code=code,
            ))
            i += 1
            continue

        if ttype in {"html_block", "html_inline"}:
            content = re.sub(r"<[^>]+>", "", str(token.content or ""))
            if content.strip():
                attach(Block(
                    kind="html", text=content.strip()[:MAX_CODE_BLOCK_CHARS],
                    line_range=_line_range(token, offset), section_key=None, section_path=[],
                ))
            i += 1
            continue

        if ttype == "inline":
            value = _inline_text(token)
            if value:
                attach(Block(
                    kind="paragraph", text=value, line_range=_line_range(token, offset),
                    section_key=None, section_path=[],
                ))
        i += 1

    # Section body/line extent: until the next heading of the same or higher level.
    for idx, sec in enumerate(sections):
        end = len(body_lines) + offset
        for other in sections[idx + 1 :]:
            if other.level <= sec.level:
                end = other.line_range[0] - 1
                break
        sec.line_range = (sec.line_range[0], max(sec.line_range[0], end))
        start_body = sec.line_range[0] + 1
        start_idx = max(0, start_body - 1 - offset)
        end_idx = min(len(body_lines), sec.line_range[1] - offset)
        sec.body = "\n".join(body_lines[start_idx:end_idx]).strip()
        heading_index.setdefault(sec.title, idx)

    return {
        "filename": filename,
        "raw": text,
        "body": body,
        "front_matter": front_matter,
        "headings": headings,
        "sections": [s.as_dict() for s in sections],
        "blocks": [b.as_dict() for b in blocks],
        "tables": [b.table for b in blocks if b.table],
        "code_blocks": [b.code for b in blocks if b.code],
        "line_count": len(text.splitlines()),
        "warnings": warnings,
        "truncated": False,
    }


def find_sections(doc: dict[str, Any], key: str) -> list[dict[str, Any]]:
    return [s for s in doc.get("sections") or [] if s.get("key") == key]


def best_section(doc: dict[str, Any], key: str) -> dict[str, Any] | None:
    matches = find_sections(doc, key)
    if not matches:
        return None
    return min(matches, key=lambda s: (s.get("level") or 9, s.get("line_range", [0])[0]))


def section_blocks(doc: dict[str, Any], section: dict[str, Any]) -> list[dict[str, Any]]:
    """Blocks inside a section, including nested sub-sections."""
    start, end = section.get("line_range") or [0, 0]
    return [
        b for b in doc.get("blocks") or []
        if b.get("line_range") and start <= b["line_range"][0] <= end
    ]


def section_text(doc: dict[str, Any], section: dict[str, Any]) -> str:
    blocks = section_blocks(doc, section)
    parts = [b.get("text") or "" for b in blocks if b.get("kind") in {"paragraph", "list", "quote"}]
    return "\n".join(p for p in parts if p).strip() or (section.get("body") or "").strip()


def iter_list_items(blocks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for block in blocks:
        if block.get("kind") == "list":
            out.extend(block.get("items") or [])
    return out


def iter_paragraphs(blocks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [b for b in blocks if b.get("kind") == "paragraph" and b.get("text")]


def iter_tables(blocks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [b["table"] for b in blocks if b.get("table")]


def iter_code_blocks(blocks: Iterable[dict[str, Any]], info: set[str] | None = None) -> list[dict[str, Any]]:
    out = []
    for b in blocks:
        code = b.get("code")
        if not code:
            continue
        if info and str(code.get("info") or "").lower() not in info:
            continue
        out.append(code)
    return out


def section_line(doc: dict[str, Any], section: dict[str, Any]) -> list[int]:
    return list(section.get("line_range") or [0, 0])


def safe_yaml_load(text: str) -> tuple[Any, str | None]:
    try:
        return yaml.safe_load(text), None
    except yaml.YAMLError as exc:
        return None, str(exc)[:300]


def nearest_heading(doc: dict[str, Any], line: int) -> dict[str, Any] | None:
    candidate = None
    for heading in doc.get("headings") or []:
        if heading["line_range"][0] <= line:
            candidate = heading
        else:
            break
    return candidate