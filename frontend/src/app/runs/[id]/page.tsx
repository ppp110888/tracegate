"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { DecisionBadge, LevelBadge, RunStatusBadge } from "@/components/Badge";
import { EvidenceDrawer } from "@/components/EvidenceDrawer";
import { MatrixTable } from "@/components/MatrixTable";
import { ApiError, api, postJson } from "@/lib/api";
import { VERDICT_LABEL, formatDuration, formatTime, shortSha } from "@/lib/format";
import type { Finding, MeResponse, RunDetail } from "@/lib/types";

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const runId = Number(params.id);
  const router = useRouter();
  const [me, setMe] = useState<MeResponse | null>(null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState("");
  const [executing, setExecuting] = useState(false);
  const [selectedFinding, setSelectedFinding] = useState<Finding | null>(null);

  const load = useCallback(async () => {
    try {
      const [meData, runData] = await Promise.all([
        api<MeResponse>("/api/auth/me"),
        api<RunDetail>(`/api/gate-runs/${runId}`),
      ]);
      setMe(meData);
      setRun(runData);
      setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "加载失败");
    }
  }, [runId, router]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!run || !["queued", "running"].includes(run.status)) {
      return;
    }
    const timer = window.setInterval(() => {
      void load();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [run, load]);

  async function handleExecute() {
    setExecuting(true);
    setError("");
    try {
      const result = await postJson<RunDetail>(`/api/gate-runs/${runId}/run`, {});
      setRun(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行失败");
    } finally {
      setExecuting(false);
    }
  }

  async function handleLogout() {
    await postJson("/api/auth/logout", {});
    router.push("/login");
  }

  if (!run) {
    return (
      <main>
        <AppHeader login={me?.user.login} onLogout={handleLogout} />
        {error ? <p className="text-sm text-rose-400">{error}</p> : <p className="text-sm text-slate-400">加载中…</p>}
      </main>
    );
  }

  const summary = run.summary ?? {};
  const findings = run.findings ?? [];
  const probes = run.probes ?? [];
  const matrix = run.matrix ?? [];
  const blocking = summary.findings?.block ?? 0;
  const warning = summary.findings?.warn ?? 0;

  return (
    <main>
      <AppHeader login={me?.user.login} onLogout={handleLogout} />
      <div className="mb-5">
        <Link href={`/repos/${run.repo_id}`} className="text-sm text-slate-400 hover:text-white">
          ← 返回仓库
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-semibold text-white">闸门运行 #{run.id}</h1>
          <RunStatusBadge status={run.status} />
          <DecisionBadge decision={run.decision} />
          <span className="font-mono text-xs text-slate-500">
            {shortSha(run.base_sha)} → {shortSha(run.head_sha)}
          </span>
        </div>
        {run.error ? <p className="mt-2 text-sm text-rose-400">{run.error}</p> : null}
      </div>

      {error ? (
        <div className="mb-4 rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
          {error}
        </div>
      ) : null}

      {run.status === "queued" ? (
        <div className="mb-5 flex items-center gap-3 rounded-md border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
          <span>任务已排队，等待执行。</span>
          <button type="button" className="btn py-1.5" onClick={handleExecute} disabled={executing}>
            {executing ? "执行中…" : "立即执行"}
          </button>
        </div>
      ) : null}
      {run.status === "running" ? (
        <div className="mb-5 rounded-md border border-sky-500/30 bg-sky-500/10 px-4 py-3 text-sm text-sky-200">
          正在执行，页面会自动刷新…
        </div>
      ) : null}

      <section className="panel mb-6 grid gap-4 p-5 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">需求条目</div>
          <div className="mt-1 text-lg text-slate-100">{summary.requirements_checked ?? matrix.length}</div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">阻断 / 警告</div>
          <div className="mt-1 text-lg text-slate-100">
            <span className="text-rose-300">{blocking}</span> / <span className="text-amber-300">{warning}</span>
          </div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">改动文件 / 符号</div>
          <div className="mt-1 text-lg text-slate-100">
            {summary.files_changed ?? 0} / {summary.changed_symbols ?? 0}
          </div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">耗时 / 成本</div>
          <div className="mt-1 text-sm text-slate-100">
            {formatDuration(summary.duration_ms)} · ${(run.cost_usd ?? 0).toFixed(4)}
          </div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">测试套件退出码</div>
          <div className="mt-1 text-sm text-slate-100">{summary.suite_exit ?? "-"}</div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">模型</div>
          <div className="mt-1 text-sm text-slate-100">{run.model ?? "-"}</div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">tokens</div>
          <div className="mt-1 text-sm text-slate-100">{run.tokens ?? 0}</div>
        </div>
        <div>
          <div className="text-xs uppercase tracking-wide text-slate-500">完成时间</div>
          <div className="mt-1 text-sm text-slate-100">{formatTime(run.finished_at ?? run.created_at)}</div>
        </div>
      </section>

      {run.pr ? (
        <section className="panel mb-6 p-5">
          <div className="mb-2 flex items-center gap-2 text-sm">
            <span className="font-medium text-slate-100">
              {run.pr.number ? `PR #${run.pr.number}` : "PR"} {run.pr.title}
            </span>
            {run.pr.author ? <span className="text-xs text-slate-500">by {run.pr.author}</span> : null}
          </div>
          {run.pr.body ? (
            <pre className="whitespace-pre-wrap rounded-md border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-300">
              {run.pr.body}
            </pre>
          ) : null}
        </section>
      ) : null}

      <section className="panel mb-6 p-5">
        <h2 className="mb-4 text-base font-semibold text-white">需求追溯矩阵</h2>
        <MatrixTable rows={matrix} />
      </section>

      <section className="panel mb-6 p-5">
        <h2 className="mb-1 text-base font-semibold text-white">检查发现</h2>
        <p className="mb-4 text-xs text-slate-500">点击任意一项查看证据与探针代码。</p>
        {findings.length === 0 ? (
          <p className="text-sm text-slate-500">没有发现任何问题。</p>
        ) : (
          <ul className="space-y-2">
            {findings.map((finding) => (
              <li key={finding.id}>
                <button
                  type="button"
                  onClick={() => setSelectedFinding(finding)}
                  className="w-full rounded-md border border-slate-800 bg-slate-950/60 p-3 text-left transition hover:border-slate-600"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <LevelBadge level={finding.level} verdict={finding.verdict} />
                    <span className="font-mono text-xs text-slate-400">{finding.kind}</span>
                    {finding.requirement_key ? (
                      <span className="font-mono text-xs text-emerald-300">{finding.requirement_key}</span>
                    ) : null}
                    <span className="text-sm text-slate-100">{finding.title}</span>
                  </div>
                  {finding.file ? (
                    <div className="mt-1 font-mono text-xs text-slate-500">
                      {finding.file}
                      {finding.line_start ? `:${finding.line_start}` : ""}
                      {finding.symbol ? ` · ${finding.symbol}` : ""}
                    </div>
                  ) : null}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel p-5">
        <h2 className="mb-1 text-base font-semibold text-white">探针差分验证</h2>
        <p className="mb-4 text-xs text-slate-500">
          同一探针分别在 base 与 head 上运行：base 失败 / head 通过 = 验证；base 通过 / head 失败 = 回归；两边都失败 = 未满足。
        </p>
        {probes.length === 0 ? (
          <p className="text-sm text-slate-500">本次运行没有生成探针。</p>
        ) : (
          <ul className="space-y-3">
            {probes.map((probe) => (
              <li key={probe.id} className="rounded-md border border-slate-800 bg-slate-950/60 p-3">
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <span className="font-mono text-slate-200">{probe.filename}</span>
                  <span className="font-mono text-slate-400">
                    base={probe.base_exit} head={probe.head_exit}
                  </span>
                  <span className="rounded border border-slate-700 px-2 py-0.5 text-slate-300">
                    {VERDICT_LABEL[probe.verdict] ?? probe.verdict}
                  </span>
                </div>
                <details className="mt-2">
                  <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-200">查看探针源码</summary>
                  <pre className="mt-2 overflow-x-auto rounded bg-slate-900 p-3 text-xs text-slate-200">
                    {probe.content}
                  </pre>
                </details>
              </li>
            ))}
          </ul>
        )}
      </section>

      <EvidenceDrawer finding={selectedFinding} probes={probes} onClose={() => setSelectedFinding(null)} />
    </main>
  );
}
