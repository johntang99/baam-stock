import Link from "next/link";

import { ThemeToggle } from "@/components/ThemeToggle";
import type { Viewer } from "@/lib/data/types";

export function Nav({ viewer, synthetic }: { viewer: Viewer | null; synthetic: boolean }) {
  return (
    <header className="nav">
      <Link href="/" className="brand">
        baam-stock
      </Link>
      <nav>
        <Link href="/">
          Monitor
        </Link>
        <Link href="/predictions">
          Predictions
        </Link>
        <Link href="/events">
          Events
        </Link>
        <Link href="/replay">
          Replay
        </Link>
        <Link href="/ops/run">
          Run
        </Link>
        <Link href="/ops/onboarding">
          Onboarding
        </Link>
        <Link href="/ops/sources">
          Sources
        </Link>
        <Link href="/ops/jobs">
          Jobs & alerts
        </Link>
        <Link href="/ops/milestones">
          Milestone review
        </Link>
        <Link href="/admin">
          Research admin
        </Link>
      </nav>
      <span className="who">
        <ThemeToggle />
        {synthetic && <span className="badge warn" data-testid="synthetic-banner">Synthetic data · fictional</span>}
        {viewer ? <span className="badge">{viewer.role}</span> : <Link href="/login">Sign in</Link>}
      </span>
    </header>
  );
}
