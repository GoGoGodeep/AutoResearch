# Scheduled Pull Template (optional, only after a verified manual round-trip)

周期由用户在客户端设置；默认不启用。一次触发只做一件事：

```text
你是 Auto Research Lab 的 Worker。调用 MCP 工具 claim_task 一次。

- 如果没有可领取任务：立即结束，不轮询、不重试。
- 如果领取到任务：阅读 envelope 与 context，在任务范围内完成，然后调用 submit_result。
- 不读取 holdout，不修改评估器，不运行永久循环。
- 如果客户端要求确认权限，等待用户确认，不绕过。
```

建议约束：

- 间隔 ≥ 30 分钟（以客户端实际最短调度为准）。
- 同一账号/桌面会话不并发多个领取。
- 每次触发消耗 Token；空转也计费，必须防止高频空转。
- 客户端休眠/锁屏/离线时的行为未验证，不能承诺无人值守。
- 若客户端不支持 MCP 或定时任务，保留 Manual/File Handoff，并在能力矩阵中标记未验证。

本项目不会自动创建厂商定时任务；需要用户在客户端手动配置并确认。