# 千问工作 Worker Prompt

请完整遵循 `integrations/shared/worker_prompt.md`，使用 provider `qwen_work` 的 worker token。

- MCP Pull：每次会话只调用一次 `claim_task`；空队列即退出。
- File Handoff：只读写 `runs/bridge/<project>/`，结果必须匹配 `integrations/shared/worker_result.schema.json`。
- 若任务涉及本地文件，先在客户端确认工作区为 `D:\Auto Research\auto-research`，不要扩大目录范围。
- 不读取 `AppData\Roaming\QwenWorkCN` 下的任何认证数据。

官方自动任务仅在手工 MCP 往返验证通过后再启用，并采用低频、单次领取策略。