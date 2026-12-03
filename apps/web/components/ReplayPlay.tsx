"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

// ▶ Play for the replay stepper: restarts from step 1 and advances one step every 1.2 s up to the last step.
export function ReplayPlay({ href, step, last }: { href: string; step: number; last: number }) {
  const router = useRouter();
  const [playing, setPlaying] = useState(false);
  const restarted = useRef(false); // true once the step-1 page has rendered after pressing Play
  useEffect(() => {
    if (!playing) return;
    if (!restarted.current) {
      if (step !== 1) return; // still on the old page: wait for the navigation to step 1
      restarted.current = true;
    }
    if (step >= last) {
      setPlaying(false);
      return;
    }
    const t = setTimeout(() => router.push(`${href}?step=${step + 1}`, { scroll: false }), 1200);
    return () => clearTimeout(t);
  }, [playing, step, last, href, router]);
  return (
    <button
      type="button"
      className="btn sm"
      data-testid="replay-play"
      onClick={() => {
        restarted.current = false;
        setPlaying(true);
        router.push(`${href}?step=1`, { scroll: false });
      }}
      disabled={playing}
    >
      {playing ? "Playing…" : "▶ Play"}
    </button>
  );
}
