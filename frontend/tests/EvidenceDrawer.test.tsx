import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { EvidenceDrawer } from "@/components/EvidenceDrawer";
import type { Finding, Probe } from "@/lib/types";

const finding: Finding = {
  id: 1,
  level: "L1",
  verdict: "block",
  kind: "requirement_unmet",
  title: "需求 R1 未满足：导出时手机号脱敏",
  detail: "探针在改动前后均失败，改动未满足验收标准。",
  requirement_key: "R1",
  file: "shop/export.py",
  line_start: 1,
  line_end: 2,
  symbol: "mask_phone",
  evidence: {
    probe: "test_probe_mask_phone_r1.py",
    base_output: "ImportError: cannot import name 'mask_phone'",
    head_output: "AssertionError: assert '13812345678' == '138****5678'",
  },
};

const probe: Probe = {
  id: 9,
  finding_id: 1,
  filename: "test_probe_mask_phone_r1.py",
  content: 'from shop.export import mask_phone\n\ndef test_mask():\n    assert mask_phone("13812345678") == "138****5678"\n',
  base_exit: 2,
  head_exit: 1,
  verdict: "unmet",
};

describe("EvidenceDrawer", () => {
  it("renders nothing when no finding is selected", () => {
    const { container } = render(<EvidenceDrawer finding={null} probes={[]} onClose={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows probe exit codes, source and failure output", () => {
    render(<EvidenceDrawer finding={finding} probes={[probe]} onClose={() => {}} />);
    expect(screen.getByTestId("evidence-drawer")).toBeInTheDocument();
    expect(screen.getByText("需求 R1 未满足：导出时手机号脱敏")).toBeInTheDocument();
    expect(screen.getByText("base 退出码")).toBeInTheDocument();
    expect(screen.getByText("shop/export.py:1")).toBeInTheDocument();
    expect(screen.getAllByText(/AssertionError/).length).toBeGreaterThan(0);
    expect(screen.getByText(/from shop.export import mask_phone/)).toBeInTheDocument();
  });

  it("calls onClose when the close button is clicked", () => {
    const onClose = vi.fn();
    render(<EvidenceDrawer finding={finding} probes={[probe]} onClose={onClose} />);
    fireEvent.click(screen.getByText("关闭"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
