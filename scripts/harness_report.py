"""Generate the machine-readable and human-readable harness capability registry.

Only directly observed facts are marked verified. No credentials are read.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from auto_research.config import now_iso  # noqa: E402
from auto_research.db import init_db  # noqa: E402
from auto_research.harness.discovery import registry_document  # noqa: E402

LABELS = {
    "verified": "verified",
    "unverified": "unverified",
    "unsupported": "unsupported",
    "blocked": "blocked",
}


def main() -> int:
    init_db()
    doc = registry_document()
    configs = ROOT / "configs"
    docs = ROOT / "docs"
    configs.mkdir(exist_ok=True)
    docs.mkdir(exist_ok=True)
    (configs / "harness_capabilities.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        "# Harness Capabilities — local evidence registry",
        "",
        f"Generated: `{doc['generated_at']}` · schema `{doc['schema']}`",
        "",
        "> 本文件只声称直接观测到的本机事实。安装/版本/进程为已验证；执行能力以能力表为准，",
        "> 未验证项默认禁用。未读取任何登录凭据、Cookie 或私有认证数据库。",
        "",
        "## Environment",
        "",
        "| Item | Observed |",
        "| --- | --- |",
    ]
    for k, v in doc["environment"].items():
        lines.append(f"| {k} | {v} |")
    lines += ["", "## Verification policy", "", "| Status | Meaning |", "| --- | --- |"]
    for k, v in doc["verification_policy"].items():
        lines.append(f"| `{k}` | {v} |")
    lines.append("")

    for provider, p in doc["products"].items():
        lines += [
            f"## {p['display_name']} (`{provider}`)",
            "",
            f"- Version: **{p['version'] or 'unknown'}**",
            f"- Install: `{p['install_path'] or 'not found'}`",
            f"- Process running: **{p['process_running']}**",
            f"- Config directory: `{p['config_dir'] or 'not found'}`",
            f"- CLI present: `{p['cli'] or 'none detected'}` (not executed)",
            f"- Candidate mode: {p['candidate_mode']}",
            f"- Official docs: {p['docs']}",
            "",
            "| Capability | Status | Evidence / note |",
            "| --- | --- | --- |",
        ]
        for cap, v in p["capabilities"].items():
            note = v.get("note") or ""
            ev = str(v.get("evidence") or "").replace("|", "\\|")
            lines.append(f"| {cap} | `{LABELS.get(v['status'], v['status'])}` | {ev} {note} |")
        lines += ["", "Notes:"]
        for n in p["notes"]:
            lines.append(f"- {n}")
        lines.append("")

    verified_mcp = [
        p["display_name"] for p in doc["products"].values()
        if p["capabilities"].get("mcp_pull", {}).get("status") == "verified"
    ]
    verified_file = [
        p["display_name"] for p in doc["products"].values()
        if p["capabilities"].get("file_handoff", {}).get("status") == "verified"
    ]
    lines += [
        "## What remains unverified",
        "",
        "- 外部主动派发（Official Push）：未发现/未验证适用于个人桌面端的受支持接口。",
        f"- MCP Pull：已完成真实 claim/submit 往返：{'、'.join(verified_mcp) or '无'}；其余客户端见上方能力表。",
        f"- File handoff：已完成真实回写：{'、'.join(verified_file) or '无'}；其余客户端见上方能力表。",
        "- 自动触发（Scheduled Pull）：未在客户端配置并验证，默认禁用。",
        "- 取消：无法证明远端任务停止；本地只撤销派发与结果提交权限。",
        "- Token 用量：没有已验证的逐任务计量接口；只记录调用次数、时长和客户端自报（标注 estimated）。",
        "- 并发：每端默认 1；未验证前不提高。",
        "",
        "## How to verify a provider (H01–H03)",
        "",
        "```powershell",
        "autoresearch token create --name <provider> --provider <provider>",
        "autoresearch harness test --provider <provider> --mode manual",
        "# 将任务与 worker prompt 交给客户端；要求返回 structured_result.nonce",
        "# 在 Web Agent Center 导入结果；nonce 匹配才记为 PASS",
        "```",
        "",
        "真实往返完成前，Agent Center 会保持 `external trigger: unverified`，不会显示在线即自动运行。",
        "",
        "## Reproduce this registry",
        "",
        "```powershell",
        ".venv\\Scripts\\python.exe scripts\\harness_report.py",
        "```",
        "",
        "Machine-readable copy: `configs/harness_capabilities.json`.",
        "",
        f"_Generated at {now_iso()} — no simulated capabilities._",
    ]
    (docs / "HARNESS_CAPABILITIES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {docs / 'HARNESS_CAPABILITIES.md'}")
    print(f"wrote {configs / 'harness_capabilities.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())