import Link from "next/link";

const TABS = [
  ["/admin", "Overview"],
  ["/admin/runs", "Training runs"],
  ["/admin/datasets", "Dataset diff"],
  ["/admin/models", "Parameter diff"],
  ["/admin/evaluations", "Evaluations"],
  ["/admin/shadow", "Shadow tests"],
  ["/admin/approvals", "Approvals & rollback"],
  ["/admin/fva", "Forecast vs actual"],
  ["/admin/accuracy", "Daily accuracy"],
  ["/admin/access", "Visibility & accounts"],
  ["/admin/audit", "Audit & compliance"],
  ["/admin/signals", "Trade signals"],
  ["/admin/research", "Research"],
] as const;

// Research admin tabs (MP §2.2: training runs → dataset diff → parameter diff → evaluations → shadow tests → approval →
// deploy & rollback; DP 3.10-3.15: forecast vs actual, visibility & accounts, audit & compliance)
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
      <span className="badge warn">Example metrics are synthetic · not validated</span>
    </p>
  );
}
