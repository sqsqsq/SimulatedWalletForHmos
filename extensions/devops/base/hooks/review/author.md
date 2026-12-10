# review 阶段 · 扩展要求（写之前读这一页）

> 读者：审查阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种作者进入方式，不增写卡自造职责）**：
> 1. **经 Story 前台派发的 CU**：读前台 `story-cli dispatch --feature <FID> --phase review` 备好的 `<cu>/cu-requirement.md` 与 `<cu>/context/cu-obligations-review.md`（首块及全部续块），重入认当前身份。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：不预制也不由作者自写卡，直读本次原生请求或原文、`contracts.yaml`、diff、设计来源及有效知识；需要动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action review --read-obligations`，不改 usage 计时。
> 3. **普通非 CU Feature**：不经 CU 制备或制卡，直读当前原生请求、`contracts.yaml`、diff 与原生装配的 `knowledge_context`/`knowledge_facts` 实际知识正文与义务，不改 usage 计时。
> 本阶段原生执行与闭环按 `harness-runner.ts --phase review --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（闭环结算走 `usage.mjs --finalize --phase review`）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`（`text` 是这条义务在这个实体上要做什么）；在 `pattern_roles` 里承担模式角色的实体 |
| 本轮 diff | 结论要指向 diff 里的**具体位置**，不是指向规约原文 |
| `must.source_ref` 指回的规约条目、选中的模式与相关项目事实 | 判实现是否按义务的原意与项目方法落了，不重新判适用 |

## 二、产出形态

审查报告里须有一节 **`## 知识义务复核`**，契约里的**每条 `must` 一行**——同一规约挂在两处就是两行，
落点列照抄 `must` 所在实体的路径：

```
| rule | 落点（契约实体） | 落实位置（文件:符号） | 结论 | 依据 |
|---|---|---|---|---|
| <条目编号> | <如 components.X.state.y> | <文件:类或方法> | 落实 / 未落实 / 不适用 | <据什么这么判> |
```

契约实体 `pattern_roles` 里的模式也要有行，rule 列照抄它的 `pattern_ref`：核实现是否按该模式的结构落——角色是否各就各位、
上下文所有者是否唯一、失败是否有单一收敛者。

每条义务二选一：**真实证据**（落在哪）或**显式不适用 + 理由**。不能什么都不写——
缺席与「做过但没写」在产物上事后完全同形，而只有前者是缺陷。

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase review --feature <需求名>
```

阶段闭环之后按本页开头的收尾命令记完（`--finalize --phase review`），成功后再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- 缺 `## 知识义务复核` 节，或某条 `must`（按 rule + 落点）没有行；结论列不是三者之一。
- **红线**规约的落点判「未落实」——红线不能带着未落实交付；**基线**判「未落实」要写依据，建议不拦。
- 结论指不出 diff 里的位置——写「已按要求处理」而给不出文件与符号的，等于没核。
- 标「不适用」但依据不具体——「不适用」三个字不构成依据，要写清本次变更为什么碰不到它。

**上游阶段声明过、本次变更里却找不到落点的，正是本阶段该抓的。**
照 `must.text` 说的那件事核，不要退回去复述规约原文。**调用出现过只是形态证据**：探针命中、代码里有那一行，不证明覆盖、时机与取值对；行为要对着业务路径看，能运行的交给 `must.verify` 指定的执行体。
