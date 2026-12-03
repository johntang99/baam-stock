import Link from "next/link";

import { DataError } from "@/lib/data/types";

export function Loading({ what = "data" }: { what?: string }) {
  return (
    <div className="state loading" role="status" aria-live="polite" data-testid="state-loading">
      <span className="spinner" aria-hidden /> Loading {what}…
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return (
    <div className="state empty" data-testid="state-empty">
      {children}
    </div>
  );
}

/** Timeout and failure are shown differently: a timeout says the source was slow and offers a retry. */
export function Failed({ error, retry }: { error: unknown; retry: string }) {
  const timeout = error instanceof DataError && error.kind === "timeout";
  const forbidden = error instanceof DataError && error.kind === "forbidden";
  return (
    <div className="state failed" role="alert" data-testid={timeout ? "state-timeout" : "state-error"}>
      <strong>{timeout ? "Timed out" : forbidden ? "No access" : "Failed to load"}</strong>
      <p>
        {timeout
          ? "The data service did not respond in time. Published data is not affected."
          : forbidden
            ? "Your account role cannot view this content."
            : "Something went wrong reading the data. Try again later; if it keeps happening, check the Jobs & alerts page."}
      </p>
      {!forbidden && (
        <Link href={retry} className="button">
          Retry
        </Link>
      )}
    </div>
  );
}

export async function attempt<T>(fn: () => Promise<T>): Promise<{ ok: true; data: T } | { ok: false; error: unknown }> {
  try {
    return { ok: true, data: await fn() };
  } catch (error) {
    return { ok: false, error };
  }
}
