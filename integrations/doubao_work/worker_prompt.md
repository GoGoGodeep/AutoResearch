# 豆包工作 Worker Prompt

请完整遵循 `integrations/shared/worker_prompt.md`，使用 provider `doubao_work` 的 worker token。

- 优先 File Handoff：在授权工作区 `D:\Auto Research\auto-research` 内读取 `runs/bridge/<project>/inbox/*.task.json`，写回 `outbox/`。
- 如果无法访问本地目录，使用 Manual Handoff：由用户粘贴任务 Prompt 并导入结果。
- 不要假设云端环境可访问本机 GPU、D 盘或项目文件。
- 不要启动无限循环，不要自动领取下一项任务。