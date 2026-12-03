"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export function PostButton({ url, label, testId, danger }: { url: string; label: string; testId: string; danger?: boolean }) {
  const router = useRouter();
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    const r = await fetch(url, { method: "POST" });
    if (!r.ok) setErr(((await r.json()).error?.message as string) ?? "Failed");
    router.refresh();
  }
  return (
    <>
      <button type="button" className={`small${danger ? " danger" : ""}`} onClick={go} data-testid={testId}>
        {label}
      </button>
      {err && <small className="error"> {err}</small>}
    </>
  );
}
