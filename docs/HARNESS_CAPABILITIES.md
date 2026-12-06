# Harness Capabilities — local evidence registry

Generated: `2026-12-06T12:14:51.479Z` · schema `harness-capabilities.v1`

> 本文件只声称直接观测到的本机事实。安装/版本/进程为已验证；执行能力以能力表为准，
> 未验证项默认禁用。未读取任何登录凭据、Cookie 或私有认证数据库。

## Environment

| Item | Observed |
| --- | --- |
| os | Windows 11 10.0.26200 |
| python | 3.12.12 |
| node | 22.19.0 |
| git | 2.52.0 (bundled, detected) |
| docker | not installed |
| wsl | not installed |
| gpu | NVIDIA GeForce RTX 5060 Ti 8GB, driver 610.88 / CUDA driver 13.3 |

## Verification policy

| Status | Meaning |
| --- | --- |
| `verified` | directly observed on this host |
| `unverified` | plausible but not exercised; disabled by default |
| `unsupported` | no supported interface found |
| `blocked` | requires user authorization, paid activation, or an unavailable prerequisite |

## WorkBuddy (`workbuddy`)

- Version: **5.12.3**
- Install: `D:\workbuddy\WorkBuddy.exe`
- Process running: **True**
- Config directory: `C:\Users\Admin\.workbuddy`
- CLI present: `D:\workbuddy\versions\5.12.3\resources\app.asar.unpacked\cli\bin\codebuddy` (not executed)
- Candidate mode: file/mcp pull (candidate)
- Official docs: https://www.workbuddy.cn/docs/cli/sdk

| Capability | Status | Evidence / note |
| --- | --- | --- |
| installation | `verified` | D:\workbuddy\WorkBuddy.exe  |
| version | `verified` | version=5.12.3  |
| process_running | `verified` | pids=[42148, 46084, 48720, 52584, 52680, 66984, 68036, 68484, 71908, 76536]  |
| cli_present | `verified` | D:\workbuddy\versions\5.12.3\resources\app.asar.unpacked\cli\bin\codebuddy  |
| config_dir_present | `verified` | C:\Users\Admin\.workbuddy  |
| mcp_pull | `unverified` | product-level MCP support not exercised 需要用户在客户端导入本项目 MCP server 并完成一次 claim/submit 往返 |
| official_push | `blocked` | no verified official push interface for this desktop product  |
| scheduled_pull | `unverified` | official scheduled task support not exercised  |
| file_handoff | `unverified` | bridge is ready; desktop agent file access not yet proven  |
| local_file_access | `unverified` | requires supervised PoC in an authorized workspace  |
| local_gpu_access | `unverified` | not tested; GPU experiments run under engine control  |
| cancel | `unsupported` | no verified external cancellation API 本地只能停止派发并撤销结果提交权限 |
| usage_tokens | `unverified` | no public per-task token usage interface verified  |
| non_interactive | `unverified` | not tested; login/confirmation may require the user  |

Notes:
- 安装/版本/进程为实测事实；执行能力以能力表为准，未验证项默认禁用。
- 未读取任何登录凭据、Cookie 或私有认证数据库。

## 千问工作 (`qwen_work`)

- Version: **2.4.4**
- Install: `D:\QwenCode\QwenWorkCN\2.4.4-26120201\QwenWorkCN.exe`
- Process running: **True**
- Config directory: `C:\Users\Admin\AppData\Roaming\QwenWorkCN`
- CLI present: `none detected` (not executed)
- Candidate mode: mcp pull / file handoff (candidate)
- Official docs: https://docs.qwenwork.cn/product-introduction

| Capability | Status | Evidence / note |
| --- | --- | --- |
| installation | `verified` | D:\QwenCode\QwenWorkCN\2.4.4-26120201\QwenWorkCN.exe  |
| version | `verified` | version=2.4.4  |
| process_running | `verified` | pids=[37200, 40856, 45084, 45328, 56080, 59580, 60368, 68964, 72248, 72276, 76020, 77176, 84760, 85608]  |
| cli_present | `unsupported` | no product CLI detected  |
| config_dir_present | `verified` | C:\Users\Admin\AppData\Roaming\QwenWorkCN  |
| mcp_pull | `verified` | mcp round-trip task_7b7e9cc9e06e nonce matched at 2026-12-06T12:01:25.234Z  |
| official_push | `blocked` | no verified official push interface for this desktop product  |
| scheduled_pull | `unverified` | official scheduled task support not exercised  |
| file_handoff | `verified` | file round-trip task_333725ac03ae nonce matched at 2026-12-06T11:24:00.567Z  |
| local_file_access | `unverified` | requires supervised PoC in an authorized workspace  |
| local_gpu_access | `unverified` | not tested; GPU experiments run under engine control  |
| cancel | `unsupported` | no verified external cancellation API 本地只能停止派发并撤销结果提交权限 |
| usage_tokens | `unverified` | no public per-task token usage interface verified  |
| non_interactive | `unverified` | not tested; login/confirmation may require the user  |

Notes:
- 安装/版本/进程为实测事实；执行能力以能力表为准，未验证项默认禁用。
- 未读取任何登录凭据、Cookie 或私有认证数据库。

## 豆包工作 (`doubao_work`)

- Version: **2.38.25**
- Install: `D:\DoubaoWork\app\DoubaoWork.exe`
- Process running: **True**
- Config directory: `C:\Users\Admin\AppData\Roaming\DoubaoWork`
- CLI present: `none detected` (not executed)
- Candidate mode: file handoff / task mode (candidate)
- Official docs: https://open.doubao.com/document

| Capability | Status | Evidence / note |
| --- | --- | --- |
| installation | `verified` | D:\DoubaoWork\app\DoubaoWork.exe  |
| version | `verified` | version=2.38.25  |
| process_running | `verified` | pids=[40844, 48100, 50288, 59660, 61860, 62412, 66600, 66844, 67080, 68012, 72216, 74812, 76156, 76748, 77920, 78364, 78680, 81000, 84812]  |
| cli_present | `unsupported` | no product CLI detected  |
| config_dir_present | `verified` | C:\Users\Admin\AppData\Roaming\DoubaoWork  |
| mcp_pull | `unverified` | product-level MCP support not exercised 需要用户在客户端导入本项目 MCP server 并完成一次 claim/submit 往返 |
| official_push | `blocked` | no verified official push interface for this desktop product  |
| scheduled_pull | `unverified` | official scheduled task support not exercised  |
| file_handoff | `unverified` | bridge is ready; desktop agent file access not yet proven  |
| local_file_access | `unverified` | requires supervised PoC in an authorized workspace  |
| local_gpu_access | `unverified` | not tested; GPU experiments run under engine control  |
| cancel | `unsupported` | no verified external cancellation API 本地只能停止派发并撤销结果提交权限 |
| usage_tokens | `unverified` | no public per-task token usage interface verified  |
| non_interactive | `unverified` | not tested; login/confirmation may require the user  |

Notes:
- 安装/版本/进程为实测事实；执行能力以能力表为准，未验证项默认禁用。
- 未读取任何登录凭据、Cookie 或私有认证数据库。

## What remains unverified

- 外部主动派发（Official Push）：未发现/未验证适用于个人桌面端的受支持接口。
- MCP Pull：已完成真实 claim/submit 往返：千问工作；其余客户端见上方能力表。
- File handoff：已完成真实回写：千问工作；其余客户端见上方能力表。
- 自动触发（Scheduled Pull）：未在客户端配置并验证，默认禁用。
- 取消：无法证明远端任务停止；本地只撤销派发与结果提交权限。
- Token 用量：没有已验证的逐任务计量接口；只记录调用次数、时长和客户端自报（标注 estimated）。
- 并发：每端默认 1；未验证前不提高。

## How to verify a provider (H01–H03)

```powershell
autoresearch token create --name <provider> --provider <provider>
autoresearch harness test --provider <provider> --mode manual
# 将任务与 worker prompt 交给客户端；要求返回 structured_result.nonce
# 在 Web Agent Center 导入结果；nonce 匹配才记为 PASS
```

真实往返完成前，Agent Center 会保持 `external trigger: unverified`，不会显示在线即自动运行。

## Reproduce this registry

```powershell
.venv\Scripts\python.exe scripts\harness_report.py
```

Machine-readable copy: `configs/harness_capabilities.json`.

_Generated at 2026-12-06T12:14:52.243Z — no simulated capabilities._
