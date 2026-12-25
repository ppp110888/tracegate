"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { DecisionBadge, RunStatusBadge } from "@/components/Badge";
import { ApiError, api, postJson } from "@/lib/api";
import { formatTime, shortSha } from "@/lib/format";
import type { MeResponse, RepoSummary, RunListItem } from "@/lib/types";

export default function DashboardPage() {
  const router = useRouter();
  const [me, setMe] = useState<MeResponse | null>(null);
  const [repos, setRepos] = useState<RepoSummary[]>([]);
  const [runs, setRuns] = useState<RunListItem[]>([]);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ full_name: "", clone_path: "", default_branch: "main" });
  const [creating, setCreating] = useState(false);

  const load = useCallback(async () => {
    try {
      const [meData, reposData, runsData] = await Promise.all([
        api<MeResponse>("/api/auth/me"),
        api<{ repos: RepoSummary[] }>("/api/repos"),
        api<{ runs: RunListItem[] }>("/api/gate-runs"),
      ]);
      setMe(meData);
      setRepos(reposData.repos);
      setRuns(runsData.runs);
      setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "加载失败");
    }
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleCreateRepo(event: React.FormEvent) {
    event.preventDefault();
    setCreating(true);
    setError("");
    try {
      await postJson("/api/repos", form);
      setForm({ full_name: "", clone_path: "", default_branch: "main" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建仓库失败");
    } finally {
      setCreating(false);
    }
  }

  async function handleLogout() {
    await postJson("/api/auth/logout", {});
    router.push("/login");
  }

  const repoName = (id: number) => repos.find((repo) => repo.id === id)?.full_name ?? `repo#${id}`;

  return (
    <main>
      <AppHeader login={me?.user.login} onLogout={handleLogout} />
      {error ? (
        <div className="mb-4 rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
          {error}
        </div>
      ) : null}

      <section className="mb-8 grid gap-6 lg:grid-cols-3">
        <div className="panel p-5 lg:col-span-2">
          <h1 className="mb-1 text-lg font-semibold text-white">仓库</h1>
          <p className="mb-4 text-sm text-slate-400">登记本地 Git 仓库，上传需求文档后即可发起闸门检查。</p>
          {repos.length === 0 ? (
            <p className="text-sm text-slate-500">还没有仓库，先在右侧登记一个。</p>
          ) : (
            <ul className="space-y-3">
              {repos.map((repo) => (
                <li key={repo.id} className="rounded-md border border-slate-800 bg-slate-950/60 p-4">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <Link href={`/repos/${repo.id}`} className="font-medium text-slate-100 hover:text-emerald-300">
                        {repo.full_name}
                      </Link>
                      <div className="mt-1 font-mono text-xs text-slate-500">{repo.clone_path}</div>
                    </div>
                    <div className="flex items-center gap-2 text-xs text-slate-400">
                      <span>需求文档 {repo.document_count}</span>
                      <Link href={`/repos/${repo.id}`} className="btn-secondary py-1">
                        进入
                      </Link>
                    </div>
                  </div>
                  {repo.latest_runs.length > 0 ? (
                    <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                      {repo.latest_runs.map((run) => (
                        <Link
                          key={run.id}
                          href={`/runs/${run.id}`}
                          className="flex items-center gap-1.5 rounded border border-slate-800 bg-slate-900 px-2 py-1 hover:border-slate-600"
                        >
                          <span className="font-mono text-slate-400">#{run.id}</span>
                          <DecisionBadge decision={run.decision} />
                        </Link>
                      ))}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="panel p-5">
          <h2 className="mb-3 text-base font-semibold text-white">登记仓库</h2>
          <form onSubmit={handleCreateRepo} className="space-y-3">
            <div>
              <label className="label" htmlFor="full_name">
                仓库名
              </label>
              <input
                id="full_name"
                className="input"
                placeholder="demo/shop"
                value={form.full_name}
                onChange={(event) => setForm({ ...form, full_name: event.target.value })}
                required
              />
            </div>
            <div>
              <label className="label" htmlFor="clone_path">
                本地路径
              </label>
              <input
                id="clone_path"
                className="input"
                placeholder="C:\path\to\repo"
                value={form.clone_path}
                onChange={(event) => setForm({ ...form, clone_path: event.target.value })}
                required
              />
            </div>
            <div>
              <label className="label" htmlFor="default_branch">
                默认分支
              </label>
              <input
                id="default_branch"
                className="input"
                value={form.default_branch}
                onChange={(event) => setForm({ ...form, default_branch: event.target.value })}
              />
            </div>
            <button type="submit" className="btn w-full" disabled={creating}>
              {creating ? "登记中…" : "登记"}
            </button>
          </form>
        </div>
      </section>

      <section className="panel p-5">
        <h2 className="mb-3 text-base font-semibold text-white">最近的闸门运行</h2>
        {runs.length === 0 ? (
          <p className="text-sm text-slate-500">还没有运行记录。</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-slate-800 text-xs uppercase tracking-wide text-slate-400">
                  <th className="py-2 pr-4">编号</th>
                  <th className="py-2 pr-4">仓库</th>
                  <th className="py-2 pr-4">范围</th>
                  <th className="py-2 pr-4">状态</th>
                  <th className="py-2 pr-4">判定</th>
                  <th className="py-2">时间</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.id} className="border-b border-slate-800/60 hover:bg-slate-900/60">
                    <td className="py-2 pr-4 font-mono text-xs">
                      <Link href={`/runs/${run.id}`} className="text-emerald-300 hover:underline">
                        #{run.id}
                      </Link>
                    </td>
                    <td className="py-2 pr-4 text-slate-300">{repoName(run.repo_id)}</td>
                    <td className="py-2 pr-4 font-mono text-xs text-slate-400">
                      {shortSha(run.base_sha)} → {shortSha(run.head_sha)}
                    </td>
                    <td className="py-2 pr-4">
                      <RunStatusBadge status={run.status} />
                    </td>
                    <td className="py-2 pr-4">
                      <DecisionBadge decision={run.decision} />
                    </td>
                    <td className="py-2 text-xs text-slate-400">{formatTime(run.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}
