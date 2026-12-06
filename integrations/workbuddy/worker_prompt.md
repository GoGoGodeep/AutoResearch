# WorkBuddy Worker Prompt

请完整遵循 `integrations/shared/worker_prompt.md`，并使用 provider `workbuddy` 的 worker token。

推荐操作：

1. 通过 MCP 工具 `claim_task` 领取最多一个任务；若返回为空，立即结束。
2. 阅读任务 envelope 与最小上下文；不要读取 holdout、评估器或认证文件。
3. 完成后调用 `submit_result`；或把 `worker_result.json` 写入 `runs/bridge/<project>/outbox/`。
4. 不要自行开始下一轮研究。

如使用 WorkBuddy 官方自动任务，请把间隔设为用户批准的低频值（例如 ≥ 30 分钟），且任务体只执行一次领取，禁止循环。