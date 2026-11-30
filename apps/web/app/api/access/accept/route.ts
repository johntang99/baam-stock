import { NextResponse } from "next/server";

import { isFixture } from "@/lib/data/index";
import { acceptInvitation } from "@/lib/access";

export const dynamic = "force-dynamic";

// POST /api/access/accept (DP 3.10): a signed-in person without a role takes up the open invitation for their e-mail
// address. The server does it with the service role (access_accept) and writes the same role into the account's
// app_metadata; without SUPABASE_SERVICE_ROLE_KEY on the server it answers 503 (OQ-74). Fixture mode has no accounts.
export async function POST() {
  if (isFixture()) return NextResponse.json({ error: { code: "invalid", message: "no accounts in fixture mode" } }, { status: 400 });
  const r = await acceptInvitation();
  return NextResponse.json(r.body, { status: r.status, headers: { "cache-control": "no-store" } });
}
