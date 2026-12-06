# WorkBuddy 接入指南（实测状态：未完成自动化验证）

## 本机事实（2026-12-06 检测）

- 安装：`D:\workbuddy`，版本 **5.12.3**，进程运行中（WorkBuddy-app.exe）。
- 内置 CodeBuddy CLI：`D:\workbuddy\versions\5.12.3\resources\app.asar.unpacked\cli\bin\codebuddy`（**存在但未执行**）。
- 用户配置目录：`C:\Users\Admin\.workbuddy`（存在；未读取任何凭据）。
- 官方文档入口：<https://www.workbuddy.cn/docs/cli/sdk>、<https://www.workbuddy.cn/docs/cli/http-api>、<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Automation-Guide>

> 安装与版本是已验证事实。“能否由外部自动派发任务”“是否复用桌面端额度”“能否访问本地目录/GPU”均**未验证**。不要据此宣称无人值守已跑通。

## 推荐接入顺序

1. **MCP Pull（首选 PoC）**：把 `integrations/shared/mcp_config.example.json` 中的 `auto-research-bridge` 配置导入 WorkBuddy 的 MCP/连接器设置，把 `AR_WORKER_TOKEN` 换成本项目生成的 worker token。
2. **File Handoff**：让 WorkBuddy 在授权的任务目录读取 `runs/bridge/<project>/inbox/*.task.json`，并把 `worker_result.json` 写入 `outbox/`。
3. **Scheduled Pull**：仅在 MCP 往返验证成功后，用 WorkBuddy 官方自动任务定时执行“领取一次任务，无任务退出”的 Prompt；不要设置高频轮询。
4. **Manual Handoff**：其他方式不可用时，从 Web 复制任务提示词，手工粘贴结果 JSON。

## 最小验收（H01）

```powershell
# 1. 生成 worker token
autoresearch token create --name workbuddy --provider workbuddy

# 2. 在 Web Agent Center 点击 “Test Task”，或 CLI：
autoresearch harness test --provider workbuddy --mode manual

# 3. 把任务与 worker prompt 交给 WorkBuddy；要求返回 structured_result.nonce
# 4. 在 Web 导入结果；nonce 一致才算 PASS
```

## 不可假设

- CodeBuddy CLI 与 WorkBuddy 办公端不一定共享登录/额度；使用前单独验证账户、计费与数据流。
- 云端自动任务不一定能访问本机文件或 GPU。
- 未验证前，`official_push` 与 `scheduled_pull` 在能力注册表中保持 `unverified/blocked`。