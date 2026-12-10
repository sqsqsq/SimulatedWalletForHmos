# ut 阶段 · 扩展要求（写之前读这一页）

> 读者：UT 阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种作者进入方式，不增写卡自造职责）**：
> 1. **经 Story 前台派发的 CU**：读前台 `story-cli dispatch --feature <FID> --phase ut` 备好的 `<cu>/cu-requirement.md` 与 `<cu>/context/cu-obligations-ut.md`（首块及全部续块），重入认当前身份。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：不预制也不由作者自写卡，直读本次原生请求或原文、`contracts.yaml`、`acceptance.yaml`、设计来源及有效知识；需要动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action ut --read-obligations`，不改 usage 计时。
> 3. **普通非 CU Feature**：不经 CU 制备或制卡，直读当前原生请求、`contracts.yaml`、`acceptance.yaml` 与原生装配的 `knowledge_context`/`knowledge_facts` 实际知识正文与义务，不改 usage 计时。
> 本阶段原生执行与闭环按 `harness-runner.ts --phase ut --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（`usage.py --finalize` 过渡记账沿原 `.usage-input.json` 口径，S06 随脚本切换）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`——`verify` 决定谁来验 |
| 需求根目录的 `acceptance.yaml` | `knowledge_refs` 列着这条义务出自的规约条目（与 `must.source_ref` 相同）的验收条目，按它的 `ut_focus` 写断言 |

## 二、产出形态

**`must.verify` 就是分派单源**，不必另找豁免清单：

| verify | 本阶段 |
|---|---|
| `ut` | 只由 UT 验——**必须覆盖** |
| `both` | UT 与实机都要——**也必须覆盖** |
| `device` / `review` | **本阶段不适用**，报「不适用」即可 |

不由 UT 验的条目不必也不应为它硬造用例。

每条义务二选一：**真实证据**（哪个用例覆盖了它）或**显式不适用 + 理由**。不能什么都不写。

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase ut --feature <需求名>
```

阶段闭环之后按本页开头的收尾命令记完（`--finalize --phase ut`），成功后再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- `verify` 为 `ut` / `both` 的义务在本阶段没有覆盖，也没有说法。
- 标了 `ut` / `both` 却在 `acceptance.yaml` 里找不到 `knowledge_refs` 列着它出自条目的验收条目
  ——那样本阶段无从知道该覆盖哪个场景。
- 用例名对得上而断言不相干——判据是**用例是否真的覆盖了那个场景**，
  不是用例名里有没有出现该域的词。按验收条目的 `ut_focus` 写断言。

断言对准义务说的可观察行为（产生了什么、何时、几次、带什么值），不对准「调用了某个封装」。

覆盖不了就回 plan 核实际验法——场景确实 UT 验不了时，由 plan 修正 `must.verify`；不要为过检查改分派，也不要留一条名字对得上、断言不相干的用例充数。
