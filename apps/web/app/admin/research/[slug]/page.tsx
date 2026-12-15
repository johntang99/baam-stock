import Link from "next/link";
import { notFound } from "next/navigation";

import { AdminNav } from "@/components/AdminNav";
import { Markdown } from "@/components/Markdown";
import { denied } from "@/lib/admin-page";
import { pageContext, type SearchParams } from "@/lib/page";
import { researchDoc } from "@/lib/research-docs";

export const dynamic = "force-dynamic";

// One research document, rendered from its Markdown in docs/research (researcher+).
export default async function ResearchDoc({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: SearchParams;
}) {
  const { slug } = await params;
  const { viewer } = await pageContext(searchParams);
  const no = denied(viewer, `/admin/research/${slug}`);
  if (no) return no;
  const doc = researchDoc(slug);
  if (!doc) notFound();
  return (
    <main>
      <AdminNav current="/admin/research" />
      <p className="muted">
        <Link href="/admin/research">← Research documents</Link> · <code>{doc.path}</code> · updated {doc.updated} · not
        investment advice
      </p>
      <Markdown source={doc.source} />
    </main>
  );
}
