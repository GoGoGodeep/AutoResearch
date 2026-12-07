const STATE_LABELS: Record<string, string> = {
  DRAFT: "草稿",
  SCOPING: "问题界定",
  DESIGNING: "协议设计",
  REVIEW_REQUIRED: "待协议审核",
  PREPARING: "研究准备",
  VALIDATING: "预检验证",
  READY: "就绪",
  BASELINING: "基线测量",
  RUNNING: "运行中",
  PLANNING: "规划中",
  WAITING_FOR_AGENT: "等待智能体",
  IMPLEMENTING: "实现中",
  EXECUTING: "执行中",
  EVALUATING: "评估中",
  VERIFYING: "验证中",
  DECIDING: "决策中",
  RECORDING: "记录中",
  PAUSING: "暂停中",
  PAUSED: "已暂停",
  RESUMING: "恢复中",
  RECONCILING: "状态对账",
  WAITING_APPROVAL: "等待审批",
  BLOCKED: "已阻塞",
  FINALIZING: "收尾中",
  COMPLETED: "已完成",
  STOPPED: "已停止",
  FAILED: "失败",
  QUEUED: "排队中",
  WAITING_FOR_HARNESS: "等待 Harness",
  CLAIMED: "已领取",
  LEASED_EXPIRED: "租约过期",
  NEEDS_REVIEW: "待复核",
  CANCELLED: "已取消",
  supported: "支持",
  refuted: "已否证",
  testing: "检验中",
  open: "待研究",
  provisional: "临时",
  verified: "已验证",
  empirical: "实证",
  final_verification: "最终验证",
};

const PHASE_LABELS: Record<string, string> = {
  created: "已创建",
  validated: "已校验",
  baseline_pending: "等待基线测量",
  baseline_ready: "基线已完成",
  experiment_cycle: "实验循环",
  paused_by_user: "用户暂停",
  pause_pending: "暂停中",
  resume_pending: "等待恢复",
  resumed: "已恢复",
  stopped: "已停止",
  completed: "已完成",
  finalizing: "最终验证中",
  reconciled: "已对账",
  reconciled_after_restart: "重启后对账",
  running_experiment: "执行实验",
  evaluation_complete: "评估完成",
  bootstrap_verified: "自助验证完成",
  decision_recorded: "决策已记录",
  memory_updated: "记忆已更新",
  harness_required: "需要已验证 Harness",
  worker_error: "工作进程错误",
  baseline_failed: "基线测量失败",
  builder_draft: "创建草稿",
  scoping: "问题界定",
  protocol_drafted: "协议草案",
  protocol_review: "协议审核",
  protocol_frozen: "协议已冻结",
  preparing_artifacts: "准备研究工件",
  preflight: "运行预检",
  preflight_passed: "预检通过",
  preflight_blocked: "预检阻塞",
  imported_protocol: "导入协议",
};

const DECISION_LABELS: Record<string, string> = {
  accept: "接受",
  accept_provisional: "临时接受",
  reject: "拒绝",
  investigate: "继续调查",
  retry: "重试",
};

const ROLE_LABELS: Record<string, string> = {
  hypothesis_generator: "假设生成",
  literature_researcher: "文献研究",
  experiment_planner: "实验规划",
  coding_agent: "编码实现",
  critic: "独立评审",
  report_writer: "报告撰写",
  prompt_optimizer: "Prompt 优化",
  research_planner: "研究规划",
  worker_selftest: "连通性自检",
};

const CAPABILITY_LABELS: Record<string, string> = {
  installation: "安装",
  version: "版本",
  process_running: "进程运行",
  cli_present: "CLI 存在",
  config_dir_present: "配置目录",
  mcp_pull: "MCP 领取",
  official_push: "官方派发",
  scheduled_pull: "定时领取",
  file_handoff: "文件交接",
  local_file_access: "本地文件访问",
  local_gpu_access: "本地 GPU 访问",
  cancel: "取消任务",
  usage_tokens: "Token 计量",
  non_interactive: "非交互运行",
};

const CAPABILITY_STATUS: Record<string, string> = {
  verified: "已验证",
  unverified: "未验证",
  unsupported: "不支持",
  blocked: "受阻",
};

const EVENT_LABELS: Record<string, string> = {
  PROJECT_CREATED: "项目已创建",
  PROJECT_STATE_CHANGED: "项目状态变化",
  RESEARCH_STARTED: "研究开始",
  RESEARCH_PAUSED: "研究暂停",
  RESEARCH_RESUMED: "研究恢复",
  RESEARCH_STOPPED: "研究停止",
  HYPOTHESIS_GENERATED: "假设已生成",
  EXPERIMENT_PLANNED: "实验已规划",
  EXPERIMENT_STARTED: "实验开始",
  EXPERIMENT_COMPLETED: "实验完成",
  EXPERIMENT_FAILED: "实验失败",
  EXPERIMENT_ACCEPTED: "实验被接受",
  EXPERIMENT_REJECTED: "实验被拒绝",
  FINDING_DISCOVERED: "发现已记录",
  AGENT_TASK_QUEUED: "任务已入队",
  AGENT_TASK_CLAIMED: "任务已领取",
  AGENT_TASK_COMPLETED: "任务已完成",
  AGENT_TASK_CANCELLED: "任务已取消",
  AGENT_TASK_FAILED: "任务失败",
  HARNESS_CONNECTED: "Harness 进程在线",
  HARNESS_DISCONNECTED: "Harness 进程离线",
  APPROVAL_REQUIRED: "需要审批",
  BUDGET_UPDATED: "预算已更新",
  GPU_RESOURCE_UPDATED: "GPU 资源更新",
  SYSTEM_WARNING: "系统提示",
  SYSTEM_ERROR: "系统错误",
  LEASE_EXPIRED: "租约过期",
  PROJECT_DRAFT: "项目草稿",
  PROJECT_COMPLETED: "项目完成",
  PROJECT_STOPPED: "项目停止",
  PROJECT_FAILED: "项目失败",
  PROJECT_DRAFT_SAVED: "草稿已保存",
  PLANNER_PLAN_GENERATED: "研究方案已生成",
  PLANNER_TASK_QUEUED: "规划任务已提交 Harness",
  PLANNER_BLOCKED: "规划通道不可用",
  PLANNER_PLAN_APPLIED: "研究方案已应用",
  PROTOCOL_REVIEW_SUBMITTED: "协议已提交审核",
  PROTOCOL_FROZEN: "研究协议已冻结",
  PREFLIGHT_COMPLETED: "预检完成",
  PREPARATION_STARTED: "研究准备开始",
  PREPARATION_BASELINE_MEASURED: "准备阶段基线已测量",
  PREPARATION_COMPLETED: "研究准备完成",
  PREPARATION_BLOCKED: "研究准备被阻塞",
  RESEARCH_DOCUMENTS_GENERATED: "研究工件已生成",
  RESEARCH_DOCUMENT_EDITED: "研究工件已编辑",
  RESEARCH_DOCUMENT_SYNCED: "研究工件已同步",
  RESEARCH_IMPORTED: "研究配置已导入",
  RESEARCH_CANCELLED: "研究已取消",
};

export function stateLabel(state: string | null | undefined): string {
  if (!state) return "—";
  return STATE_LABELS[state] || state;
}

export function phaseLabel(phase: string | null | undefined): string {
  if (!phase) return "—";
  return PHASE_LABELS[phase] || phase;
}

export function decisionLabel(decision: string | null | undefined): string {
  if (!decision) return "—";
  return DECISION_LABELS[decision] || decision;
}

export function roleLabel(role: string | null | undefined): string {
  if (!role) return "—";
  return ROLE_LABELS[role] || role;
}

export function capabilityLabel(cap: string): string {
  return CAPABILITY_LABELS[cap] || cap.replaceAll("_", " ");
}

export function capabilityStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return CAPABILITY_STATUS[status] || status;
}

export function findingStatusLabel(status: string | null | undefined): string {
  const m: Record<string, string> = { verified: "已验证", provisional: "临时", refuted: "已反驳", supported: "支持" };
  return status ? m[status] || status : "—";
}

export function hypothesisStatusLabel(status: string | null | undefined): string {
  const m: Record<string, string> = { supported: "支持", refuted: "已否证", testing: "检验中", open: "待研究" };
  return status ? m[status] || status : "—";
}

export function findingKindLabel(kind: string | null | undefined): string {
  const m: Record<string, string> = { empirical: "实证", literature: "文献", theoretical: "理论" };
  return kind ? m[kind] || kind : "—";
}

export function memoryKindLabel(kind: string | null | undefined): string {
  const m: Record<string, string> = { semantic: "语义", failure: "失败", episodic: "事件", strategic: "策略" };
  return kind ? m[kind] || kind : "—";
}

export function experimentName(name: string | null | undefined): string {
  if (!name) return "—";
  return name
    .replace(/^Experiment (\d+): /, "实验 $1：")
    .replace("Holdout final verification", "Holdout 最终验证");
}

export function eventLabel(type: string | null | undefined): string {
  if (!type) return "—";
  return EVENT_LABELS[type] || type;
}

export function roleName(role: string | null | undefined): string {
  if (role === "admin") return "管理员";
  if (role === "viewer") return "只读";
  return role || "—";
}
