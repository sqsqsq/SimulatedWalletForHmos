# Code Review 报告 — {module-name}

> **模块标识**: `{module-name}`
> **审查日期**: {date}
> **审查版本**: v1.0
> **审查人**: AI Code Reviewer
> **保证等级**: `{full|degraded|blocked}`
> **能力解析说明**: `{由 harness summary 1.2 的 capability_resolutions 派生；不得手写缺失输入政策}`
> **对应设计文档**: `<features_dir>/{module-name}/plan/plan.md`

---

## 一、审查范围

### 审查模块

| 模块名 | 所属层（未启用架构约束填 —） | 格式 | 审查文件数 |
|--------|--------|------|-----------|
| {ModuleName} | {layer} | {模块产物格式} | N |

### 文件范围

> 基于 `<features_dir>/{module-name}/contracts.yaml > files` 列表，共 N 个源代码文件。

<详细文件列表或代码块>

---

## 二、审查方法

本次审查基于以下 Spec 规约和参考文档，按 5 大维度系统化执行：

| 审查维度 | 依据文档 | 检查要点 |
|----------|---------|---------|
| 架构合规性 | coding-rules.yaml, architecture.md | 外层 DSL 依赖、模块内分层 |
| 接口一致性 | contracts.yaml | 数据模型、方法签名、组件 Props |
| 编码规范 | coding-rules.yaml | 命名、硬编码、any 类型、async 模式 |
| 业务逻辑 | plan.md, acceptance.yaml | 异常处理、流程正确性、AC 覆盖 |
| 数据层 | coding-rules.yaml | 数据所有权、模拟数据隔离 |

---

## 三、问题清单

<!-- 若 paths.conventions 文件存在，在本节之前追加「## 工程惯例覆盖台账」。
每个惯例 id 恰一行：| 惯例 id | 判定 | 依据 |。
判定：PASS / VIOLATION / GATE_DELEGATED / NOT_APPLICABLE / NOT_ASSESSED。
VIOLATION 在下方问题行引用 id + 范例路径；存量违反只作 INFO advisory。无文件无声明则省略。 -->

| 编号 | 严重程度 | 分类 | 问题描述 | 涉及文件 | 修复建议 |
|------|---------|------|---------|---------|---------|
| CR-001 | BLOCKER/MAJOR/MINOR/INFO | 分类名 | 具体问题描述（含代码证据） | `path/to/source-file` | 具体修复步骤 |
| ... | ... | ... | ... | ... | ... |

---

## 四、问题统计

| 严重程度 | 数量 |
|---------|------|
| BLOCKER | N |
| MAJOR | N |
| MINOR | N |
| INFO | N |
| **合计** | **N** |

---

## 五、修复建议摘要

### BLOCKER 级（必须修复）

<逐条列出 BLOCKER 问题的修复要点>

### MAJOR 级（区分必须返修与允许披露）

<逐条列出必须返修项；有效 best_effort 非关键视觉保真 MAJOR 分类写“视觉保真”，如实披露差异，保留原始计数及未关闭状态，不另写视觉债务账>

---

## 六、结论

> harness 只解析下方"审查结论"声明行，且须**恰好填一个**裁决词。可选值（三选一）：通过、有条件通过、不通过 —— 含 BLOCKER 必判不通过；必须返修的 MAJOR 未闭合不得推进；仅剩允许披露的视觉 MAJOR 时通过/有条件通过均接受；均无判通过。声明行留多个或不填 = 歧义/缺失 → harness 判 FAIL。

**审查结论**: <填写单一裁决，删除本占位>

<结论说明：通过理由或不通过原因>

**判定依据**:
- BLOCKER 数量: N
- MAJOR 数量: N
- 判定规则：存在 BLOCKER → 必须判"不通过"；未关闭必须返修的 MAJOR → 不得推进；仅允许披露的视觉 MAJOR → "通过"或"有条件通过"（不假称已关闭）；均无 → 判"通过"
