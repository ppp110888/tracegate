import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "TraceGate — 需求可追溯闸门",
  description: "面向 PR 的可追溯矩阵与探针差分验证闸门",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>
        <div className="mx-auto min-h-screen max-w-6xl px-5 py-6">{children}</div>
      </body>
    </html>
  );
}
