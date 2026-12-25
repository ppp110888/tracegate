export const STATUS_LABEL: Record<string, string> = {
  verified: "已验证",
  implemented: "已实现",
  unverified: "未验证",
  missing: "未实现",
  unmapped: "未定位",
};

export const VERDICT_LABEL: Record<string, string> = {
  verifies: "探针验证通过",
  regression: "回归",
  unmet: "未满足",
  no_evidence: "无差异证据",
  probe_error: "探针异常",
};

export function shortSha(sha: string | null | undefined): string {
  if (!sha) {
    return "-";
  }
  return sha.length > 10 ? sha.slice(0, 8) : sha;
}

export function formatDuration(ms: number | undefined | null): string {
  if (ms === undefined || ms === null) {
    return "-";
  }
  if (ms < 1000) {
    return `${ms} ms`;
  }
  return `${(ms / 1000).toFixed(1)} s`;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) {
    return "-";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", { hour12: false });
}
