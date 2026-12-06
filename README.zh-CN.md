<p align="center">
  <img src="web/public/favicon.svg" width="96" height="96" alt="Auto Research Lab 图标">
</p>

**简体中文** | [English](README.md)

# Auto Research Lab

面向单台 RTX 5060 Ti 工作站的本地优先研究控制平面。它运行持久、确定性的研究循环，
保护评测与留出（holdout）数据，为每一次实验记录证据，并提供真正可用的局域网 Web
控制台与 CLI。

> **状态如实标注，不画饼。** 确定性 CPU 演示已端到端验证。三个桌面 harness 均已检测到，
> 其桥接与配置路径已实现。QwenWork 的 MCP 拉取与文件交接往返已验证；
> **尚未验证任何桌面智能体自动触发**。UI 将自动触发标记为 `unverified`，
> 绝不假装任务正在运行。

---

## 本机已验证的内容

| 领域 | 证据 | 状态 |
| --- | --- | --- |
| 环境 | Windows 11 26200、i5-14490F、15.8 GB 内存、RTX 5060 Ti 8 GB、驱动 610.88 | verified |
| GPU 内核 | 通过 CUDA 驱动 API 执行 PTX `vector_add`，结果已验证 | PASS |
| 研究循环 | 12 次实测实验 → dev 0.3988→0.8308 → 一次 holdout 运行 0.8162 | PASS |
| 可复现性 | `autoresearch reproduce --run <run_id>` 在验证库中复现出存档分数（0.8280） | PASS |
| 持久化恢复 | 中断的运行被标记为 `interrupted`，项目状态被校正回 RUNNING | PASS |
| API/UI | React 控制台构建成功；Playwright 走查了总览/项目/图谱/智能体/资源页面 | PASS |
| 测试 | `22 passed`（`pytest -q`） | PASS |
| Harness 安装 | WorkBuddy 5.12.3、千问办公 2.4.4、豆包工作 2.38.25 已安装并运行 | verified |
| Harness 往返 | QwenWork MCP 拉取与文件交接：nonce 匹配的任务；WorkBuddy/豆包待验证 | partial |

命令、退出码与完整验收矩阵见 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)；
机器实测的 harness 注册表见 [`docs/HARNESS_CAPABILITIES.md`](docs/HARNESS_CAPABILITIES.md)。

---

## 快速开始

```powershell
cd "D:\Auto Research\auto-research"

# 1. 诊断环境（DB、GPU、git、前端构建、harness）
.\.venv\Scripts\python.exe -m auto_research.cli doctor

# 2. 启动 API 与研究 worker
.\start.ps1

# 3. 打开 http://127.0.0.1:8080 并创建第一个管理员
```

首轮初始化接口仅在系统中没有任何用户时可用。密码使用 scrypt 哈希；会话为 HttpOnly
Cookie；所有变更类请求都需要 CSRF 头。

### 运行已验证的演示

打开 **项目 → 确定性规则路由器 → 开始**。worker 会测量基线、执行确定性的坐标搜索、
记录每一次决策、冻结最优配置、执行一次 holdout 评测，并生成报告。

本工作站上的参考运行（最多 12 次实验）：

| 指标 | 数值 |
| --- | --- |
| 基线 dev macro-F1 | 0.3988 |
| 最优 dev macro-F1 | 0.8308 |
| Holdout 候选 macro-F1 | 0.8162 |
| Holdout 基线 macro-F1 | 0.4184 |
| Holdout 已验证 | 是（Δ +0.4378） |
| 实际耗时 | 约 20 秒 |

这些数字仅描述合成数据集与固定评测器，不代表任何模型。

---

## 截图

| 视图 | 预览 |
| --- | --- |
| 总览 | `docs/screenshots/02-overview.png` |
| 项目工作区 | `docs/screenshots/03-project.png` |
| 研究图谱 | `docs/screenshots/05-graph.png` |
| 报告 | `docs/screenshots/06-report.png` |
| 智能体中心 | `docs/screenshots/07-agents.png` |
| 资源 | `docs/screenshots/08-resources.png` |
| 移动端 | `docs/screenshots/09-mobile.png` |

截图取自包含已完成演示的验证数据库；发布用的生产数据库初始状态为 READY，
方便用户自行运行演示。

## 架构（简版）

```text
Browser (LAN) ──► FastAPI control plane ──► SQLite WAL + artifact store
                        │
                        ├── durable research worker (separate process)
                        │      ├── deterministic engine / budget / state machine
                        │      ├── trusted evaluator (subprocess, data-only candidates)
                        │      └── git snapshots + content-addressed evidence
                        │
                        └── harness bridge
                               ├── stdio MCP server (official SDK)
                               ├── authenticated HTTP JSON-RPC bridge
                               ├── file handoff inbox/outbox
                               └── manual import (transparent fallback)
```

- API 与 worker 是两个独立进程；关闭浏览器不会停止研究。
- 一个 worker 通过操作系统文件锁独占一个数据目录；重复启动的 worker 会退出。
- **评测器 ≠ 候选方案**：候选方案是 JSON 数据，永远不会被当作代码导入。
- Holdout 标签只由可信终结器（trusted finalizer）读取；worker 与 UI 永远拿不到
  逐样本的 holdout 数据。
- 每个控制操作都受 CSRF 保护并写入审计；worker token 限定在单一 provider 范围内，
  不能以管理员身份操作。

完整细节见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

---

## 三个桌面 harness

| 产品 | 检测结果 | 已实现的桥接路径 | 自动触发 |
| --- | --- | --- | --- |
| WorkBuddy 5.12.3 | 运行中，存在 CodeBuddy CLI | MCP 拉取、文件交接、手动导入 | **unverified** |
| 千问工作 2.4.4 | 运行中 | MCP 拉取、文件交接、手动导入 | **unverified** |
| 豆包工作 2.38.25 | 运行中 | MCP 拉取、文件交接、手动导入 | **unverified** |

QwenWork 的 MCP 拉取与文件交接往返已通过 nonce 匹配的任务验证
（`task_7b7e9cc9e06e`、`task_333725ac03ae`）。三个产品的自动触发均未验证。
另外两个客户端仍需导入并信任各自的 MCP 配置。

桥接层暴露 11 个 MCP 工具（`claim_task`、`submit_result`、`read_artifact`、
`heartbeat`、`request_experiment` 等），带租约、fencing token 与幂等提交。
本实验台**不会**调用客户端私有 API、读取认证 token、点击安全确认弹窗或绕过厂商配额。

验证某个 provider 的步骤：

```powershell
autoresearch token create --name workbuddy --provider workbuddy
autoresearch harness test --provider workbuddy --mode manual
```

将生成的任务/提示词交给桌面智能体，并在 **智能体中心** 导入返回的 JSON。
只有返回的 `structured_result.nonce` 匹配才算 PASS。在某个 provider 完成已验证的往返之前，
智能体中心会一直显示 `external trigger: unverified`。

各 provider 指南：

- [`integrations/workbuddy/README.md`](integrations/workbuddy/README.md)
- [`integrations/qwen_work/README.md`](integrations/qwen_work/README.md)
- [`integrations/doubao_work/README.md`](integrations/doubao_work/README.md)

---

## Web 控制台

- **总览** —— 项目组合、真实的优化轨迹、算力、harness、发现、流水线状态。
- **项目工作区** —— 总览、假设、实验、研究图谱、记忆、产物、报告、设置；
  开始/暂停/恢复/停止；预算审批。
- **实验** —— 可搜索的实验台账；单次实验的 diff、运行元数据、证据、决策理由、复现。
- **研究图谱** —— 目标 → 假设 → 实验 → 发现（React Flow），聚焦最近实验以保证可读性。
- **智能体中心** —— 三张 harness 卡片、能力矩阵、真实测试任务、任务队列、
  手动导入结果、桥接状态。
- **资源** —— CPU/内存/GPU 遥测、CUDA 冒烟测试、受监督的 OOM 探测。
- **设置** —— 账号、worker token、审批、审计日志、主机信息。

**研究对话** 面板是对 SQLite 数据库的只读结构化查询。它不调用模型，也不能执行命令；
操作类请求走常规的审批/预算流程。

---

## CLI

```text
autoresearch init
autoresearch serve [--host 127.0.0.1] [--port 8080] [--lan] [--no-worker]
autoresearch run --project <id|name>
autoresearch status | pause | resume | stop
autoresearch experiments --project <id> | compare <exp_a> <exp_b>
autoresearch budget --project <id>
autoresearch report --project <id>
autoresearch reproduce --run <run_id> [--allow-holdout]
autoresearch doctor [--gpu-test/--no-gpu-test] [--strict]
autoresearch harness discover | registry | test --provider <p> --mode manual
autoresearch token create --name <n> --provider <p>
```

CLI 与 Web 共用同一套控制/存储层；CLI 不会创建第二套研究引擎。

### 局域网模式

```powershell
.\start.ps1 -Lan -Port 8080
# 或
.\.venv\Scripts\python.exe -m auto_research.cli serve --lan --port 8080
```

这会绑定 `0.0.0.0`、计算本机 /24 网段，并保留认证。它**不会**修改防火墙、
路由器或公网暴露。参见 [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)。
跨设备验证需要第二台已授权设备；本工作站仅验证了本机网卡访问。

---

## 数据布局

```text
auto-research/
  src/auto_research/       # API、worker、引擎、评测器、桥接、安全
  web/                     # React + TypeScript + Vite + ECharts + React Flow
  integrations/            # worker 提示词、MCP 配置、各 provider 指南
  projects/example_cpu/    # 可运行的确定性演示
  projects/example_prompt/ # 受阻的提示词演示（需要已验证的 harness）
  runs/                    # 运行时数据（gitignored）
    auto_research.db       # SQLite WAL
    artifacts/             # 内容寻址的证据
    workspaces/            # 每个项目的 git 快照
    bridge/                # inbox/outbox/archive/quarantine
    reports/  backups/  logs/
  docs/                    # 架构、部署、安全、测试、决策记录
```

`runs/` 永远不提交。备份命令：

```powershell
.\.venv\Scripts\python.exe scripts\backup_db.py
```

产物不可变并通过哈希校验。系统不会自动删除最优解或证据。

---

## 安全策略

- 首轮创建管理员、scrypt 密码哈希、HttpOnly SameSite 会话 Cookie。
- 每个变更类控制请求携带 CSRF 头；校验 Origin/Host。
- 登录限流；管理员/只读角色；按 provider 限定范围的 worker token。
- 严格的路径规范化；产物哈希校验；上传大小限制。
- 没有 shell 端点；不执行任意候选代码；没有 Docker socket。
- Holdout 只由可信终结器评测一次；worker 工具拒绝 holdout 产物；
  UI 从不暴露逐样本的 holdout 诊断信息。
- 局域网访问需要认证；长期局域网使用建议启用 HTTPS
  （反向代理配置已有文档，但不会自动应用）。

已知限制见 [`docs/SECURITY.md`](docs/SECURITY.md) 与
[`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)。

---

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
cd web; npm.cmd run build
```

最近结果：**22 passed**；生产前端构建成功。测试报告将 mock/单元测试与真实硬件、
真实 harness 测试分开统计。只有 nonce 已验证的往返才被声明为 PASS。

---

## 文档

- [`SPEC.md`](SPEC.md) —— 原始产品规格
- [`AGENTS.md`](AGENTS.md) —— 面向后续贡献者的工程规则
- [`docs/USAGE_zh.md`](docs/USAGE_zh.md) —— 中文使用指南
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md)
- [`docs/HARNESS_CAPABILITIES.md`](docs/HARNESS_CAPABILITIES.md)
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)
- [`docs/SECURITY.md`](docs/SECURITY.md)
- [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)
- [`docs/decisions/`](docs/decisions/)