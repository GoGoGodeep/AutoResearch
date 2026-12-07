# 使用指南（中文）

## 0. 当前状态

- 服务地址：`http://127.0.0.1:8080`
- 首次打开需要创建管理员；系统没有默认密码。
- 研究 Worker 与 Web API 分开运行；关闭浏览器不会停止研究。
- 默认只监听本机。需要局域网访问时使用 `.\start.ps1 -Lan`。

## 1. 第一次使用

1. 打开浏览器访问 `http://127.0.0.1:8080`。
2. 输入管理员用户名和密码（密码至少 10 个字符）。
3. 登录后进入 **总览**。

## 2. 运行确定性 Demo（推荐先做）

1. 左侧点击 **研究项目**。
2. 打开 **确定性规则路由器**。
3. 点击 **开始**。
4. 观察状态依次经过：基线测量 → 执行中 → 评估中 → 决策中 → 收尾中 → 已完成。
5. 查看：
   - **总览**：优化轨迹、最佳开发集、留出验证、最新发现；
   - **实验**：每一轮的基线/候选指标、Δ、p 值、决策、提交；
   - **图谱**：目标 → 假设 → 实验 → 发现的可交互证据图；
   - **报告**：自动生成的研究报告（包含真实指标、失败方案、成本、限制与复现命令）。

Demo 的所有数字都来自固定合成数据与受保护评估器，不调用任何外部模型，也不产生付费 API 成本。

## 3. 研究项目页的按钮

| 按钮 | 行为 |
| --- | --- |
| 开始 | 从 READY 进入基线测量并开始实验循环 |
| 暂停 | 请求暂停；当前实验结束后在安全检查点进入 PAUSED |
| 继续 | 从 PAUSED/BLOCKED 恢复 |
| 停止 | 停止本地派发；外部 Harness 任务可能继续运行 |
| 刷新 | 重新拉取真实数据库状态 |
| 归档 | 隐藏已结束项目（保留证据） |

暂停/停止不会删除历史；恢复前会检查状态、预算与工作区。

## 4. 创建新项目

**研究项目 → 新建项目**：

- 填写项目名、描述、研究目标、主指标、最小改进阈值、最大实验数、最长运行时间。
- 研究类型：
  - **确定性 CPU · 规则路由**：可直接运行；
  - **Prompt / 工作流优化**：需要已验证 Harness，创建后会保持草稿/阻塞状态，不会编造模型结果。
- 创建后打开项目，点击 **开始**。

## 5. 预算与审批

- 每个项目有独立的最大实验数、智能体任务数、运行时长和额外付费成本。
- 项目运行期间提高预算需要管理员在 **审批** 中通过；审批记录写入审计日志。
- Token 只能记录客户端报告或估算值；对不透明外部任务无法保证精确 Token 上限。
- 达到预算、运行时长或“连续无改进”窗口后，系统自动收尾并做一次留出集验证。

## 6. 智能体中心与三端 Harness

桌面端：WorkBuddy、千问工作、豆包工作。安装事实已验证；**自动触发尚未验证**。

### 6.1 查看状态

**智能体中心** 显示：

- 安装路径、版本、进程是否运行；
- 桥接服务是否在线；
- 能力矩阵（已验证 / 未验证 / 不支持 / 受阻）；
- 任务队列、尝试次数、租约状态；
- 手动导入结果入口。

“进程运行中”不等于“可自动派发”；外部触发显示为 **未验证**，这是真实的当前状态。

### 6.2 完成一次真实往返（需要你在客户端操作）

```powershell
cd "D:\Auto Research\auto-research"
.\.venv\Scripts\python.exe -m auto_research.cli token create --name workbuddy --provider workbuddy
.\.venv\Scripts\python.exe -m auto_research.cli harness test --provider workbuddy --mode manual
```

1. 复制命令输出的任务和 Worker Prompt，交给对应桌面端。
2. 桌面端应返回一个 JSON，其中 `structured_result.nonce` 等于生成值。
3. 回到 **智能体中心 → 测试往返 → 导入结果**，粘贴 JSON。
4. nonce 匹配才会显示 **通过**；否则为待验证/失败。

MCP 方式：把 `integrations/<provider>/mcp_config.example.json` 导入客户端 MCP 设置，并填入本次生成的 Worker Token。不要使用厂商内部 Token。

### 6.3 文件交接

任务文件位于：

```text
runs/bridge/<project_id>/inbox/      任务
runs/bridge/<project_id>/outbox/     客户端写回的结果
runs/bridge/<project_id>/quarantine/ 非法或过期结果
```

客户端只应在授权工作区内读写这些目录。非法结果会被隔离，不会自动应用。

## 7. 研究问答

右侧 **研究问答** 面板是只读结构化助手：

- 查询项目状态、当前最优、失败原因、预算、评估可靠性、下一步；
- 只读 SQLite，不调用模型，不执行命令；
- 需要执行操作时，仍走正常的控制/审批流程。

可输入：

- “当前最优方案是什么？”
- “为什么失败？”
- “预算还剩多少？”
- “评估可靠吗？”
- “下一步做什么？”

## 8. 资源监控与 GPU 测试

**资源监控**：

- CPU、内存、磁盘、GPU 利用率、显存、温度、功耗；
- 遥测缺失显示“不可用”，不填零；
- **运行内核测试**：真实 PTX 向量加法内核；
- **OOM 探测**：受监督地申请超过显存的显存，验证 OOM 处理；只在明确确认后运行。

GPU 实验默认全局串行，预留 1 GiB 显存；当前 Demo 不使用 GPU。

## 9. 设置与管理

**设置**：

- 修改密码；
- 创建某端专用 Worker Token（只显示一次）；
- 审批预算/实验申请；
- 查看主机信息与审计日志。

## 10. 命令行（辅助）

```powershell
cd "D:\Auto Research\auto-research"

# 诊断
.\.venv\Scripts\python.exe -m auto_research.cli doctor

# 启动 API + Worker
.\start.ps1

# 项目控制
.\.venv\Scripts\python.exe -m auto_research.cli status
.\.venv\Scripts\python.exe -m auto_research.cli run --project <项目ID>
.\.venv\Scripts\python.exe -m auto_research.cli pause --project <项目ID>
.\.venv\Scripts\python.exe -m auto_research.cli resume --project <项目ID>
.\.venv\Scripts\python.exe -m auto_research.cli stop --project <项目ID>

# 报告与复现
.\.venv\Scripts\python.exe -m auto_research.cli report --project <项目ID>
.\.venv\Scripts\python.exe -m auto_research.cli reproduce --run <run_id>

# 备份
.\.venv\Scripts\python.exe scripts\backup_db.py
```

## 11. 当前限制（必须知道）

1. **H01–H03 三端 MCP 领取往返均已完成（nonce 匹配）；千问工作的文件交接也已完成；自动触发（H04）仍未验证**。
2. **自动触发（H04）未验证**：没有把“进程运行中”伪装成“可自动派发”。
3. **Prompt 优化 Demo 处于 BLOCKED**：缺已验证 Harness 与受保护模型评估器，系统不生成假响应。
4. **没有 Docker/WSL**：任意候选代码执行被禁用；当前只执行数据型候选。
5. **局域网第二设备验收未完成**：本机接口已实测，手机/平板需要你实际接入验证。
6. **HTTPS 未配置**：长期局域网使用建议加反向代理并开启 Secure Cookie。
7. **Token 计量**：不透明桌面端任务只能记录次数、时长与客户端自报，无法保证精确上限。

## 12. 常见问题

| 现象 | 处理 |
| --- | --- |
| 打不开 8080 | 确认服务已启动；`Invoke-RestMethod http://127.0.0.1:8080/api/health` |
| Worker 离线 | 查看 `runs/logs/worker.out`；同一数据目录只能有一个 Worker |
| 登录 403 | 刷新页面重新获取 CSRF Token |
| 报告不更新 | 点击报告页“重新生成”；报告始终从数据库生成 |
| 局域网不可达 | 检查是否用 `-Lan` 启动、防火墙专用网络规则、IP 是否正确 |
| GPU 显示不可用 | 检查 `nvidia-smi`；界面不会用 0 冒充 |
| 智能体一直等待 | 说明还没有客户端领取；导入结果或完成 MCP 配置 |

更多技术说明见 `README.md`、`docs/ARCHITECTURE.md`、`docs/HARNESS_CAPABILITIES.md`、
`docs/TEST_REPORT.md`。
## 13. 智能导入 Markdown（V3）

1. 打开「研究项目 → 新建项目」，在创建方式中选择「导入模式」。
2. 先上传研究协议 Markdown（可附加 research.yaml / evaluation_spec.yaml / dataset_manifest.json / resource_budget.yaml），不需要先填写研究名称、类型、问题或目标。
3. 解析会自动进行：文档结构 → 显式字段 → Harness 语义解析（可选）→ 配置合并 → Schema/语义校验 → 冲突检测 → 研究草稿。
4. 在「字段审核」中查看字段状态与来源行号；默认只显示待处理字段，可切换「全部字段 / 冲突 / 缺失 / 高风险」。
   - 「待确认」字段可以接受建议、拒绝或编辑；
   - 「待准备」资源会生成准备任务（数据集生成器、Baseline、Evaluator 等）；
   - 「缺失」字段不会被系统虚构。
5. 确认研究协议后，配置会自动填充到「研究协议」步骤；继续审核资源预算并运行预检。
6. 原始 Markdown 保存在 `source/<文件名>`，同时生成 `import_report.json` 与 `field_provenance.json`。

注意：未审核确认前不会写入研究协议；未通过预检不得启动正式实验。重新导入会保留已确认字段，并在差异中标记 `locked`。协议冻结后不能直接重新导入，需要新建项目或新协议版本。

## 14. 删除项目与回收站

1. 在「研究项目」列表中，项目卡片右上角的垃圾桶按钮可以删除项目；项目详情页的「设置」页也提供「删除项目」按钮。
2. 删除采用**可恢复的回收站**机制：项目、实验、证据、文档和导入记录不会被永久删除，只会从默认项目列表隐藏。
3. 运行中的项目不能直接删除；请先停止或取消研究。
4. 点击页面右上角的「回收站」查看已删除项目，点击「恢复」即可重新出现在项目列表。
5. 该操作会写入审计日志（`project_delete` / `project_restore`）和事件流。
