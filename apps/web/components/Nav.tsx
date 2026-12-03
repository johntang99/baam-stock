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
          Monitor <span className="zh" lang="zh-CN">监控</span>
        </Link>
        <Link href="/predictions">
          Predictions <span className="zh" lang="zh-CN">预测</span>
        </Link>
        <Link href="/events">
          Events <span className="zh" lang="zh-CN">事件</span>
        </Link>
        <Link href="/replay">
          Replay <span className="zh" lang="zh-CN">回放</span>
        </Link>
        <Link href="/ops/run">
          Run <span className="zh" lang="zh-CN">运行</span>
        </Link>
        <Link href="/ops/onboarding">
          Onboarding <span className="zh" lang="zh-CN">接入</span>
        </Link>
        <Link href="/ops/sources">
          Sources <span className="zh" lang="zh-CN">数据源</span>
        </Link>
        <Link href="/ops/jobs">
          Jobs & alerts <span className="zh" lang="zh-CN">任务与告警</span>
        </Link>
        <Link href="/ops/milestones">
          Milestone review <span className="zh" lang="zh-CN">里程碑审核</span>
        </Link>
        <Link href="/admin">
          Research admin <span className="zh" lang="zh-CN">研发后台</span>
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
