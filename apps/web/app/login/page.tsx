"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

// Sign-in (Supabase Auth, email + password). Roles are assigned by an admin in app_metadata (DC §10).
export default function Login() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    if (!url || !key) return setErr("Supabase is not configured");
    const { createBrowserClient } = await import("@supabase/ssr");
    const { error } = await createBrowserClient(url, key).auth.signInWithPassword({ email, password });
    if (error) return setErr("Sign-in failed: wrong email or password");
    router.push("/");
    router.refresh();
  }

  return (
    <main style={{ maxWidth: 360 }}>
      <h1>
        Sign in <span className="zh" lang="zh-CN">登录</span>
      </h1>
      <form onSubmit={submit} className="panel">
        <label>
          Email <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
        </label>
        <label>
          Password{" "}
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required autoComplete="current-password" />
        </label>
        {err && <p className="error" role="alert">{err}</p>}
        <button type="submit">Sign in</button>
      </form>
      <p className="muted">
        <small>Accounts and roles are granted by an admin; an account without a role sees no data.</small>
      </p>
    </main>
  );
}
