import type { Finding, Probe } from "@/lib/types";
import { LevelBadge } from "./Badge";

function asString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

export function EvidenceDrawer({
  finding,
  probes,
  onClose,
}: {
  finding: Finding | null;
  probes: Probe[];
  onClose: () => void;
}) {
  if (!finding) {
    return null;
  }
  const evidence = finding.evidence ?? {};
  const probeName = asString(evidence.probe);
  const probe =
    probes.find((item) => item.finding_id === finding.id) ??
    (probeName ? probes.find((item) => item.filename === probeName) : undefined);
  const probeSource = asString(evidence.probe_source) ?? probe?.content ?? null;
  const baseOutput = asString(evidence.base_output);
  const headOutput = asString(evidence.head_output);
  const location = finding.file
    ? `${finding.file}${finding.line_start ? `:${finding.line_start}` : ""}`
    : null;

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/60" onClick={onClose}>
      <aside
        className="h-full w-full max-w-xl overflow-y-auto border-l border-slate-800 bg-slate-950 p-6 shadow-2xl"
        data-testid="evidence-drawer"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <LevelBadge level={finding.level} verdict={finding.verdict} />
              <span className="font-mono text-xs text-slate-400">{finding.kind}</span>
            </div>
            <h2 className="text-base font-semibold text-slate-100">{finding.title}</h2>
          </div>
          <button type="button" className="btn-secondary py-1.5" onClick={onClose}>
            关闭
          </button>
        </div>

        {finding.detail ? <p className="mb-4 text-sm text-slate-300">{finding.detail}</p> : null}

        <dl className="mb-6 grid grid-cols-2 gap-3 text-xs">
          <div>
            <dt className="text-slate-500">需求条目</dt>
            <dd className="font-mono text-slate-200">{finding.requirement_key ?? "-"}</dd>
          </div>
          <div>
            <dt className="text-slate-500">符号</dt>
            <dd className="font-mono text-slate-200">{finding.symbol ?? "-"}</dd>
          </div>
          <div>
            <dt className="text-slate-500">位置</dt>
            <dd className="font-mono text-slate-200">{location ?? "-"}</dd>
          </div>
          <div>
            <dt className="text-slate-500">探针</dt>
            <dd className="font-mono text-slate-200">{probe?.filename ?? probeName ?? "-"}</dd>
          </div>
        </dl>

        {probe ? (
          <div className="mb-6 grid grid-cols-3 gap-3 rounded-md border border-slate-800 bg-slate-900/60 p-3 text-xs">
            <div>
              <div className="text-slate-500">base 退出码</div>
              <div className="font-mono text-slate-100">{probe.base_exit}</div>
            </div>
            <div>
              <div className="text-slate-500">head 退出码</div>
              <div className="font-mono text-slate-100">{probe.head_exit}</div>
            </div>
            <div>
              <div className="text-slate-500">探针结论</div>
              <div className="font-mono text-slate-100">{probe.verdict}</div>
            </div>
          </div>
        ) : null}

        {probeSource ? (
          <section className="mb-6">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">探针源码</h3>
            <pre className="overflow-x-auto rounded-md border border-slate-800 bg-slate-900 p-3 text-xs text-slate-200">
              {probeSource}
            </pre>
          </section>
        ) : null}

        {baseOutput || headOutput ? (
          <section className="mb-6 grid gap-4">
            {baseOutput ? (
              <div>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">base 输出</h3>
                <pre className="overflow-x-auto rounded-md border border-slate-800 bg-slate-900 p-3 text-xs text-slate-300">
                  {baseOutput}
                </pre>
              </div>
            ) : null}
            {headOutput ? (
              <div>
                <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">head 输出</h3>
                <pre className="overflow-x-auto rounded-md border border-slate-800 bg-slate-900 p-3 text-xs text-slate-300">
                  {headOutput}
                </pre>
              </div>
            ) : null}
          </section>
        ) : null}

        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">原始证据</h3>
          <pre className="overflow-x-auto rounded-md border border-slate-800 bg-slate-900 p-3 text-xs text-slate-300">
            {JSON.stringify(evidence, null, 2)}
          </pre>
        </section>
      </aside>
    </div>
  );
}
