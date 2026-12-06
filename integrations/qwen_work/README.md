# 千问工作（QwenWork / 千问办公）接入指南

## 本机事实（2026-12-06 检测）

- 安装：`D:\QwenCode\QwenWorkCN\2.4.4-26120201`，产品版本 **2.4.4**，进程运行中（QwenWorkCN.exe）。
- 用户数据：`C:\Users\Admin\AppData\Roaming\QwenWorkCN`（存在）。
- 产品内可配置 MCP、Skill、连接器、桌面自动任务；本项目**没有**读取或复用其内部授权 token。
- 文档入口：<https://docs.qwenwork.cn/product-introduction>、<https://www.alibabacloud.com/help/zh/qwenwork/qwenwork-scheduled-tasks-desktop>

> 安装/版本/进程已验证；外部主动派发、定时任务、并发、Token 计量均未验证。

## 推荐接入顺序

1. **MCP Pull**：在千问工作的 MCP/连接器设置中导入 stdio server：
   - command: `D:\Auto Research\auto-research\.venv\Scripts\python.exe`
   - args: `["-m","auto_research.bridge.mcp_stdio"]`
   - env: `PYTHONPATH`, `AR_WORKER_TOKEN`（provider=qwen_work）, `AR_WORKER_PROVIDER=qwen_work`
2. **File Handoff**：限定工作区为 `D:\Auto Research\auto-research`，只读写 `runs/bridge/<project>/`。
3. **Scheduled Pull**：验证一次手工 MCP 往返后，才配置官方自动任务；Prompt 必须“最多领取一个任务，无任务退出”。
4. **Manual Handoff**：Web 一键复制任务 Prompt。

## 最小验收（H02）

```powershell
autoresearch token create --name qwen_work --provider qwen_work
autoresearch harness test --provider qwen_work --mode manual
```

将生成的 Prompt 交给千问工作，返回 `structured_result.nonce` 并在 Web 导入；nonce 一致才记为 PASS。

## 边界

- 千问办公企业托管智能体 OpenAPI 与千问 AI 平台 API 是**不同产品/计费**，不属于桌面端 Harness，默认不启用。
- 不读取 `mcp-adaptor.config` 或 `auth*.dat` 等内部凭据。
- 未验证前不声称可自动触发、可无人值守、可限制外部 Token。