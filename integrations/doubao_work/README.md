# 豆包工作接入指南

## 本机事实（2026-12-06 检测）

- 安装：`D:\DoubaoWork`，进程运行中（DoubaoWork.exe），注册表版本 **2.38.25**。
- 观察到 `mcp_helper.dll`、`task-mode-resource` 等组件；**未**发现可用的产品 CLI。
- 用户数据：`C:\Users\Admin\AppData\Roaming\DoubaoWork`（仅存在 `public_config.json`，未读取内容）。
- 文档入口：<https://open.doubao.com/document>、<https://open.doubao.com/document/plugin-docs-center/getting-started/what-is-plugin>

> 豆包开放平台插件/OpenAPI 不当然适用于豆包工作桌面端；未验证前不启用任何官方 Push。

## 推荐接入顺序

1. **File Handoff（首选）**：在豆包工作中打开授权工作区 `D:\Auto Research\auto-research`，让它读取 `runs/bridge/<project>/inbox/` 的任务并按 schema 写回 `outbox/`。
2. **MCP Pull（若客户端支持）**：与 WorkBuddy/千问工作相同的 stdio server 配置，provider 使用 `doubao_work`。
3. **Manual Handoff**：Web 复制 Prompt，手工导入结果 JSON。

## 最小验收（H03）

```powershell
autoresearch token create --name doubao_work --provider doubao_work
autoresearch harness test --provider doubao_work --mode manual
```

只有真实返回 nonce 并成功导入，才在 Agent Center 标记为已验证往返。

## 边界与风险

- 若任务在云电脑/沙箱运行，不能假定可访问本机 `D:\Auto Research` 或 RTX 5060 Ti。
- GUI 自动化不是默认路径；如使用共享桌面，任务必须串行并限制在授权窗口。
- 不把豆包模型 API / 火山引擎密钥当作桌面端 Harness 的替代品。
- 不具备取消能力时，Web 只停止本地派发并撤销结果提交权限，不伪造远端停止。