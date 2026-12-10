# coding 阶段 · 扩展要求（写之前读这一页）

> 读者：编码阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种作者进入方式，不增写卡自造职责）**：
> 1. **经 Story 前台派发的 CU**：读前台 `story-cli dispatch --feature <FID> --phase coding` 备好的 `<cu>/cu-requirement.md` 与 `<cu>/context/cu-obligations-coding.md`（首块及全部续块），重入认当前身份。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：不预制也不由作者自写卡，直读本次原生请求或原文、当前 CU 原生验收与 `contracts.yaml`、设计来源及有效知识；需要动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action coding --read-obligations`，不改 usage 计时。
> 3. **普通非 CU Feature**：不经 CU 制备或制卡，直读当前原生请求、`contracts.yaml` 与原生装配的 `knowledge_context`/`knowledge_facts` 实际知识正文与义务，不改 usage 计时。
> 本阶段原生执行与闭环按 `harness-runner.ts --phase coding --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（`usage.py --finalize` 过渡记账沿原 `.usage-input.json` 口径，S06 随脚本切换）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`——`text` 是这条义务在这个实体上具体要做什么，`verify` 是谁来验 |
| 被选中的那个设计模式知识（在 `devops/knowledge/manifest.yaml` 的 `entries` 里） | form 为 halves 的**下篇全文**，节名以知识为准（读法见 `skills/story/reference/knowledge/protocol.md`「设计模式」一节） |

`must.text` 已经带着本需求的专名；它引用契约里其它实体的定义时照那份定义写，封装与接口的实际签名以源码为准。项目事实里的应用方法与参考骨架用来理解怎么落，不用来改契约。

## 二、产出形态

产出就是代码本身。任务是**让挂着 `must` 的那个实体在代码里真实存在并承担那件事**：
`must` 挂在模型的字段上，代码里就真的有那个字段；挂在类的方法上，那个方法就真的做那件事；
挂在组件的状态上，那个状态就真的参与控制。

在 `pattern_roles` 里承担模式角色的实体，按该模式文档的**下篇**落结构——角色实体建出来还要**被调用**。
建了一个角色却没有任何地方用它，等于这个模式只落在了名字上。

**证据就是挂着义务的那个实体的代码**；证据怎么取由 `must.verify` 定（`ut` / `device` / `both` 交 UT 与真机，
`review` 交 verifier）。落不了地就回 plan 改 `must`。源码里不写规约编号、规约原文或 `must.text` 的复述，
注释只写这段代码的意图——追踪链是 `acceptance.yaml` 的 `knowledge_refs` → 契约的 `must.source_ref` → UT 用例名里的 `[AC-N]`。

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase coding --feature <需求名>
```

阶段闭环之后按本页开头的收尾命令记完（`--finalize --phase coding`），成功后再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- `must` 挂着的实体在代码里找不到（文件建了，但里面没有那个类 / 字段 / 枚举；只写在注释里不算）。
- 规约自带**探针**的，门禁对形态匹配的每处落点自动跑，四种形态：某个形态不得出现、某个形态须在方法体内出现、
  实体须在定义文件之外被引用、命中次数恒等。规约写了「阻断：」的，那个形态本身就是要求：红线不过即拦，
  基线不过记这一处未落实（review 要写依据）；没写的只是取证线索，不过只记证据缺口。报错给到**文件与行号**。
- 注释里写了激活清单里的规约编号，报到行号。
- 在 `pattern_roles` 里承担角色的实体，在定义文件之外**没有任何调用**。
  （注释里提到不算——门禁扫描前会把注释抹掉。）

探针扫描 0 个文件时，门禁把「形态可能不匹配本工程」作为告警写进审查提示（本阶段报告目录里 `ai-prompt.md` 的 Lifecycle hooks 一节），
那说明探针或落点有一个写错了，
**不是**代码没问题。

**只在注释或文档里写「已按要求处理」而代码里看不出的，等于没做**——本阶段的证据是代码本身。
