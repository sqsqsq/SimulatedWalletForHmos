# 模块画像推断 Prompt

> 当 AI 需要为**单个模块**生成画像草稿时，按本 prompt 执行。
> 本 prompt 假设：用户已通过 `/catalog-bootstrap <ModuleName>` 指定了目标模块。

---

## 输入信号采集顺序

对指定模块 `<ModuleName>`（设其包根为 `<PACKAGE_DIR>/`：先看构建声明，再看已有卡片的 `package_path`，都没有时用实际找到的目录，不按层名去拼），按下列**优先级**采集输入：

### 1. 架构文档锚点（最高优先级）

```
Read doc/architecture.md
```

搜索 `<ModuleName>` 关键字，提取：
- 该模块的"一句话职责"（通常就在模块清单表格里）
- 它所处的"层"和"子层"（若文档有写）
- 它与兄弟模块的依赖关系描述

**如果 architecture.md 里有 `<ModuleName>` 的原文描述**：
- `one_liner` 直接复制，不要自己改写
- `responsibilities` 从相邻段落提取
- `sub_layer` 从"顶层 / 中间 / 底层"字样提取

**如果 architecture.md 没有**：降级到 Step 2。

### 2. 模块 README

```
Read <PACKAGE_DIR>/README.md  (若存在)
```

作为辅锚点，补充 architecture.md 未覆盖的内容。

### 3. oh-package.json5（必读）

```
Read <PACKAGE_DIR>/oh-package.json5
```

提取：
- `name` 字段 → 用来校验 `<ModuleName>` 拼写
- `dependencies` 字段 → 该模块依赖哪些模块（只作事实记录，不能反推它属于哪一层）

**不要**从 `oh-package.json5` 推断 `format`；`format` 见 Step 3.5 / Step 3.6 兜底。

### 3.5 module.json5（判定 `format` 时必读，若存在）

```
Read <PACKAGE_DIR>/src/main/module.json5
```

若文件存在，读取 `module.type`，按下表映射 `format`（**优先于** build-profile 兜底）：

| `module.type` | `format` |
|---------------|----------|
| `entry` / `feature` | `HAP` |
| `har` | `HAR` |
| `shared` | `HSP` |

若 `module.type` 不在上表 → 改走 Step 3.6 build-profile 兜底；兜底后仍无法映射，或两处来源给出互相冲突的值时，**停下来问用户**，不要臆造。

若文件不存在 → 本步跳过，改走 Step 3.6 build-profile 兜底（见 `### format`）。

### 3.6 build-profile.json5 兜底（仅当 Step 3.5 无结果时）

```
Read 工程根 build-profile.json5
```

在 `modules[]` 中找到 `<ModuleName>` 对应条目，读取其 `type` 字段，映射规则与 Step 3.5 相同（`entry`/`feature` → HAP，`har` → HAR，`shared` → HSP）。

### 4. 导出入口文件（必读）

```
Read <PACKAGE_DIR>/oh-package.json5
```

- 读取 `main` 字段确定 HAR/HSP 库模块导出入口相对路径（常见 `index.ets` 在模块根，或 `src/main/ets/index.ets`）
- 再 Read `<PACKAGE_DIR>/{main}` 指向的文件（若存在）

提取所有 `export { ... }` / `export class X` / `export function y` / `export interface Z`：
- 保留 ≤ 10 个最主要的符号
- 写到 `key_exports` 数组
- 这些符号本身就是"对外核心能力"的强提示，可以反推 `responsibilities`

**HAP 模块通常没有库模块导出入口**，改读 `EntryAbility.ets`，`key_exports` 填 `[]`。**HSP 与 HAR 一样**有 Index.ets 导出入口。

### 5. 目录树（必读，只看结构不看内容）

用 `Glob` / `ls` 列出 `<PACKAGE_DIR>/src/main/ets/` 下**深度 ≤ 3** 的目录结构，识别：

- 有 `shared/` `data/` `domain/` `presentation/` 四层 → 是业务库模块（HAR/HSP，`format` 以 `module.json5` / `build-profile` 推断结果为准）
- 有 `pages/` `components/` → Feature 层的 UI 承载模块
- 有 `repository/` `service/` → 有业务能力的公共模块
- 有 `util/` `helper/` → 工具性质模块

**禁止**：打开任何具体 `.ets` 文件内容（除 oh-package main 指向的导出入口已读）。

### 6. 极少量关键文件头部（可选）

若前 5 步信号还不够判断职责，最多读 3 个文件的头部 60 行，文件选择优先级：

1. `presentation/pages/*.ets` 中的任一个（看页面名推业务）
2. `data/repository/*.ets` 中的任一个（看数据模型推能力）
3. `domain/service/*.ets` 中的任一个（看服务类推对外契约）

**禁止**：为了凑字段而批量读实现文件。

---

## 字段推断规则

### `name`

严格等于目录名 / `oh-package.json5.name`。如果两者不一致，**停下来问用户以哪个为准**，不要自动选。

### `layer`

`framework.config.json` 没有 `architecture` 时，项目没有启用分层约束：不填，也不要按目录名猜一个；`doc/architecture.md` 对该模块有明确的层次说法时可以照抄。

已启用时必须填 `architecture.outer_layers[].id` 中的一个。依据依次为 `doc/architecture.md` 中该模块的归属说明、模块所在的层目录（层名就是工程顶层目录时）。层名与目录名无关、文档与约束对不上，或匹配到多个时，在草稿里写明缺口并报告给用户，不要猜；不需要修改本 prompt。

### `sub_layer`

只在 architecture.md 明确标注（如"顶层/中间/底层"）时填写。
- 有明确标注 → 填对应值
- 无标注 → 填 `null`

**禁止**：从代码猜子层。

### `format`

**推断顺序（强制，不可跳步）：**

1. **Step 3.5**：Read `<PACKAGE_DIR>/src/main/module.json5`（若存在）→ 取 `module.type` 映射：
   - `entry` / `feature` → `HAP`
   - `har` → `HAR`
   - `shared` → `HSP`
2. **Step 3.6 兜底**：Step 3.5 无文件或无可用 `type` 时，Read 工程根 `build-profile.json5`，在 `modules[]` 找该模块条目，按相同映射取 `type`。
3. 两处都没有时留空并在草稿里写明缺口。

**禁止**：仅凭所在目录、目录结构（如四层 shared/data/domain/presentation）或 oh-package.json5 直接写 `format`。

### `one_liner`

**一句话**描述该模块的对外核心价值。优先级：

1. architecture.md 里的原文（最高）
2. README.md 里的概述第一句
3. 基于 Index.ets 主要导出符号的推断

**反例**（禁止写成这样）：
- "xxx 模块" ← 重复模块名，没信息
- "提供 xxx 相关功能" ← 空话
- "负责 xxx 业务" ← 模糊

**正例**：
- "公共页面承载模块（首页 / 我的 / 设置 / 列表区 / 次级入口等）"
- "跨 Feature 的卡片统一管理：CRUD / 状态订阅 / 功能代理"

### `responsibilities`

3~6 条，每条都要能回答"这个模块**对外**提供什么？**独占**持有什么数据？"：

- 不要写实现细节（"调用了 X 接口"）
- 不要写通用技术能力（"提供日志"← 这是基础能力模块的事）
- 要写对外契约（"提供 CardRepository 统一增删改查卡片数据"）

### `NOT_responsible_for`（**最重要的字段**）

这是防 scope creep 的核心。要求**至少 3 条**。每条都应该对应一个"曾经有人想把 XX 塞进这个模块但错了"的反模式。

如何生成：

1. **看 easily_confused_with 的反面**：如果 A 容易被误当成 B，那 A 的 `NOT_responsible_for` 就应该写"B 的职责"
2. **看层级反面**：
   - HAP 层 → `NOT_responsible_for` 写"任何业务逻辑 / 页面 UI / 数据模型"
   - UI Feature 层 → 写"后端数据能力 / 跨 Feature 的通用服务"
   - CommonBusiness 层 → 写"页面 UI / 具体卡种业务"
   - BusinessBase 层 → 写"业务功能 UI / 具体数据模型"
   - SystemBase 层 → 写"业务相关逻辑"
3. **从 architecture.md 取**：若架构文档里有"本模块不负责 ..."之类的原文，直接复制

**硬规则**：若真没任何线索，**至少填 2 条层级反面**，宁可粗不能空。

#### 反向自检（**强制，draft 落地前最后一步**）

草稿 `NOT_responsible_for` 和 `typical_business_terms` 都写完后，做一次机械字符串扫描：

```
for each term in typical_business_terms:
  for each nrf in NOT_responsible_for:
    if term (normalized: 去空格/标点) 是 nrf (normalized) 的子串:
      → 触发自相矛盾告警
```

命中 → **必须**二选一修复，不允许带冲突入库：

| 选项 | 动作 | 何时选 |
|---|---|---|
| A. 从 `typical_business_terms` 移除该词 | 直接删 | 该词实际不归本模块（放进去只是手一滑） |
| B. 在对应 `NOT_responsible_for[i]` 原文里加消歧规则 | 把原文改成"X 指 A 时属本模块；指 B 时不属（详述 B 属何模块）" | 同词多义（示例：同一应用里「账户」可能指「系统登录身份」vs「业务侧账户」） |

**为什么要反扫**：下游 glossary 阶段的 `infer-glossary-term.md` Step 1.5 会因这种冲突把命中置信度从 high 降到 medium——但**最干净的防线是 catalog 自己不出冲突**。Harness `--phase catalog` 会有一条 `typical_vs_not_responsible_conflict` 扫描把这类遗漏抓成 WARN，可作二次兜底，但 AI 自己就该主动解决。

**弱模型友好提示**：这是一步"for 循环 + 子串判定 + 编辑 yaml"的机械动作，不需要推理。**禁止跳过**。

### `typical_business_terms`

业务团队 / PM / 用户在口头或 spec 里会怎么叫这个模块？例如：

- `FeatureDemoShell` 模块 → ["首页", "我的", "任务列表页", "设置页"]
- `ItemCatalogService` 模块 → ["条目目录", "内容聚合", "本地缓存条目"]

**信号来源**：
- architecture.md 里该模块的自然语言描述
- Index.ets 里导出的 Page 类名（去掉 "Page" 后缀）
- `src/main/resources/.../string.json` 里的显示文案（若能识别属于该模块）

**禁止**：把技术名（类名、函数名）当业务术语。这里要的是"自然语言"。

### `easily_confused_with`

只在**有证据**时填。证据来自：

1. architecture.md 里同层相邻模块，名字字面相似（如 XxxManager vs XxxCenter）
2. 已有 catalog 中已注册的其他模块，它的 `easily_confused_with` 里提到了本模块
3. 用户明确说"这个模块容易跟那个搞混"

每条必须包含：
- `module`: 另一个模块的 name（必须存在于 catalog 中，或在本轮批量建中）
- `disambiguation`: **判定规则**，格式推荐："如果 spec 说 A → 本模块；如果说 B → 另一模块。判定：..."

**禁止**：只因为两模块字面相似（如都叫 Card）就列为 easily_confused。要有语义歧义的实锤。

### `key_exports`

从导出入口文件（oh-package.json5 → `main`）直接取，保留 ≤ 10 个最主要的。保留顺序：Page > Class > Interface > Function > Constant。

### `entry_file`

- HAP → `<PACKAGE_DIR>/src/main/ets/entryability/EntryAbility.ets`（或该工程实际路径）
- HAR / HSP → `<PACKAGE_DIR>/{oh-package.json5 main}`；无 `main` 时用 `<PACKAGE_DIR>/index.ets`；项目启用了架构约束时用其 `cross_module_exports_file` 指定的文件名

### `package_path`（可选）

包根的工程相对路径。构建声明已给出位置时不填；没有可用声明，或同名包需要指明是哪一个时才写。只写实际存在的包根，不用层名、入口文件的父目录去推。

---

## 输出格式

把推断结果写到：

```
doc/catalog-staging/<ModuleName>.yaml
```

严格遵守 `` `profile-skill-asset:catalog-bootstrap/module_card_template` `` 的结构（占位符解析见 `framework/skills/README.md` 的 “Profile skill asset protocol”；勿写死某 profile 的物理路径）。

**必填写入：**
- `selection_status: pending`（不要擅自改 selected）
- `generated_by`: 你的模型标识
- `generated_at`: 当前时间（YYYY-MM-DD HH:mm:ss）
- `signals_used`: **如实**填你实际读过的信号（用户会据此判断你的推断是否可信）
- `module.*`: 按上面规则填

---

## 完成后（**默认交互式确认，不要要求用户手改文件**）

staging 写完后，**不要**吐原始 YAML，也**不要**停止等用户 offline 改 flag。按 `SKILL.md Phase A Step 5` 的流程：

### 1. 在对话里展示人友好的草稿汇总

格式严格照 `SKILL.md §5.1`，包含：
- Layer / Sub-layer / Format
- One-liner
- Responsibilities（编号列）
- NOT_responsible_for（编号列）
- Easily_confused_with（每条含 disambiguation 一行）
- Key_exports / Entry_file
- Signals used（✓/✗ 列表，对应 `signals_used`）

### 2. 问用户一个问题（只问一次，不要用复杂选项轰炸）

> 请选择：
>   `y` 确认并合并
>   `e <修改指令>` 修改某字段
>   `s` 跳过
>   `q` 作废

### 3. 按用户口头回应自主处理

| 回应 | 动作 |
|------|------|
| `y` / 确认 / OK | ① 改 staging 的 `selection_status: selected`（git 能抓到这一瞬间）<br>② 只取 staging 的 `module:` 子树追加/替换到 `doc/module-catalog.yaml`（`generated_by` / `signals_used` 等元数据**不进**主 catalog）<br>③ **删除** staging 文件（审计靠 git 历史，不用 `_merged/` 归档）<br>④ 报告"已合并并删除 staging"后停止 |
| `e <指令>` | patch staging 对应字段 → 回到第 1 步重新展示 |
| `s` / 跳过 | staging 保留，告知"下次回来说'继续确认 <ModuleName>'即可" |
| `q` / 作废 | 删 staging |

**禁止**：
- 在未收到明确 `y` / `确认` 前写入 `doc/module-catalog.yaml`
- 把 `好的` / `嗯` / `收到` 等暧昧回复当作 `y`——必须再问一次"y 吗？"
- 一次对话连续处理下一个模块（必须让用户另起 `/catalog-bootstrap <NextModule>`）
- 折叠 / 截断 `NOT_responsible_for` 与 `easily_confused_with`（Scope 守门关键字段）
