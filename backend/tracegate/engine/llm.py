"""Model adapter: the only place where a language model is involved.

Models may only rank candidates (align) and draft probe tests (write_probe).
Every model output is verified by deterministic code before it can block a gate.
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from typing import Protocol

from ..config import Settings

CALL_WITH_ARGS = re.compile(r"^(?P<call>[A-Za-z_]\w*\((?:[^()]|\([^()]*\))*\))\s*")
ASSERTION = re.compile(r"^(?P<call>[A-Za-z_]\w*\((?:[^()]|\([^()]*\))*\))\s*(?P<op>==|is)\s*(?P<expected>.+?)\s*$")
RAISES = re.compile(
    r"^(?P<call>[A-Za-z_]\w*\((?:[^()]|\([^()]*\))*\))\s*(?:raises|throws|抛出)\s*(?P<exc>[A-Za-z_][\w.]*)\s*$"
)


@dataclass(frozen=True)
class Candidate:
    path: str
    symbol: str
    kind: str
    lineno: int
    end_lineno: int
    source: str
    score: float = 0.0
    reason: str = ""


@dataclass(frozen=True)
class Alignment:
    candidate: Candidate | None
    reason: str = ""


@dataclass(frozen=True)
class ProbeSpec:
    filename: str
    content: str
    expectation: str = ""


@dataclass
class Usage:
    provider: str = "scripted"
    model: str = "scripted"
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class Model(Protocol):
    name: str
    usage: Usage

    def align(self, item, candidates: list[Candidate]) -> Alignment: ...
    def write_probe(self, item, candidate: Candidate) -> ProbeSpec | None: ...


def module_from_path(path: str) -> str:
    clean = path.replace("\\", "/")
    if clean.endswith(".py"):
        clean = clean[:-3]
    parts = [part for part in clean.split("/") if part]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def acceptance_call_names(acceptance: tuple[str, ...]) -> list[str]:
    names: list[str] = []
    for line in acceptance:
        for match in re.finditer(r"([A-Za-z_]\w*)\s*\(", line):
            name = match.group(1)
            if name not in names and name not in {"pytest", "assert", "raises", "abs", "print"}:
                names.append(name)
    return names


def parse_acceptance(acceptance: tuple[str, ...], symbol_name: str) -> list[dict]:
    """Extract machine-checkable examples for one symbol from acceptance text."""
    examples: list[dict] = []
    for line in acceptance:
        text = line.strip().rstrip("。").strip()
        assertion = ASSERTION.match(text)
        if assertion and assertion.group("call").split("(", 1)[0] == symbol_name:
            try:
                ast.literal_eval(assertion.group("expected").strip())
            except (ValueError, SyntaxError):
                continue
            examples.append({
                "kind": "assert",
                "call": assertion.group("call"),
                "op": assertion.group("op"),
                "expected": assertion.group("expected").strip(),
            })
            continue
        raises = RAISES.match(text)
        if raises and raises.group("call").split("(", 1)[0] == symbol_name:
            examples.append({"kind": "raises", "call": raises.group("call"), "exc": raises.group("exc")})
    return examples


class ScriptedModel:
    """Deterministic offline model.

    Aligns by retrieval score and turns explicit acceptance examples
    (``fn(args) == expected`` / ``fn(args) raises Error``) into pytest probes.
    Used for local runs, tests and the evaluation harness; no network calls.
    """

    name = "scripted"

    def __init__(self):
        self.usage = Usage()

    def align(self, item, candidates: list[Candidate]) -> Alignment:
        if not candidates:
            return Alignment(None, "没有候选符号")
        best = max(candidates, key=lambda candidate: (candidate.score, -candidate.lineno))
        if best.score < 3:
            return Alignment(None, f"最高候选分数 {best.score:.1f} 低于阈值")
        return Alignment(best, f"检索得分 {best.score:.1f}")

    def write_probe(self, item, candidate: Candidate) -> ProbeSpec | None:
        if candidate.kind != "function":
            return None
        examples = parse_acceptance(item.acceptance, candidate.symbol.split(".")[-1])
        if not examples:
            return None
        module = module_from_path(candidate.path)
        snake = re.sub(r"[^A-Za-z0-9_]", "_", candidate.symbol)
        bodies: list[str] = []
        for index, example in enumerate(examples, start=1):
            if example["kind"] == "assert":
                bodies.append(
                    f"def test_{snake}_{index}():\n"
                    f"    assert {example['call']} {example['op']} {example['expected']}\n"
                )
            else:
                bodies.append(
                    f"def test_{snake}_{index}():\n"
                    f"    with pytest.raises({example['exc']}):\n"
                    f"        {example['call']}\n"
                )
        content = (
            "import pytest\n\n"
            f"from {module} import {candidate.symbol.split('.')[-1]}\n\n\n"
            + "\n\n".join(bodies)
        )
        safe_item = re.sub(r"[^A-Za-z0-9_]", "_", item.key.lower())
        return ProbeSpec(
            filename=f"test_probe_{snake}_{safe_item}.py",
            content=content,
            expectation=f"{len(examples)} acceptance example(s) for {candidate.symbol}",
        )


class OpenAIModel:
    """OpenAI-compatible chat endpoint. JSON only; one repair retry on malformed output."""

    def __init__(self, base_url: str, api_key: str, model: str, input_rate: float = 0.0,
                 output_rate: float = 0.0, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.name = model
        self.input_rate = input_rate
        self.output_rate = output_rate
        self.timeout = timeout
        self.usage = Usage(provider="openai", model=model)

    def _chat(self, system: str, user: str) -> str:
        import httpx

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.name,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        response = httpx.post(
            f"{self.base_url}/chat/completions", headers=headers, json=payload, timeout=self.timeout
        )
        response.raise_for_status()
        body = response.json()
        usage = body.get("usage") or {}
        self.usage.input_tokens += int(usage.get("prompt_tokens") or 0)
        self.usage.output_tokens += int(usage.get("completion_tokens") or 0)
        self.usage.cost_usd += (
            self.usage.input_tokens * self.input_rate + self.usage.output_tokens * self.output_rate
        ) / 1_000_000
        return body["choices"][0]["message"]["content"]

    @staticmethod
    def _extract_json(text: str) -> dict:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("no JSON object in response")
        value = json.loads(text[start:end + 1])
        if not isinstance(value, dict):
            raise ValueError("JSON response must be an object")
        return value

    def _json_call(self, system: str, user: str) -> dict:
        content = self._chat(system, user)
        try:
            return self._extract_json(content)
        except (ValueError, json.JSONDecodeError) as exc:
            repair = self._chat(
                system,
                f"{user}\n\nYour previous answer was not valid JSON ({exc}). Reply with only a JSON object.",
            )
            try:
                return self._extract_json(repair)
            except (ValueError, json.JSONDecodeError) as second:
                raise ValueError(f"model returned invalid JSON twice: {second}") from second

    def align(self, item, candidates: list[Candidate]) -> Alignment:
        if not candidates:
            return Alignment(None, "没有候选符号")
        listing = "\n".join(
            f"[{index}] {candidate.path}:{candidate.lineno} {candidate.symbol} (score {candidate.score})\n"
            f"{candidate.source[:600]}"
            for index, candidate in enumerate(candidates)
        )
        user = (
            f"Requirement {item.key}: {item.title}\n{item.text}\n"
            f"Acceptance:\n" + "\n".join(item.acceptance) + "\n\n"
            f"Candidates:\n{listing}\n\n"
            'Which single candidate implements this requirement? Reply as JSON: '
            '{"index": <int or -1>, "reason": "<short>"}'
        )
        data = self._json_call(
            "You map a requirement to one code symbol. Reply with JSON only.", user
        )
        index = data.get("index", -1)
        if not isinstance(index, int) or index < 0 or index >= len(candidates):
            return Alignment(None, str(data.get("reason") or "模型未选择候选"))
        return Alignment(candidates[index], str(data.get("reason") or "模型选择"))

    def write_probe(self, item, candidate: Candidate) -> ProbeSpec | None:
        module = module_from_path(candidate.path)
        user = (
            f"Requirement {item.key}: {item.title}\nAcceptance:\n"
            + "\n".join(f"- {line}" for line in item.acceptance)
            + f"\n\nFunction to test: from {module} import {candidate.symbol.split('.')[-1]}\n"
            f"Current implementation:\n{candidate.source}\n\n"
            "Write one pytest file that imports the function and asserts only the acceptance criteria. "
            'Reply as JSON: {"content": "<python source>"} or {"content": ""} when not testable.'
        )
        try:
            data = self._json_call(
                "You write minimal pytest probes for a single function. Reply with JSON only.", user
            )
        except ValueError:
            return None
        content = data.get("content", "")
        if not isinstance(content, str) or "def test_" not in content:
            return None
        try:
            ast.parse(content)
        except SyntaxError:
            return None
        snake = re.sub(r"[^A-Za-z0-9_]", "_", candidate.symbol)
        return ProbeSpec(filename=f"test_probe_{snake}.py", content=content, expectation="model probe")


def make_model(settings: Settings):
    if settings.model_provider == "openai" and settings.openai_base_url:
        return OpenAIModel(
            settings.openai_base_url,
            settings.openai_api_key,
            settings.model_name or "gpt-4o-mini",
            settings.input_rate_per_million,
            settings.output_rate_per_million,
        )
    return ScriptedModel()
