import Link from "next/link";

export function AppHeader({
  login,
  onLogout,
}: {
  login?: string;
  onLogout?: () => void;
}) {
  return (
    <header className="mb-8 flex items-center justify-between border-b border-slate-800 pb-4">
      <div className="flex items-center gap-6">
        <Link href="/" className="flex items-center gap-2 text-lg font-semibold tracking-tight text-white">
          <span className="inline-block h-3 w-3 rounded-sm bg-emerald-400" />
          TraceGate
        </Link>
        <nav className="flex items-center gap-4 text-sm text-slate-300">
          <Link href="/" className="hover:text-white">
            工作台
          </Link>
          <Link href="/settings" className="hover:text-white">
            配置
          </Link>
        </nav>
      </div>
      <div className="flex items-center gap-3 text-sm">
        {login ? (
          <>
            <span className="text-slate-400">{login}</span>
            {onLogout ? (
              <button type="button" className="btn-secondary py-1.5" onClick={onLogout}>
                退出
              </button>
            ) : null}
          </>
        ) : (
          <Link href="/login" className="btn-secondary py-1.5">
            登录
          </Link>
        )}
      </div>
    </header>
  );
}
