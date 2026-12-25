"""Deterministic retrieval and candidate-scoring for requirement alignment."""
from __future__ import annotations

import re

from .llm import Candidate, acceptance_call_names
from .requirements import RequirementItem
from .symbols import Symbol

ASCII_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}", re.UNICODE)
NAME_SPLIT = re.compile(r"[A-Za-z][a-z0-9]*|[A-Z]+(?![a-z])")


def item_tokens(text: str) -> tuple[set[str], set[str]]:
    ascii_tokens = {token.lower() for token in ASCII_TOKEN.findall(text)}
    cjk_tokens: set[str] = set()
    for run in CJK_RUN.findall(text):
        cjk_tokens.update(run[index:index + 2] for index in range(len(run) - 1))
    return ascii_tokens, cjk_tokens


def _name_parts(name: str) -> set[str]:
    parts: set[str] = set()
    for chunk in name.split("_"):
        parts.update(word.lower() for word in NAME_SPLIT.findall(chunk) or [chunk.lower()])
    return {part for part in parts if part}


def score_symbol(symbol: Symbol, item_text: str, tokens: tuple[set[str], set[str]]) -> tuple[float, list[str]]:
    ascii_tokens, cjk_tokens = tokens
    score = 0.0
    reasons: list[str] = []
    simple = symbol.name.lower()
    parts = _name_parts(symbol.name)
    source_lower = symbol.source.lower()
    code_tokens = {token.lower() for token in ASCII_TOKEN.findall(symbol.source)}
    if simple in ascii_tokens:
        score += 5.0
        reasons.append(f"符号名 {symbol.name} 命中需求标识符")
    overlap = parts & ascii_tokens
    if overlap:
        score += 2.0 * len(overlap)
        reasons.append(f"符号名片段 {sorted(overlap)} 命中")
    hit_tokens = (ascii_tokens & code_tokens) - {simple} - overlap
    if hit_tokens:
        score += 0.5 * min(len(hit_tokens), 4)
        reasons.append(f"源码中出现 {sorted(hit_tokens)[:4]}")
    cjk_hits = [token for token in cjk_tokens if token in source_lower]
    if cjk_hits:
        score += 0.5 * min(len(cjk_hits), 4)
        reasons.append(f"源码中出现中文词 {cjk_hits[:4]}")
    return score, reasons


def build_candidates(
    item: RequirementItem,
    changed_symbols: list[Symbol],
    head_index: list[Symbol],
    limit: int = 8,
) -> list[Candidate]:
    text = item.searchable()
    tokens = item_tokens(text)
    pool: dict[tuple[str, int, str], tuple[Symbol, float]] = {}

    def add(symbol: Symbol, bonus: float):
        key = (symbol.path, symbol.lineno, symbol.qualname)
        if key not in pool:
            pool[key] = (symbol, bonus)

    for symbol in changed_symbols:
        add(symbol, 1.0)
    for name in acceptance_call_names(item.acceptance):
        for symbol in head_index:
            if symbol.name == name:
                add(symbol, 2.0)

    scored: list[Candidate] = []
    for symbol, bonus in pool.values():
        score, reasons = score_symbol(symbol, text, tokens)
        if bonus:
            reasons.append(f"候选来源加分 {bonus:g}")
        candidate = Candidate(
            path=symbol.path,
            symbol=symbol.qualname,
            kind=symbol.kind,
            lineno=symbol.lineno,
            end_lineno=symbol.end_lineno,
            source=symbol.source,
            score=round(score + bonus, 2),
            reason="；".join(reasons),
        )
        scored.append(candidate)
    scored.sort(key=lambda candidate: (-candidate.score, candidate.path, candidate.lineno))
    return scored[:limit]


def intersect_spans(symbol: Symbol, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    hits: list[tuple[int, int]] = []
    for start, end in spans:
        left = max(start, symbol.lineno)
        right = min(end, symbol.end_lineno)
        if left <= right:
            hits.append((left, right))
    return hits


def coverage_hits(candidate: Candidate, coverage: dict[str, list[int]]) -> list[int]:
    executed = set(coverage.get(candidate.path, []))
    if not executed:
        return []
    return sorted(line for line in executed if candidate.lineno <= line <= candidate.end_lineno)
