# Worker Prompt (canonical)

The canonical worker contract is maintained at:

`integrations/shared/worker_prompt.md`

Provider-specific variants:

- `integrations/workbuddy/worker_prompt.md`
- `integrations/qwen_work/worker_prompt.md`
- `integrations/doubao_work/worker_prompt.md`

Worker rule of thumb: claim one task, do one task, submit a structured result,
exit. Never loop, never read holdout, never modify the evaluator.