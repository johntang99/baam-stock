// Invitation acceptance on the server (DP 3.10; migration 0015 access_accept; OQ-74). Server-only: the service role
// key (SUPABASE_SERVICE_ROLE_KEY) is read from the server environment and never sent to the browser or logged.
// Flow: the signed-in user (no role yet) -> their open invitation by e-mail -> access_accept (service role) -> the
// same role and level written into the account's app_metadata (what the JWT carries; the grant row stays the
// authority, a revoke wins at once). Imported only by the route handler app/api/access/accept.
import { cookies } from "next/headers";

interface Result {
  status: number;
  body: unknown;
}

const err = (status: number, code: string, message: string): Result => ({ status, body: { error: { code, message } } });

export async function acceptInvitation(): Promise<Result> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const anon = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  const service = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!url || !anon) return err(503, "failure", "Supabase is not configured");
  if (!service) return err(503, "failure", "invitation acceptance is not configured on this server");
  const { createServerClient } = await import("@supabase/ssr");
  const { createClient } = await import("@supabase/supabase-js");
  const jar = await cookies();
  const user = createServerClient(url, anon, { cookies: { getAll: () => jar.getAll(), setAll: () => {} } });
  const { data } = await user.auth.getUser();
  const u = data.user;
  if (!u?.email) return err(401, "unauthenticated", "sign in first");
  const admin = createClient(url, service, { auth: { persistSession: false, autoRefreshToken: false } });
  const inv = await admin
    .from("access_invitations")
    .select("invitation_id")
    .eq("email", u.email.trim().toLowerCase())
    .is("accepted_at", null)
    .is("revoked_at", null)
    .limit(1);
  if (inv.error) return err(502, "failure", "could not read invitations");
  const id = (inv.data?.[0] as { invitation_id?: string } | undefined)?.invitation_id;
  if (!id) return err(403, "forbidden", "no open invitation for this address");
  const acc = await admin.rpc("access_accept", { p_invitation_id: id, p_user_id: u.id, p_email: u.email });
  if (acc.error) return err(400, "invalid", acc.error.message);
  const g = (acc.data as { grant_id: string; app_role: string; audience: string }[])[0];
  const upd = await admin.auth.admin.updateUserById(u.id, {
    app_metadata: { ...(u.app_metadata ?? {}), app_role: g.app_role, ...(g.app_role === "viewer" ? { app_audience: g.audience } : {}) },
  });
  if (upd.error) return err(502, "failure", "the grant is recorded but the account could not be updated; sign in again");
  return { status: 200, body: g };
}
