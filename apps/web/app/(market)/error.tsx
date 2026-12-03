"use client";

export default function MarketError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div className="state failed" role="alert" data-testid="state-error">
      <strong>Page error</strong>
      <p>Something went wrong while rendering this page. Published data is not affected.</p>
      <button type="button" onClick={reset}>
        Retry
      </button>
    </div>
  );
}
