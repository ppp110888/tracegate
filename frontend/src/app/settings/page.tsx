"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AppHeader } from "@/components/AppHeader";
import { Badge } from "@/components/Badge";
import { ApiError, api, postJson } from "@/lib/api";
import type { ConfigResponse, MeResponse } from "@/lib/types";

export default function SettingsPage() {
  const router = useRouter();
  const [me, setMe] = useState<MeResponse | null>(null);
  const [config, setConfig] = useState<ConfigResponse | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [meData, configData] = await Promise.all([
        api<MeResponse>("/api/auth/me"),
        api<ConfigResponse>("/api/config"),
      ]);
      setMe(meData);
      setConfig(configData);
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

  async function handleLogout() {
    await postJson("/api/auth/logout", {});
    router.push("/login");
  }

  const rows: Array<[string, string]> = config
    ? [
        ["版本", config.version],
        ["模型提供方", config.model_provider],
        ["模型", config.model_name],
        ["执行沙箱", config.sandbox],
        ["本地登录", config.dev_auth ? "已启用" : "已关闭"],
        ["GitHub 集成", config.github_configured ? "已配置" : "未配置（需 GitHub App 凭据）"],
      ]
    : [];

  return (
    <main>
      <AppHeader login={me?.user.login} onLogout={handleLogout} />
      <h1 className="mb-1 text-xl font-semibold text-white">运行配置</h1>
      <p className="mb-6 text-sm text-slate-400">以下配置由后端环境变量 TRACEGATE_* 控制，只读展示。</p>
      {error ? <p className="text-sm text-rose-400">{error}</p> : null}
      <section className="panel max-w-2xl p-5">
        <dl className="divide-y divide-slate-800">
          {rows.map(([label, value]) => (
            <div key={label} className="flex items-center justify-between py-3 text-sm">
              <dt className="text-slate-400">{label}</dt>
              <dd className="font-mono text-slate-100">{value}</dd>
            </div>
          ))}
        </dl>
        {config && !config.github_configured ? (
          <div className="mt-4 rounded-md border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
            <Badge tone="amber">提示</Badge>
            <span className="ml-2">Webhook 已可用签名校验与本地排队；自动回写 PR 评论需要配置 GitHub App。</span>
          </div>
        ) : null}
      </section>
    </main>
  );
}
