# testing 阶段 · 扩展要求（写之前读这一页）

> 读者：真机测试阶段的作者。时机：动笔前读一遍；门禁报错时回到「门禁会拦什么」。

> **写前入口（三种作者进入方式，不增写卡自造职责）**：
> 1. **经 Story 前台派发的 CU**：读前台 `story-cli dispatch --feature <FID> --phase testing` 备好的 `<cu>/cu-requirement.md` 与 `<cu>/context/cu-obligations-testing.md`（首块及全部续块），重入认当前身份。
> 2. **裸原生 CU（含合法无 Story 的 B7）**：不预制也不由作者自写卡，直读本次原生请求或原文、`contracts.yaml`、`acceptance.yaml`、设计来源及有效知识；需要动态汇集时调只读 `knowledge-task.mjs --project-root <根> --feature <FID> --action testing --read-obligations`，不改 usage 计时。
> 3. **普通非 CU Feature**：不经 CU 制备或制卡，直读当前原生请求、`contracts.yaml`、`acceptance.yaml` 与原生装配的 `knowledge_context`/`knowledge_facts` 实际知识正文与义务，不改 usage 计时。
> 本阶段原生执行与闭环按 `harness-runner.ts --phase testing --feature <FID>`、`--execute-verifier` 与 `--sync-closure`（`usage.py --finalize` 过渡记账沿原 `.usage-input.json` 口径，S06 随脚本切换）。

**契约实体上的 `must` 定本次义务**：plan 已经把每条规约要求挂到扛着它的实体上，本阶段不重新判断适用性、不改选型。要弄清义务背后的方法、语义或项目协议时，查它指回的原知识（`must.source_ref` 指的规约条目、选中的模式、相关项目事实，都在激活清单里）；真实接口以代码为准。契约与知识、代码对不上时回 plan 改，不在本阶段绕过。

**本阶段是最后一道关**——这些约束再往后就没有验证环节了。

## 一、读哪几个文件

| 文件 | 拿什么 |
|---|---|
| `contracts.yaml` | 各实体上的 `must`——`verify` 决定谁来验 |
| 需求根目录的 `acceptance.yaml` | `knowledge_refs` 列着这条义务出自的规约条目（与 `must.source_ref` 相同）的验收条目，按它的 `device_focus` 走查 |

## 二、产出形态

**`must.verify` 就是分派单源**：

| verify | 本阶段 |
|---|---|
| `device` | 只由实机验——**必须覆盖** |
| `both` | UT 与实机都要——**也必须覆盖** |
| `ut` / `review` | **本阶段不适用** |

按验收条目的 `device_focus` 走查或测量，给**可复核证据**：截图、数值、日志。

**「已验证」三个字不构成结论**——只写「符合要求」而没有可复核证据的，记为未验证。

确实到不了的（环境不具备、依赖未就绪），诚实写「待验证 + 阻塞原因」，不要标成已验证。
**未到达的阶段不得称已验证，这条比覆盖率重要。**

## 三、跑哪条命令

```
cd framework/harness && npx ts-node harness-runner.ts --phase testing --feature <需求名>
```

阶段闭环之后按本页开头的收尾命令记完（`--finalize --phase testing`），成功后再交付、进下一阶段或提交代码。

## 四、门禁会拦什么

- `verify` 为 `device` / `both` 的义务在本阶段没有覆盖，也没有说法。
- 结论只有「已验证」「符合要求」而没有可复核证据。
