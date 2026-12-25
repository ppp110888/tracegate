import type { MatrixRow } from "@/lib/types";
import { VERDICT_LABEL } from "@/lib/format";
import { MatrixStatusBadge } from "./Badge";

export function MatrixTable({ rows }: { rows: MatrixRow[] }) {
  if (rows.length === 0) {
    return <p className="text-sm text-slate-400">本次运行没有覆盖任何需求条目。</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm" data-testid="matrix-table">
        <thead>
          <tr className="border-b border-slate-800 text-xs uppercase tracking-wide text-slate-400">
            <th className="py-2 pr-4">条目</th>
            <th className="py-2 pr-4">需求</th>
            <th className="py-2 pr-4">状态</th>
            <th className="py-2 pr-4">实现定位</th>
            <th className="py-2 pr-4">验证证据</th>
            <th className="py-2">覆盖</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b border-slate-800/60 align-top">
              <td className="py-3 pr-4 font-mono text-xs text-emerald-300">{row.key}</td>
              <td className="py-3 pr-4">
                <div className="font-medium text-slate-100">{row.title}</div>
                {row.acceptance.length > 0 ? (
                  <ul className="mt-1 space-y-0.5 text-xs text-slate-400">
                    {row.acceptance.map((line) => (
                      <li key={line} className="font-mono">
                        {line}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </td>
              <td className="py-3 pr-4">
                <MatrixStatusBadge status={row.status} />
              </td>
              <td className="py-3 pr-4 font-mono text-xs text-slate-300">
                {row.candidate ? (
                  <>
                    <div>
                      {row.candidate.path}:{row.candidate.lineno}
                    </div>
                    <div className="text-slate-400">{row.candidate.symbol}</div>
                  </>
                ) : (
                  <span className="text-slate-500">-</span>
                )}
              </td>
              <td className="py-3 pr-4 text-xs text-slate-300">
                {row.probe_verdict ? (
                  <span>{VERDICT_LABEL[row.probe_verdict] ?? row.probe_verdict}</span>
                ) : (
                  <span className="text-slate-500">无探针</span>
                )}
                {row.reason ? <div className="mt-1 text-slate-500">{row.reason}</div> : null}
              </td>
              <td className="py-3 text-xs">
                {row.covered ? (
                  <span className="text-emerald-300">已覆盖</span>
                ) : (
                  <span className="text-amber-300">未覆盖</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
