# 在决定前找项目依据

本页适用于所有角色，只说明如何定位启用知识、按条件读原文与按权限举证，不向只读或独核角色授予写入权限、作者命令或代签权。

从本次签发路径中 `/devops/base/` 之前的目录取得 `<ext>`（也可读工程根 `framework.config.json` 的 `paths.extension_dir`，未配置时用 `doc/extensions`）。只读角色或无命令权限时，用获准的文件读取工具直接打开 `<ext>/devops/knowledge/manifest.yaml`，仅按清单所在目录读 `enabled: true` 的条目（停用项不采用）。获准运行查询的作者角色可从工程根运行 `node "<ext>/devops/base/hooks/shared/knowledge-task.mjs" --project-root "."`，固定输出 `{ status: "ok" | "incomplete", manifest_path, enabled: [{ id, path, kind, form, applies_when }], disabled: [{ id, path }], issues: [{ path, code, category, owner?, message }] }`——单条坏项时返回 `status: "incomplete"` 并退出码 `1`，同时保留其余合法 `enabled` 项继续消费；区分缺 YAML 读取器（`category: "environment"`）与文件语法错误（`category: "syntax"`），不把坏件当作“无约束”，合法空清单见 `entries: []`。在首次会改变行为的选择前，按 `applies_when` 以 UTF-8 读完整适用段与末尾相邻例外；遇乱码或截断按原件路径与章节行号续读，不遍历整仓猜关键词。

- **项目事实（`facts`）**：查接口、能力边界和实际用法；查询头部通过不签正文，项目实际采用哪个方法仍须回工程真实调用核参数、返回与副作用。
- **项目规约（`constraints`）**：先读生效条件、强制力、验证责任与真正例外；不同文件出现相同条目编号时，按“来源文件 + 条目编号”共同定位，不按裸编号混认。红线命中即落实；基线例外须有依据与补偿；建议按实际取舍。纯人工评审条目（处置以 `（评审动作）` 起头）交人工责任方，不造代码义务或假单测。带编号的落法附注随该条，未带编号的域内通则按全域核。
- **模式与方法（`patterns` / `facts × halves`）**：从上篇适用与排除条件追到对应下篇的角色、实际接口、交接次序与验证，不得止于清单上的名字。

**角色边界与独立核验举证**：
- 作者将实际命中的知识落入正式设计决定、代码与验收并记录真实路径（直改落入实现与验证）；严禁把命中路径列表直接冒充“已采用”，严禁将全量业务知识抄入根入口或在源码中伪造维护性规约编号注释；原委托明确点名独立规格或方案文件时另交指定文件。企业成文规则的 `rule_refs` 随原请求交接，不加入项目知识目录；工程知识与企业成文策略各自独立启停、互不影响。
- 独立核验者先核用户事实与当前正式候选，再核适用规则与代码实际出口；项目知识本身不是用户授权或运行证据。二级项目知识正文变化而直接签发入口页未变时，宿主 `sameExtensionVerifierKnowledge` 不会自动失效，不得把本地适配摘要说成宿主自动重验。设计对照中，只有本次直接签发且已启用的知识原件本身确立共用义务时，才将该直接签发绑定的 `path` 与 `resource_sha256` 写入 `knowledge_findings[].knowledge_ref`；二级项目知识文件仅在 `difference` 或 `actual` 中说明路径、版本与适用差异，严禁将未直接签发的文件填进 `knowledge_ref` 或 `results[].evidence`，也不得以本入口页替代未签发规约作证。施工核验中 `results[].evidence` 只引用当前候选实际文件、本次授权的逐例观测或直接签发且匹配该判词的知识原件，已签知识另作补充写入 `knowledge_evidence`；候选违反质量要求时按事实归入 `review.defects`（后果仅取宿主支持的 `correctness`、`authorization`、`budget` 或 `recovery`），不把一般建议冒充阻断。

