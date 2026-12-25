from __future__ import annotations

from conftest import commit

from tracegate.engine.changes import parse_unified_diff
from tracegate.engine.llm import parse_acceptance
from tracegate.engine.requirements import split_requirements

BASE_EXPORT = """def export_rows(rows):
    return list(rows)
"""

BASE_TEST = """from shop.export import export_rows


def test_export_rows():
    assert export_rows([1]) == [1]
"""

MASK_REQUIREMENT = """# 导出需求

## R1 导出接口必须对手机号脱敏
- 验收标准: mask_phone("13812345678") == "138****5678"
"""

KEEP_EXPORT = """# 导出需求

## R2 导出接口保持可用
- 验收标准: export_rows([1]) == [1]
"""


def base_files() -> dict[str, str]:
    return {
        "shop/__init__.py": "",
        "shop/export.py": BASE_EXPORT,
        "tests/test_export.py": BASE_TEST,
    }


def test_split_requirements_headers_and_numbered_list():
    doc = (
        "# 文档\n\n## R1 脱敏\n- 验收标准: mask_phone(\"13812345678\") == \"138****5678\"\n说明文本\n\n"
        "## 自动编号\n- AC: export_rows([1]) == [1]\n"
    )
    items = split_requirements(doc)
    assert [item.key for item in items] == ["R1", "R2"]
    assert items[0].acceptance == ('mask_phone("13812345678") == "138****5678"',)
    assert items[1].acceptance == ("export_rows([1]) == [1]",)
    numbered = split_requirements("1. 第一条\n   验收标准: f(1) == 1\n2. 第二条\n")
    assert [item.key for item in numbered] == ["R1", "R2"]
    assert numbered[1].title == "第二条"


def test_parse_unified_diff_tracks_added_and_removed_lines():
    diff = (
        "diff --git a/shop/export.py b/shop/export.py\n"
        "--- a/shop/export.py\n+++ b/shop/export.py\n"
        "@@ -5,0 +6,1 @@\n"
        "+def mask_phone(value):\n"
        "diff --git a/new.py b/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/new.py\n"
        "@@ -0,0 +1,2 @@\n"
    )
    changes = parse_unified_diff(diff)
    assert changes[0].added == [6]
    assert changes[1].path == "new.py" and changes[1].status == "A"
    assert changes[1].added == [1, 2]


def test_parse_acceptance_examples():
    examples = parse_acceptance(('mask_phone("13812345678") == "138****5678"',), "mask_phone")
    assert examples == [{
        "kind": "assert",
        "call": 'mask_phone("13812345678")',
        "op": "==",
        "expected": '"138****5678"',
    }]
    raises = parse_acceptance(("create_order(user=None) raises PermissionError",), "create_order")
    assert raises[0]["kind"] == "raises" and raises[0]["exc"] == "PermissionError"


def test_gate_passes_when_requirement_implemented_and_verified(engine, repo):
    base = commit(repo, base_files(), "base")
    head = commit(repo, {
        "shop/export.py": (
            "def mask_phone(value):\n"
            "    return value[:3] + \"****\" + value[-4:]\n\n\n"
            "def export_rows(rows):\n"
            "    return list(rows)\n"
        ),
        "tests/test_export.py": BASE_TEST + "\nfrom shop.export import mask_phone\n\n\n"
        "def test_mask_phone():\n    assert mask_phone(\"13812345678\") == \"138****5678\"\n",
    }, "implement mask_phone")
    items = split_requirements(MASK_REQUIREMENT)
    result = engine.run(repo, base, head, items, claimed_keys=["R1"])
    assert result.decision == "passed", result.findings
    assert result.matrix[0]["status"] == "verified"
    assert result.matrix[0]["probe_verdict"] == "verifies"
    assert result.probes[0].base_exit != 0 and result.probes[0].head_exit == 0


def test_gate_blocks_when_requirement_not_implemented(engine, repo):
    base = commit(repo, base_files(), "base")
    head = commit(repo, {
        "shop/export.py": BASE_EXPORT + "\n\ndef export_rows_csv(rows):\n    return list(rows)\n",
    }, "unrelated export helper")
    result = engine.run(repo, base, head, split_requirements(MASK_REQUIREMENT), claimed_keys=["R1"])
    assert result.decision == "blocked"
    kinds = {finding.kind for finding in result.findings}
    assert "requirement_not_implemented" in kinds
    assert result.matrix[0]["status"] == "missing"
    missing = next(f for f in result.findings if f.kind == "requirement_not_implemented")
    assert missing.level == "L1"
    assert missing.evidence["missing_symbols"] == ["mask_phone"]


def test_gate_blocks_when_implementation_does_not_mask(engine, repo):
    base = commit(repo, base_files(), "base")
    head = commit(repo, {
        "shop/export.py": (
            "def mask_phone(value):\n"
            "    return value\n\n\n"
            "def export_rows(rows):\n"
            "    return list(rows)\n"
        ),
    }, "add broken mask_phone")
    result = engine.run(repo, base, head, split_requirements(MASK_REQUIREMENT), claimed_keys=["R1"])
    assert result.decision == "blocked"
    unmet = next(f for f in result.findings if f.kind == "requirement_unmet")
    assert unmet.level == "L1" and unmet.symbol == "mask_phone"
    assert unmet.file == "shop/export.py" and unmet.line_start == 1
    assert unmet.evidence["head_exit"] == 1
    assert result.matrix[0]["status"] == "unverified" or result.matrix[0]["probe_verdict"] == "unmet"


def test_gate_blocks_regression(engine, repo):
    base = commit(repo, {
        **base_files(),
        "shop/export.py": (
            "def mask_phone(value):\n"
            "    return value[:3] + \"****\" + value[-4:]\n\n\n"
            "def export_rows(rows):\n"
            "    return list(rows)\n"
        ),
        "tests/test_export.py": BASE_TEST + "\nfrom shop.export import mask_phone\n\n\n"
        "def test_mask_phone():\n    assert mask_phone(\"13812345678\") == \"138****5678\"\n",
    }, "base with mask_phone")
    head = commit(repo, {
        "shop/export.py": (
            "def mask_phone(value):\n"
            "    return value\n\n\n"
            "def export_rows(rows):\n"
            "    return list(rows)\n"
        ),
        "tests/test_export.py": BASE_TEST + "\nfrom shop.export import mask_phone\n\n\n"
        "def test_mask_phone():\n    assert mask_phone(\"13812345678\") == \"13812345678\"\n",
    }, "break mask_phone and weaken test")
    result = engine.run(repo, base, head, split_requirements(MASK_REQUIREMENT), claimed_keys=["R1"])
    assert result.decision == "blocked"
    regression = next(f for f in result.findings if f.kind == "regression_detected")
    assert regression.level == "L1"
    assert regression.evidence["base_exit"] == 0 and regression.evidence["head_exit"] == 1


def test_gate_accepts_clean_pr_when_requirement_already_holds(engine, repo):
    base = commit(repo, {
        **base_files(),
        "shop/export.py": (
            "def mask_phone(value):\n"
            "    return value[:3] + \"****\" + value[-4:]\n\n\n"
            "def export_rows(rows):\n"
            "    return list(rows)\n"
        ),
        "tests/test_export.py": BASE_TEST + "\nfrom shop.export import mask_phone\n\n\n"
        "def test_mask_phone():\n    assert mask_phone(\"13812345678\") == \"138****5678\"\n",
    }, "base with mask_phone")
    head = commit(repo, {
        "shop/slug.py": "def slugify(value):\n    return value.strip().lower().replace(\" \", \"-\")\n",
    }, "unrelated helper")
    result = engine.run(repo, base, head, split_requirements(MASK_REQUIREMENT), claimed_keys=["R1"])
    assert result.decision == "passed", result.findings
    assert result.matrix[0]["status"] == "implemented"
    assert result.matrix[0]["probe_verdict"] == "no_evidence"


def test_gate_blocks_secret_and_syntax_errors(engine, repo):
    base = commit(repo, base_files(), "base")
    head = commit(repo, {
        "shop/export.py": BASE_EXPORT + "\nAWS_KEY = \"AKIAABCDEFGHIJKLMNOP\"\n",
        "shop/broken.py": "def broken(:\n    pass\n",
    }, "bad changes")
    result = engine.run(repo, base, head, split_requirements(KEEP_EXPORT), claimed_keys=["R2"])
    kinds = {finding.kind for finding in result.findings}
    assert result.decision == "blocked"
    assert "secret_added" in kinds and "syntax_error" in kinds
    assert all(finding.level == "L0" for finding in result.findings if finding.kind in {"secret_added", "syntax_error"})
