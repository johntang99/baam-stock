import Link from "next/link";

const TABS = [
  ["/admin", "总览"],
  ["/admin/runs", "训练任务"],
  ["/admin/datasets", "数据快照对比"],
  ["/admin/models", "参数对比"],
  ["/admin/evaluations", "验证总览"],
  ["/admin/shadow", "影子测试"],
  ["/admin/approvals", "审批与回滚"],
  ["/admin/fva", "预测对照"],
  ["/admin/access", "可见层级与账号"],
  ["/admin/audit", "审计与合规"],
  ["/admin/signals", "买卖信号"],
] as const;

// 研发后台 tabs (MP §2.2: 训练任务 → 数据快照对比 → 参数对比 → 验证总览 → 影子测试 → 审批 → 部署与回滚; DP 3.10-3.15:
// 预测对照, 可见层级与账号, 审计与合规)
export function AdminNav({ current }: { current: string }) {
  return (
    <p className="row" data-testid="admin-nav">
      {TABS.map(([href, label]) =>
        href === current ? (
          <strong key={href}>{label}</strong>
        ) : (
          <Link key={href} href={href}>
            {label}
          </Link>
        ),
      )}
      <span className="badge warn">示例指标均为合成数据 · 不代表已验证</span>
    </p>
  );
}
