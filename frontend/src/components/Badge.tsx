import type { ReactNode } from "react";

type Tone = "emerald" | "rose" | "amber" | "slate" | "sky" | "violet";

const TONES: Record<Tone, string> = {
  emerald: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
  rose: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  amber: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  slate: "border-slate-600/60 bg-slate-800/60 text-slate-300",
  sky: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  violet: "border-violet-500/40 bg-violet-500/10 text-violet-300",
};

export function Badge({
  tone = "slate",
  children,
  title,
}: {
  tone?: Tone;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

export function DecisionBadge({ decision }: { decision: string | null }) {
  if (!decision) {
    return <Badge tone="slate">待判定</Badge>;
  }
  if (decision === "blocked") {
    return <Badge tone="rose">已阻断</Badge>;
  }
  return <Badge tone="emerald">已通过</Badge>;
}

export function RunStatusBadge({ status }: { status: string }) {
  const tone: Tone = status === "completed" ? "sky" : status === "failed" ? "rose" : status === "running" ? "amber" : "slate";
  const label: Record<string, string> = {
    queued: "排队中",
    running: "执行中",
    completed: "已完成",
    failed: "失败",
  };
  return <Badge tone={tone}>{label[status] ?? status}</Badge>;
}

export function LevelBadge({ level, verdict }: { level: string; verdict: string }) {
  const tone: Tone = verdict === "block" ? "rose" : verdict === "warn" ? "amber" : "slate";
  return (
    <Badge tone={tone}>
      {level} · {verdict === "block" ? "阻断" : verdict === "warn" ? "警告" : verdict}
    </Badge>
  );
}

export function MatrixStatusBadge({ status }: { status: string }) {
  const tone: Tone = status === "verified" || status === "implemented" ? "emerald" : status === "missing" ? "rose" : "amber";
  return <Badge tone={tone}>{status}</Badge>;
}
