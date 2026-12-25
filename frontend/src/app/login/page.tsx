"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { postJson } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [login, setLogin] = useState("alice");
  const [error, setError] = useState("");

  async function handleDevLogin(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await postJson("/api/auth/dev", { login });
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "登录失败");
    }
  }

  return (
    <main className="mx-auto mt-16 max-w-md">
      <div className="mb-8 text-center">
        <div className="mb-2 text-2xl font-semibold text-white">TraceGate</div>
        <p className="text-sm text-slate-400">面向 PR 的需求可追溯闸门</p>
      </div>
      <div className="panel p-6">
        <h1 className="mb-1 text-base font-medium text-slate-100">本地登录</h1>
        <p className="mb-4 text-xs text-slate-400">开发模式下只需输入用户名即可创建工作区。</p>
        <form onSubmit={handleDevLogin} className="space-y-3">
          <div>
            <label className="label" htmlFor="login">
              用户名
            </label>
            <input
              id="login"
              className="input"
              value={login}
              onChange={(event) => setLogin(event.target.value)}
              autoComplete="username"
            />
          </div>
          {error ? <p className="text-sm text-rose-400">{error}</p> : null}
          <button type="submit" className="btn w-full">
            进入工作台
          </button>
        </form>
        <div className="my-5 flex items-center gap-3 text-xs text-slate-500">
          <span className="h-px flex-1 bg-slate-800" />
          或
          <span className="h-px flex-1 bg-slate-800" />
        </div>
        <a href="/api/auth/github" className="btn-secondary w-full">
          使用 GitHub 登录
        </a>
        <p className="mt-2 text-xs text-slate-500">需在后端配置 GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET。</p>
      </div>
    </main>
  );
}
