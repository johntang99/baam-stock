import Link from "next/link";

import { NewOnboarding } from "@/components/OnboardingForms";
import { attempt, Empty, Failed } from "@/components/States";
import { DataError, ONBOARDING_STAGES, ROLE_RANK } from "@/lib/data/types";
import { STAGE_LABEL } from "@/lib/format";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";


// New-company onboarding list (DP 2.09-2.10; researcher+).
export default async function Onboarding({ searchParams }: { searchParams: SearchParams }) {
  const { db, viewer } = await pageContext(searchParams);
  if (ROLE_RANK[viewer.role] < ROLE_RANK.researcher)
    return <Failed error={new DataError("forbidden", "researcher+")} retry="/ops/onboarding" />;
  const r = await attempt(() => db.onboardings());
  return (
    <main>
      <h1>
        New company onboarding <span className="zh" lang="zh-CN">新公司接入</span>
      </h1>
      <NewOnboarding />
      <h2>Onboarding requests</h2>
      {!r.ok ? (
        <Failed error={r.error} retry="/ops/onboarding" />
      ) : r.data.length === 0 ? (
        <Empty>No onboarding requests yet.</Empty>
      ) : (
        <div className="table-wrap">
          <table data-testid="onboarding-table">
            <thead>
              <tr>
                <th>Ticker</th>
                <th>Target tier</th>
                <th>Stage</th>
                <th>Progress</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {r.data.map((o) => {
                const i = (ONBOARDING_STAGES as readonly string[]).indexOf(o.stage);
                return (
                  <tr key={o.onboarding_id}>
                    <td>
                      <Link href={`/ops/onboarding/${o.onboarding_id}`}>{o.ticker}</Link>
                    </td>
                    <td>{o.target_tier}</td>
                    <td>{STAGE_LABEL[o.stage] ?? o.stage}</td>
                    <td>{i >= 0 ? `${i + 1}/8` : "—"}</td>
                    <td>{o.blocked_reason ? <span className="badge bad">Blocked: {o.blocked_reason}</span> : <span className="badge">In progress</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
