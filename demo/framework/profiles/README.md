# Project profiles（工程类型模板）

与 `framework/agents/<adapter>/` **正交**：

- **adapter**：Claude / Cursor / generic — 决定入口文件、rules、hooks 等 IDE 集成形态。
- **profile**（本目录）：`hmos-app`、`generic` 等 — 决定 HarmonyOS / 文档型等 harness 能力与 phase-rules overlay。

激活方式：实例根 `framework.config.json` 的 `project_profile.name`（及可选 `sub_variant`）。首次初始化按各 Profile 的 `detect` 识别，识别不出或不止一个命中就问用户。早先的配置没有写平台时沿用 `hmos-app`，那时只支持它；指名的 Profile 不存在、重名或读不成都会报错，不会换成别的。

## 新增平台

新平台在官方开发包（`framework-devkit-<版本>.zip`）里开发，测试通过后构建出带清单的 Framework 再分发。不要直接加进业务工程的 `framework/`，部署新版会整体替换那个目录。建仓、构建和换官方版本的步骤见包内 `DEVKIT.md`，其中的 `acme-node` 样例可以复制改名后使用。

一个平台就是 `profiles/<id>/` 这一个目录，框架其他位置不用登记。`profile.yaml` 必须有，`name` 与目录同名。其余按需添加：`harness/` 实现、`harness/tests/` 测试和 `phase-rules-overlays/`。

`skills/` 放公共 Skill 在这个平台上要用的模板、示例和补充说明。先整个复制 `profiles/generic/skills/`，把 `skill-assets.yaml` 里的 `profile` 改成自己的名字，再按平台改内容。没有它，模块目录、代码图这些 Skill 取不到模板，全局检查也会报出来。

## 加载顺序

1. `config-defaults.json`：为 `framework.config.json` 缺失字段提供 fallback。对象递归填补，数组与标量只在用户未显式配置时采用默认值。`architecture` 不在其中：项目不写就是未启用，Profile 不代填。
2. `profile.yaml`：声明 `capabilities`、`phases_disabled`、`catalog_allowed_module_formats` 与 overlay 目录。
3. `phase-rules-overlays/`：在基础 `framework/specs/phase-rules/*.yaml` 之后合并。
4. `skills/<skill>/profile-addendum.md`：阶段 Skill 的宿主补充说明。
5. `harness/providers/`：当 capability 可执行时由 `framework/harness/capability-registry.ts` 动态 require。
6. `harness/prompts/verify-<phase>.overlay.md`：若存在，追加到 verifier prompt 末尾。

## Capability Provider 契约

每个可执行 provider 模块必须导出：

- `provider.id`：与 `profile.yaml > capabilities.<key>.provider` 一致。
- `provider.capability`：与 capability key 一致，例如 `coding.compile`。
- `provider.exports`：列出 registry 可调用的导出函数。

`capability-registry` 会在调用前校验上述 metadata，并在 provider 缺失、metadata 不匹配或导出函数缺失时给出明确错误。

## 平台提供的工程事实

公共检查不认识具体平台的构建文件和语言。Profile 按需提供以下实现，路径相对 `profiles/<id>/`，接口定义见 `framework/harness/profile-host-loader.ts`：

| 位置 | 实现 | 不提供时 |
|---|---|---|
| `harness/project-structure.ts` | `discoverProjectStructure(projectRoot)`：从平台构建文件给出模块名、包根和源码目录。声明存在但读不了时抛错，不返回空结果 | 用模块卡、`src/`、`app/` 和工程根下的源码定位 |
| 同上 | `scanSourceDirectories(projectRoot)`：实际存放本平台源码的目录，供发现未声明的源码 | 不做这项提示 |
| `harness/coding-host-rules.ts` 的 `profileCodingHost` | `openSourceReferences(projectRoot)`：返回能分析的文件、每条引用指向的工程文件，以及一个包的出口。只报告事实，层间许可由公共检查判断 | 按 TS/JS/ArkTS 通用语法读取，其他语言的源码报为未核对 |

这些实现只能使用 `framework/harness` 已安装的依赖。模块位置不等于写入授权。

## 平台提供的编译和测试

| 能力 | 实现 | 约定 |
|---|---|---|
| `coding.compile` | `harness/coding-host-rules.ts` 的 `profileCodingHost.compileProject(ctx)` | 调用本平台工具链编译整个工程，返回检查结果、实际命令和退出码 |
| `ut.run`、`device_test.run` | `harness/providers/<provider>.ts` 的 `runRequestTests(ctx)` | 只跑请求点名的测试，总数和失败数取自工具原始输出，原始日志写进 `ctx.reportDir` 并列入 `evidence_paths` |

不支持的能力在 `profile.yaml` 里标 `severity: SKIP`，请求它时会如实说明平台没有这项能力。

`profileCodingHost` 还要带上 `runStructureChecks`、`runTraceabilityChecks` 和 `checkCodingCompile`，缺一个就整体不加载。它们属于早期阶段流程，本版不调用，返回空数组即可。

## 测试

- **单测**：`harness/tests/unit/<名称>.unit.test.ts`，导出 `runAll`。
- **fixture**：`harness/tests/fixtures/<平台>/<用例>/`，由 `INPUT/`（一个小工程）、`CMD.json`（例如 `{ "phase": "catalog" }`）和 `EXPECTED.json`（预期的检查结果）组成。逻辑路径不得与别处重复。

两者都自动发现。在源码仓根或开发包的 `devkit/` 下运行：

```bash
npm test -- --profile <id>   # 这个平台目录下的全部单测和 fixture，开发时用
npm test                     # 完整回归，提交前用
```

测试不进发布件。消费者发布件中的 `npm test` 执行全局检查。
