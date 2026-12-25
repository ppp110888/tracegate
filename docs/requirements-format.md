# 需求文档格式（Requirements Format）

TraceGate 把 Markdown 需求文档解析成可验证的条目。格式约定在
`backend/tracegate/engine/requirements.py` 中实现，并被单元测试覆盖。

## 基本结构

```markdown
# 导出台账功能需求

## R1 导出接口必须对手机号脱敏
- 验收标准: mask_phone("13812345678") == "138****5678"

## R2 导出接口保持原有行为
- 验收标准: export_rows([1]) == [1]
```

解析规则：

1. 一级标题（`# ...`）是文档标题，不会成为条目。
2. `## [R编号] 标题` 开始一个需求条目；`R编号` 可省略，省略时按顺序自动编号为 `R1, R2, ...`。
3. 条目下的 `- 验收标准: ...`（也接受 `- AC: ...`、`- Acceptance: ...`，大小写不敏感）进入验收标准列表；
   其余非空行进入条目正文，用于检索和模型对齐。
4. 文档没有任何 `##` 标题时，退化为用顶层编号列表（`1. ...` / `- ...`）切分条目。
5. 没有可识别条目的文档会被 API 以 `400` 拒绝，不会创建空文档。

## 验收标准：可执行示例

验收标准中可以被机器检查的写法有两种：

| 写法 | 示例 | 生成的探针断言 |
| --- | --- | --- |
| 等值断言 | `fn(args) == expected` 或 `fn(args) is expected` | `assert fn(args) == expected` |
| 异常契约 | `fn(args) raises ValueError`（也接受 `throws` / `抛出`） | `with pytest.raises(ValueError): fn(args)` |

约束：

- `expected` 必须是 Python 字面量（字符串、数字、列表、字典、布尔值、`None`），因为探针源码会原样嵌入断言。
- 函数名必须与仓库中顶层函数/方法的 `name` 一致，且函数位于 Python 模块中（按文件路径推导，如 `shop/export.py` → `from shop.export import fn`）。
- 一条验收标准只写一个示例；多条验收标准写成多个 `- 验收标准:` 行，会合并到同一个探针文件。

## 交付条目声明（claimed keys）

PR 可以只声明本 PR 负责交付的条目，闸门就只检查这些条目；未声明（或留空）时检查文档中全部条目。

- PR 描述里支持：`交付条目: R1, R2`、`Closes R1`、`Refs R2`、`Requirements: R1, R2`。
- API 创建运行时可显式传 `claimed_keys: ["R1", "R2"]`，优先级高于 PR 描述。
- 声明了文档中不存在的条目时，产生一条 **L2 警告** `unknown_requirement_key`，不会阻断。

## 条目状态（需求追溯矩阵）

| 状态 | 含义 |
| --- | --- |
| `verified` | 探针差分验证通过：base 失败、head 通过 |
| `implemented` | 已定位到实现符号且有测试覆盖，但没有可区分的探针证据（例如 base 与 head 都通过） |
| `unverified` | 已定位到实现符号，但探针未验证通过或未被测试覆盖 |
| `missing` | 验收标准引用的符号在改动后仓库中不存在（未实现或被删除） |
| `unmapped` | 无法在候选符号中定位实现位置（仅警告，不阻断） |
