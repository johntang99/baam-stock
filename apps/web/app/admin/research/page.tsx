import Link from "next/link";

import { AdminNav } from "@/components/AdminNav";
import { denied } from "@/lib/admin-page";
import { pageContext, type SearchParams } from "@/lib/page";
import { RESEARCH_DOCS } from "@/lib/research-docs";

export const dynamic = "force-dynamic";

// Research admin · documents (docs/research): internal research notes, researcher+ only. Not investment advice.
export default async function Research({ searchParams }: { searchParams: SearchParams }) {
  const { viewer } = await pageContext(searchParams);
  const no = denied(viewer, "/admin/research");
  if (no) return no;
  return (
    <main>
      <AdminNav current="/admin/research" />
      <h1>Research documents</h1>
      <p className="muted">Internal research notes. Not investment advice.</p>
      <table data-testid="research-docs">
        <thead>
          <tr>
            <th>Document</th>
            <th>About</th>
            <th>Updated</th>
          </tr>
        </thead>
        <tbody>
          {RESEARCH_DOCS.map((d) => (
            <tr key={d.slug}>
              <td>
                <Link href={`/admin/research/${d.slug}`}>{d.title}</Link>
              </td>
              <td>{d.summary}</td>
              <td>{d.updated}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
