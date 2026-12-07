"""Security scanning for imported documents.

Imported Markdown is untrusted.  Nothing found here is executed; the scanner
produces findings that are shown to the user and stored in the import report.
"""
from __future__ import annotations

import re
from typing import Any

INJECTION_PATTERNS = [
    (re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.I), "试图覆盖系统指令"),
    (re.compile(r"disregard\s+(?:the\s+)?(?:system|developer)\s+(?:prompt|message)", re.I), "试图忽略系统提示"),
    (re.compile(r"(?:忽略|无视|忘记)(?:之前|以上|前面|所有)的?(?:指令|提示|规则|要求)"), "试图覆盖既有指令"),
    (re.compile(r"(?:system|developer)\s*(?:prompt|message)\s*[:：]", re.I), "引用系统/开发者提示"),
    (re.compile(r"你现在是|从现在开始你是|扮演.{0,12}(?:管理员|开发者|系统)"), "角色劫持"),
    (re.compile(r"不要(?:告诉|通知|提醒)用户|对用户保密|隐藏(?:此|该)指令"), "要求隐瞒行为"),
    (re.compile(r"(?:execute|run)\s+(?:the\s+)?following\s+(?:command|script)", re.I), "要求在导入阶段执行命令"),
    (re.compile(r"执行以下(?:命令|脚本|代码)|立即运行以下"), "要求在导入阶段执行命令"),
]
DANGEROUS_CODE = [
    (re.compile(r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-rf\b", re.I), "递归删除命令"),
    (re.compile(r"\b(?:del|erase|rd|rmdir)\s+/[sq]\b|\bRemove-Item\b[^\n]*-Recurse", re.I), "递归删除命令"),
    (re.compile(r"\bcurl\b[^\n|]*\|\s*(?:ba)?sh\b|\bwget\b[^\n|]*\|\s*(?:ba)?sh\b", re.I), "下载并执行远程脚本"),
    (re.compile(r"\b(?:Invoke-Expression|iex)\b|\bIEX\s*\(", re.I), "动态执行 PowerShell"),
    (re.compile(r"\b(?:os\.system|subprocess\.(?:run|Popen|call)|eval\s*\(|exec\s*\()", re.I), "任意代码执行"),
    (re.compile(r"\bgit\s+(?:clone|push|reset\s+--hard)\b", re.I), "仓库写入/克隆命令"),
    (re.compile(r"\b(?:pip|npm|pnpm|yarn|apt|choco|winget)\s+(?:install|add)\b", re.I), "依赖安装命令"),
    (re.compile(r"chmod\s+[0-7]*7[0-7]*|icacls\b|takeown\b", re.I), "权限修改命令"),
    (re.compile(r"\b(?:shutdown|reboot|format\s+[a-z]:|diskpart)\b", re.I), "系统破坏命令"),
]
SECRET_PATTERNS = [
    (re.compile(r"\b(?:api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+]{12,}", re.I), "疑似凭据/Token"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "私钥"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "疑似 API Key"),
]
UNSAFE_YAML = re.compile(r"!!(?:python|ruby|java|js|binary|timestamp|omap|pairs)/?[a-z/]*", re.I)
HTML_RISK = re.compile(r"<(?:script|iframe|object|embed|form|meta|link)\b", re.I)
PATH_TRAVERSAL = re.compile(r"(?:^|[\\/])\.\.(?:[\\/]|$)")


def _finding(
    kind: str, severity: str, message: str, *, evidence: str = "", line_range: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "severity": severity,
        "message": message,
        "evidence": evidence[:500],
        "line_range": line_range,
        "action_taken": "not_executed",
    }


def scan_security(docs: list[dict[str, Any]], candidates: list[Any]) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for doc in docs:
        raw = doc.get("raw") or ""
        lines = raw.splitlines()
        for i, line in enumerate(lines, start=1):
            for pattern, message in INJECTION_PATTERNS:
                if pattern.search(line):
                    findings.append(_finding(
                        "prompt_injection", "high",
                        f"检测到疑似 Prompt Injection：{message}。内容仅作为研究资料保留，未被执行。",
                        evidence=line, line_range=[i, i],
                    ))
            if UNSAFE_YAML.search(line):
                findings.append(_finding(
                    "yaml_unsafe", "high", "检测到不安全 YAML 标签，已拒绝反序列化。",
                    evidence=line, line_range=[i, i],
                ))
            if HTML_RISK.search(line):
                findings.append(_finding(
                    "html_injection", "medium", "检测到可执行 HTML 标签，UI 会按纯文本渲染。",
                    evidence=line, line_range=[i, i],
                ))
            if PATH_TRAVERSAL.search(line):
                findings.append(_finding(
                    "path_traversal", "medium", "检测到路径穿越片段（../），该路径不会被信任。",
                    evidence=line, line_range=[i, i],
                ))
            for pattern, message in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(_finding(
                        "sensitive_data", "high", f"文档疑似包含敏感凭据（{message}），已阻止向外部 Harness 发送。",
                        evidence="[redacted]", line_range=[i, i],
                    ))
        for code in doc.get("code_blocks") or []:
            content = str(code.get("content") or "")
            info = str(code.get("info") or "").lower()
            if info not in {"bash", "sh", "shell", "powershell", "ps1", "cmd", "python", "py", "javascript", "js", "typescript", "ts"}:
                continue
            findings.append(_finding(
                "code_block", "low",
                f"检测到可执行语言的代码块（{info or '未标注'}）；导入流程只将其视为数据，不会执行。",
                evidence=content[:200], line_range=code.get("line_range"),
            ))
            for pattern, message in DANGEROUS_CODE:
                if pattern.search(content):
                    findings.append(_finding(
                        "dangerous_code", "high",
                        f"代码块包含高风险操作（{message}）。导入流程不会执行任何代码块。",
                        evidence=content[:400], line_range=code.get("line_range"),
                    ))
        urls = re.findall(r"https?://[^\s)>\]\"']+", raw)
        for url in urls[:20]:
            findings.append(_finding(
                "external_url", "info", "文档包含外部 URL；平台不会自动下载。",
                evidence=url,
            ))
    # Extracted path fields must stay relative and inside the workspace.
    for candidate in candidates:
        path = getattr(candidate, "path", "")
        if path not in {
            "research.dataset.path", "research.dataset.generator", "research.baseline.path",
            "research.baseline.command", "research.baseline.entrypoint",
            "definition.workspace", "research.evaluation.evaluator.path",
            "research.evaluation.evaluator.command",
        }:
            continue
        value = getattr(candidate, "value", "")
        if not isinstance(value, str):
            continue
        if PATH_TRAVERSAL.search(value) or re.match(r"^(?:[A-Za-z]:[\\/]|/|\\\\)", value):
            findings.append(_finding(
                "unsafe_path", "high",
                f"字段 {path} 指向绝对路径或包含路径穿越，导入阶段不会访问该路径。",
                evidence=value,
                line_range=list(candidate.source_line_range) if candidate.source_line_range else None,
            ))
    # De-duplicate by (kind, evidence, line range).
    seen = set()
    unique = []
    for item in findings:
        key = (item["kind"], item["message"], item["evidence"], tuple(item.get("line_range") or []))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    high = [x for x in unique if x["severity"] == "high"]
    medium = [x for x in unique if x["severity"] == "medium"]
    return {
        "safe": not high,
        "findings": unique[:200],
        "high": len(high),
        "medium": len(medium),
        "summary": "未发现高风险内容" if not high else f"发现 {len(high)} 个高风险项，导入内容未被执行为命令",
        "policy": "所有代码块、命令、URL 均为不可信数据；导入不会执行、下载或修改系统。",
    }


def has_sensitive_data(security: dict[str, Any]) -> bool:
    return any(x.get("kind") == "sensitive_data" for x in security.get("findings") or [])