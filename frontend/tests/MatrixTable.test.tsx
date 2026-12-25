import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MatrixTable } from "@/components/MatrixTable";
import type { MatrixRow } from "@/lib/types";

const rows: MatrixRow[] = [
  {
    key: "R1",
    title: "导出时手机号脱敏",
    acceptance: ['mask_phone("13812345678") == "138****5678"'],
    status: "verified",
    reason: "检索得分 8.0；探针差分验证通过",
    candidate: { path: "shop/export.py", symbol: "mask_phone", kind: "function", lineno: 1, end_lineno: 2 },
    covered: true,
    probe_verdict: "verifies",
  },
  {
    key: "R2",
    title: "导出行为保持不变",
    acceptance: ["export_rows([1]) == [1]"],
    status: "unverified",
    reason: "探针在改动前后均失败",
    candidate: { path: "shop/export.py", symbol: "export_rows", kind: "function", lineno: 4, end_lineno: 5 },
    covered: false,
    probe_verdict: "unmet",
  },
];

describe("MatrixTable", () => {
  it("renders requirement rows with location, probe verdict and coverage", () => {
    render(<MatrixTable rows={rows} />);
    expect(screen.getByTestId("matrix-table")).toBeInTheDocument();
    expect(screen.getByText("R1")).toBeInTheDocument();
    expect(screen.getByText("导出时手机号脱敏")).toBeInTheDocument();
    expect(screen.getByText("shop/export.py:1")).toBeInTheDocument();
    expect(screen.getByText("探针验证通过")).toBeInTheDocument();
    expect(screen.getByText("未满足")).toBeInTheDocument();
    expect(screen.getByText("已覆盖")).toBeInTheDocument();
    expect(screen.getByText("未覆盖")).toBeInTheDocument();
  });

  it("shows the empty state", () => {
    render(<MatrixTable rows={[]} />);
    expect(screen.getByText("本次运行没有覆盖任何需求条目。")).toBeInTheDocument();
    expect(screen.queryByTestId("matrix-table")).not.toBeInTheDocument();
  });
});
