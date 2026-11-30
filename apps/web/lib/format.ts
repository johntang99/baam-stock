// Display helpers. Storage is UTC; pages show America/New_York (CLAUDE.md 时间规则).
const ET = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});
const ET_TIME = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hour12: false });

export function etDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET.format(d).replace(",", "")} ET`;
}

export function etTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET_TIME.format(d)} ET`;
}

const ET_SEC = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

/** hh:mm:ss ET (collection item times, DP 2.26). */
export function etSeconds(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : `${ET_SEC.format(d)} ET`;
}

export function pct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

export function pp(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}pp`;
}

export const QUALITY_LABEL: Record<string, string> = { ok: "正常", partial: "部分", stale: "陈旧", failed: "失败" };
export const STATUS_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  succeeded: "已完成",
  partial: "部分完成",
  failed: "失败",
  cancelled: "已取消",
  pending: "等待",
  skipped: "跳过",
  retry_wait: "等待重试",
  published: "已发布",
  settled: "已结算",
  abstained: "弃预测",
  unsettleable: "无法结算",
  awaiting_settlement: "待结算",
  awaiting_trigger: "等待触发",
  not_triggered: "未触发（不计命中率）",
  dead: "死信",
};
export const CLASS_LABEL: Record<string, string> = {
  outperform: "跑赢",
  flat: "持平",
  underperform: "跑输",
  closing_confirmed: "确认完成交割",
  termination_confirmed: "确认终止",
  license_confirmed: "确认获得许可",
  denial_confirmed: "确认被拒",
  no_confirmation: "截止前无公开确认",
};

// DC §3.4 event_milestones.milestone_type. An approval and a closing are different milestones (AC-44).
export const MILESTONE_LABEL: Record<string, string> = {
  agreement_signed: "签署协议",
  shareholder_vote: "股东投票",
  regulatory_filing: "提交监管申报",
  regulatory_clearance: "已获监管批准",
  closing: "完成交割",
  termination: "交易终止",
  complaint_filed: "起诉",
  hearing: "听证",
  order: "法院命令",
  verdict: "判决",
  appeal: "上诉",
  settlement: "和解",
  official_statement: "官方表态",
  proposed_rule: "规则草案",
  comment_period_end: "征求意见截止",
  rule_published: "规则发布",
  rule_effective: "规则生效",
  enforcement_action: "执法行动",
  license_applied: "申请许可",
  license_granted: "获得许可",
  license_denied: "许可被拒",
  shipment_confirmed: "确认出货",
  board_announcement: "董事会公告",
  guidance_update: "指引更新",
};
export const MILESTONE_STATUS_LABEL: Record<string, string> = {
  scheduled: "预计",
  occurred: "已发生",
  delayed: "推迟",
  cancelled: "取消",
};
export const TRACK_LABEL: Record<string, string> = {
  stock_reaction: "股价反应",
  event_outcome: "事件结果",
  conditional_scenario: "条件预测",
};
export const TARGET_LABEL: Record<string, string> = {
  tgt_regular_60m_v1: "60 分钟方向",
  tgt_regular_60m_move_v1: "60 分钟幅度",
  tgt_regular_to_close_v1: "至收盘",
  tgt_next_regular_session_v1: "下一交易时段",
  regular_60m: "60 分钟方向",
  regular_60m_move: "60 分钟幅度",
  regular_to_close: "至收盘",
  next_regular_session: "下一交易时段",
  event_outcome: "事件结果",
  tgt_close_1d_v1: "下 1 个交易日（收盘）",
  tgt_close_5d_v1: "5 个交易日（收盘）",
  tgt_close_20d_v1: "20 个交易日（收盘）",
  close_1d: "下 1 个交易日（收盘）",
  close_5d: "5 个交易日（收盘）",
  close_20d: "20 个交易日（收盘）",
};

export const label = (m: Record<string, string>, k: string | null | undefined): string => (k ? (m[k] ?? k) : "—");

// onboarding stages (MP §3 A)
export const STAGE_LABEL: Record<string, string> = {
  draft: "① 输入代码",
  profile_review: "② 档案审核",
  sources_configured: "③ 来源与基准",
  backfilling: "④ 历史回填",
  data_validated: "⑤ 数据校验",
  training: "⑥ 训练",
  shadow: "⑦ 影子",
  active: "⑧ 上线",
  blocked: "受阻",
  rejected: "已拒绝",
  paused: "暂停",
};

