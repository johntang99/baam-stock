import Link from "next/link";
import { notFound } from "next/navigation";

import { RunProgress } from "@/components/RunProgress";
import { attempt, Failed } from "@/components/States";
import { SupplementCompare } from "@/components/SupplementCompare";
import { isFixture } from "@/lib/data";
import { pageContext, type SearchParams } from "@/lib/page";

export const dynamic = "force-dynamic";

// "Continue analysis" result (DP 2.29; D-48): the supplement run's progress, then before / after side by side.
export default async function Supplement({ params, searchParams }: { params: Promise<{ ticker: string; run_id: string }>; searchParams: SearchParams }) {
  const { ticker, run_id } = await params;
  const { db } = await pageContext(searchParams);
  const [vr, rr] = await Promise.all([attempt(() => db.supplement(run_id)), attempt(() => db.run(run_id))]);
  if (!vr.ok) return <Failed error={vr.error} retry={`/stock/${ticker}/supplement/${run_id}`} />;
  if (!vr.data) notFound();
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  return (
    <main>
      <p>
        <Link href={`/stock/${ticker}/collection`}>← ① Collection</Link>
      </p>
      <h1>
        {ticker}{" "}
        <small className="muted">
          Continue analysis · before vs after supplement <span className="zh" lang="zh-CN">继续分析</span>
        </small>
      </h1>
      <p className="muted">
        Supplement run <code>{run_id}</code> · based on <code>{vr.data.run.base_run_id ?? "—"}</code>
      </p>
      {rr.ok && rr.data && <RunProgress initial={rr.data} realtime={!isFixture() && url && key ? { url, key } : null} />}
      <SupplementCompare ticker={ticker} initial={vr.data} />
    </main>
  );
}
