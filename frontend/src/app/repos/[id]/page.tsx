"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { Badge } from "@/components/Badge";
import { ApiError, api, postJson } from "@/lib/api";
import { formatTime } from "@/lib/format";
import type { Commit, MeResponse, RepoDetail, RequirementDoc } from "@/lib/types";

const DOC_TEMPLATE = `# 功能需求

## R1 导出时手机号脱敏
- 验收标准: mask_phone("13812345678") == "138****5678"

## R2 导出行为保持不变
- 验收标准: export_rows([1]) == [1]
`;

export default function RepoDetailPage() {
  const params = useParams<{ id: string }>();
  const repoId = Number(params.id);
  const router = useRouter();

  const [me, setMe] = useState<MeResponse | null>(null);
  const [repo, setRepo] = useState<RepoDetail | null>(null);
  const [commits, setCommits] = useState<Commit[]>([]);
  const [error, setError] = useState("");
  const [docForm, setDocForm] = useState({ title: "导出台账需求", content: DOC_TEMPLATE });
  const [savingDoc, setSavingDoc] = useState(false);
  const [runForm, setRunForm] = useState({
    base_sha: "",
    head_sha: "",
    requirement_doc_id: "",
    claimed_keys: "R1, R2",
    title: "",
    body: "",
  });
  const [creatingRun, setCreatingRun] = useState(false);

  const load = useCallback(async () => {
    try {
      const [meData, repoData, commitData] = await Promise.all([
        api<MeResponse>("/api/auth/me"),
        api<RepoDetail>(`/api/repos/${repoId}`),
        api<{ commits: Commit[] }>(`/api/repos/${repoId}/commits?limit=30`),
      ]);
      setMe(meData);
      setRepo(repoData);
      setCommits(commitData.commits);
      setRunForm((prev) => ({
        ...prev,
        base_sha: prev.base_sha || commitData.commits[1]?.sha || commitData.commits[0]?.sha || "",
        head_sha: prev.head_sha || commitData.commits[0]?.sha || "",
        requirement_doc_id: prev.requirement_doc_id || String(repoData.documents[0]?.id ?? ""),
      }));
      setError("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "加载失败");
    }
  }, [repoId, router]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleUploadDoc(event: React.FormEvent) {
    event.preventDefault();
    setSavingDoc(true);
    setError("");
    try {
      const doc = await postJson<RequirementDoc>(`/api/repos/${repoId}/requirements`, docForm);
      await load();
      setRunForm((prev) => ({ ...prev, requirement_doc_id: String(doc.id) }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传失败");
    } finally {
      setSavingDoc(false);
    }
  }

  async function handleCreateRun(event: React.FormEvent) {
    event.preventDefault();
    setCreatingRun(true);
    setError("");
    try {
      const keys = runForm.claimed_keys
        .split(",")
        .map((key) => key.trim())
        .filter(Boolean);
      const created = await postJson<{ id: number }>(`/api/repos/${repoId}/gate-runs`, {
        base_sha: runForm.base_sha,
        head_sha: runForm.head_sha,
        requirement_doc_id: runForm.requirement_doc_id ? Number(runForm.requirement_doc_id) : null,
        claimed_keys: keys.length > 0 ? keys : null,
        title: runForm.title,
        body: runForm.body,
        author: me?.user.login ?? "",
      });
      router.push(`/runs/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建闸门任务失败");
    } finally {
      setCreatingRun(false);
    }
  }

  async function handleLogout() {
    await postJson("/api/auth/logout", {});
    router.push("/login");
  }

  return (
    <main>
      <AppHeader login={me?.user.login} onLogout={handleLogout} />
      <div className="mb-6">
        <Link href="/" className="text-sm text-slate-400 hover:text-white">
          ← 返回工作台
        </Link>
        <h1 className="mt-2 text-xl font-semibold text-white">{repo?.full_name ?? "仓库"}</h1>
        <p className="mt-1 font-mono text-xs text-slate-500">
          {repo?.clone_path} · 默认分支 {repo?.default_branch}
        </p>
      </div>

      {error ? (
        <div className="mb-4 rounded-md border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-sm text-rose-300">
          {error}
        </div>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="panel p-5">
          <h2 className="mb-3 text-base font-semibold text-white">上传需求文档</h2>
          <form onSubmit={handleUploadDoc} className="space-y-3">
            <div>
              <label className="label" htmlFor="doc-title">
                标题
              </label>
              <input
                id="doc-title"
                className="input"
                value={docForm.title}
                onChange={(event) => setDocForm({ ...docForm, title: event.target.value })}
              />
            </div>
            <div>
              <label className="label" htmlFor="doc-content">
                Markdown（## R1 标题 + - 验收标准: fn(args) == expected）
              </label>
              <textarea
                id="doc-content"
                className="input min-h-48 font-mono text-xs"
                value={docForm.content}
                onChange={(event) => setDocForm({ ...docForm, content: event.target.value })}
              />
            </div>
            <button type="submit" className="btn" disabled={savingDoc}>
              {savingDoc ? "保存中…" : "保存需求文档"}
            </button>
          </form>
        </section>

        <section className="panel p-5">
          <h2 className="mb-3 text-base font-semibold text-white">发起闸门检查</h2>
          <form onSubmit={handleCreateRun} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="base-sha">
                  base 提交
                </label>
                <select
                  id="base-sha"
                  className="input font-mono text-xs"
                  value={runForm.base_sha}
                  onChange={(event) => setRunForm({ ...runForm, base_sha: event.target.value })}
                  required
                >
                  <option value="">选择提交…</option>
                  {commits.map((commit) => (
                    <option key={commit.sha} value={commit.sha}>
                      {commit.short} {commit.subject}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="head-sha">
                  head 提交
                </label>
                <select
                  id="head-sha"
                  className="input font-mono text-xs"
                  value={runForm.head_sha}
                  onChange={(event) => setRunForm({ ...runForm, head_sha: event.target.value })}
                  required
                >
                  <option value="">选择提交…</option>
                  {commits.map((commit) => (
                    <option key={commit.sha} value={commit.sha}>
                      {commit.short} {commit.subject}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="label" htmlFor="doc-select">
                  需求文档
                </label>
                <select
                  id="doc-select"
                  className="input text-xs"
                  value={runForm.requirement_doc_id}
                  onChange={(event) => setRunForm({ ...runForm, requirement_doc_id: event.target.value })}
                >
                  <option value="">最新文档（自动）</option>
                  {repo?.documents.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      #{doc.id} {doc.title}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="claimed-keys">
                  声明交付条目（逗号分隔，留空 = 全部）
                </label>
                <input
                  id="claimed-keys"
                  className="input font-mono text-xs"
                  value={runForm.claimed_keys}
                  onChange={(event) => setRunForm({ ...runForm, claimed_keys: event.target.value })}
                />
              </div>
            </div>
            <div>
              <label className="label" htmlFor="pr-title">
                PR 标题（可选）
              </label>
              <input
                id="pr-title"
                className="input"
                value={runForm.title}
                onChange={(event) => setRunForm({ ...runForm, title: event.target.value })}
              />
            </div>
            <div>
              <label className="label" htmlFor="pr-body">
                PR 描述（可选，支持 交付条目: R1, R2）
              </label>
              <textarea
                id="pr-body"
                className="input min-h-20 text-xs"
                value={runForm.body}
                onChange={(event) => setRunForm({ ...runForm, body: event.target.value })}
              />
            </div>
            <button type="submit" className="btn" disabled={creatingRun}>
              {creatingRun ? "创建中…" : "创建并排队"}
            </button>
          </form>
        </section>
      </div>

      <section className="panel mt-6 p-5">
        <h2 className="mb-3 text-base font-semibold text-white">需求文档</h2>
        {repo && repo.documents.length > 0 ? (
          <div className="space-y-4">
            {repo.documents.map((doc) => (
              <article key={doc.id} className="rounded-md border border-slate-800 bg-slate-950/60 p-4">
                <div className="mb-2 flex items-center justify-between gap-3">
                  <div className="font-medium text-slate-100">
                    #{doc.id} {doc.title}
                  </div>
                  <div className="text-xs text-slate-500">{formatTime(doc.created_at)}</div>
                </div>
                <ul className="space-y-2 text-sm">
                  {doc.items.map((item) => (
                    <li key={item.key} className="flex items-start gap-2">
                      <Badge tone="emerald">{item.key}</Badge>
                      <div>
                        <div className="text-slate-200">{item.title}</div>
                        {item.acceptance.map((line) => (
                          <div key={line} className="font-mono text-xs text-slate-400">
                            {line}
                          </div>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        ) : (
          <p className="text-sm text-slate-500">还没有需求文档。</p>
        )}
      </section>
    </main>
  );
}
