"""Differential probe verification.

A model-written probe is evidence only when its result differs between base and head:
base fails / head passes  -> the change implements the requirement (verified)
base passes / head fails  -> the change breaks a requirement (regression)
both fail                 -> the requirement is still unmet at head
both pass                 -> the probe proves nothing and is discarded
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .llm import ProbeSpec
from .sandbox import Sandbox

VERIFIES = "verifies"
REGRESSION = "regression"
UNMET = "unmet"
NO_EVIDENCE = "no_evidence"
PROBE_ERROR = "probe_error"


@dataclass
class ProbeOutcome:
    spec: ProbeSpec
    base_exit: int
    head_exit: int
    verdict: str
    base_tail: str = ""
    head_tail: str = ""


def classify(base_exit: int, head_exit: int) -> str:
    if head_exit == 0:
        return VERIFIES if base_exit != 0 else NO_EVIDENCE
    if head_exit not in (0, 1):
        return PROBE_ERROR
    if base_exit == 0:
        return REGRESSION
    return UNMET


def _tail(result) -> str:
    combined = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
    return combined.strip()[-1500:]


def verify_probe(sandbox: Sandbox, base_worktree: Path, head_worktree: Path, spec: ProbeSpec,
                 timeout: int = 90) -> ProbeOutcome:
    files = {spec.filename: spec.content}
    base = sandbox.run_probe(base_worktree, files, timeout)
    head = sandbox.run_probe(head_worktree, files, timeout)
    return ProbeOutcome(
        spec=spec,
        base_exit=base.exit_code,
        head_exit=head.exit_code,
        verdict=classify(base.exit_code, head.exit_code),
        base_tail=_tail(base),
        head_tail=_tail(head),
    )
