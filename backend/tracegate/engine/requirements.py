"""Split a structured markdown requirement document into verifiable items.

Contract (documented in docs/requirements-format.md):

- ``## R1 标题`` starts an item; the ``R1`` prefix is optional and auto-numbered
  when absent.
- Under an item, ``- 验收标准: ...`` (also ``AC:`` / ``Acceptance:``) lines become
  acceptance criteria; remaining lines become the item body.
- A document without ``##`` headings falls back to numbered list items.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
KEY_PREFIX = re.compile(r"^\[?(R\d+)\]?[\s:：-]+(.*)$")
ACCEPTANCE = re.compile(r"^\s*[-*]\s*(?:验收标准|Acceptance(?: Criteria)?|AC)\s*[:：]\s*(.+?)\s*$", re.I)
NUMBERED = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+(.+?)\s*$")


@dataclass(frozen=True)
class RequirementItem:
    key: str
    title: str
    acceptance: tuple[str, ...] = ()
    text: str = ""

    def searchable(self) -> str:
        return "\n".join([self.title, self.text, *self.acceptance])


@dataclass
class _Draft:
    key: str = ""
    title: str = ""
    body: list[str] = field(default_factory=list)
    acceptance: list[str] = field(default_factory=list)


def split_requirements(markdown: str) -> list[RequirementItem]:
    lines = markdown.splitlines()
    has_h2 = any(line.lstrip().startswith(("## ", "##\t")) for line in lines)
    drafts: list[_Draft] = []

    if has_h2:
        current: _Draft | None = None
        for raw in lines:
            heading = HEADING.match(raw)
            if heading and raw.lstrip().startswith(("## ", "### ", "#### ")):
                level = len(raw) - len(raw.lstrip("#"))
                if level == 2:
                    title = heading.group(1).strip()
                    key = ""
                    keyed = KEY_PREFIX.match(title)
                    if keyed:
                        key, title = keyed.group(1), keyed.group(2).strip()
                    current = _Draft(key=key, title=title)
                    drafts.append(current)
                    continue
                if current is not None:
                    current.body.append(raw.strip())
                    continue
            if current is None:
                continue
            acceptance = ACCEPTANCE.match(raw)
            if acceptance:
                current.acceptance.append(acceptance.group(1).strip())
            elif raw.strip():
                current.body.append(raw.strip())
    else:
        current = None
        for raw in lines:
            numbered = NUMBERED.match(raw)
            if numbered and not raw.startswith((" ", "\t")):
                current = _Draft(title=numbered.group(1).strip())
                drafts.append(current)
                continue
            if current is None:
                continue
            acceptance = ACCEPTANCE.match(raw)
            if acceptance:
                current.acceptance.append(acceptance.group(1).strip())
            elif raw.strip():
                current.body.append(raw.strip())

    items: list[RequirementItem] = []
    seen: set[str] = set()
    for index, draft in enumerate(drafts, start=1):
        if not draft.title:
            continue
        key = draft.key or f"R{index}"
        suffix = 1
        base_key = key
        while key in seen:
            suffix += 1
            key = f"{base_key}-{suffix}"
        seen.add(key)
        items.append(
            RequirementItem(
                key=key,
                title=draft.title,
                acceptance=tuple(draft.acceptance),
                text="\n".join(draft.body),
            )
        )
    return items
