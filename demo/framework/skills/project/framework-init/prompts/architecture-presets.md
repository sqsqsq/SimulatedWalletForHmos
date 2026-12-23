# 架构约束（可选）

`framework.config.json` 的 `architecture` 是一整套可选约束：有哪些外层、谁能依赖谁、模块内怎么分层、跨模块从哪个文件导入。没有这个键就是没启用，框架不会代填。模块放在哪个目录、入口文件是什么，由平台和模块卡给出，和它无关。

**只在用户主动要启用或修改时使用本页。** 初始化不为它提问，也不按目录名猜。

## 启用或修改

1. 弄清要约束什么。用户说的话和已有架构文档算依据，目录长得像分层不算。
2. 按工程里真实的模块起草**整套** `architecture`。它必须完整，缺字段、空分层、引用不存在的层、依赖成环都会报错，不能先写一半。
3. 把整套内容和影响一起给用户看：现在有哪些代码会违反它，哪些检查以后会不通过。用 registry **`init.architecture_preset`** 确认一次。
4. 用户采用后写进 `configWritePayload.architecture`，按 [SKILL.md](../SKILL.md) S3 的「逐项执行」写入，写入前会完整校验。用户自己改好了 `framework.config.json` 的，直接重跑初始化，校验相同。
5. 看现有代码是否符合：在 `framework/harness` 运行 `npm run compile -- --project-root <repo-root> --architecture-only --target <源码文件>`。路径相对工程根，`--target` 可以重复，挑跨模块引用多的文件。
6. `doc/architecture.md` 写了分层的，同步改。

不再需要约束时，从配置里删掉整个 `architecture` 键再重跑初始化。写成 `null` 或空对象会报错，不等于没启用。

## 字段

| 字段 | 含义 |
|------|------|
| `outer_layers[].id` | 外层名称，模块卡的 `layer` 用它 |
| `outer_layers[].can_depend_on` | 可以依赖哪些外层，整体不能成环 |
| `outer_layers[].intra_layer_deps` | 同一外层的模块之间：`forbid` 不能互相导入；`dag` 可以，但不能成环；`sublayer` 再分子层 |
| `outer_layers[].sublayers[]` | 只在 `sublayer` 时填写，要写全 `id`、`members_pattern_or_list`、`can_depend_on_sublayers` |
| `module_inner_layers` | 模块内的分层，从被依赖的一端写起，后面的可以导入前面的 |
| `inner_dependency_direction` | 目前只支持 `upward` |
| `cross_module_exports_file` | 跨模块只能从这个文件导入 |

各平台的完整示例取 `` `profile-skill-asset:framework-init/preset_5_layer_sample` ``。示例只说明写法，不是默认值，不要原样写进工程。
