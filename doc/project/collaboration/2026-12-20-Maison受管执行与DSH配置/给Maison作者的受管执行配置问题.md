> [!NOTE]
> **[已解决关闭 · 归入 `2.0.10-rc.5..rc.7` 历史归档]** 上游已在 `8961d130+` 通过 `managed-subagent-model-patch.yaml` 解决并在 `RC.8 / RC.10` 实跑验证通过。现行台账见 [Maison契约与问题台账](../Maison契约与问题台账.md)。

# 受管执行在 DSH 0.3.0-rc.2 上被宿主 profile 的一处设置拦住

Maison 团队好，

我们在 DSH 0.3.0-rc.2 上跑 3.1.0 candidate-05（源 `dd32b9a0`）的真实受管流程，受管写作起不来：框架在发起模型请求前拒绝，返回 `provider_authorization_unsupported`。报错没有点名是哪个组件。我们导出受管启动的生效配置、照框架的规则复算后，定位到白名单之外的一个 entry：`subagent-model-selection-settings`。它来自我们 profile 里为自家会话开启的子代理模型选择。

我们理解受管执行要保证后台进程的能力面。写这封信，是因为这次拒绝让宿主只能二选一：改自己的 profile（影响与 Maison 无关的会话），或者等框架更新。想请你们看四件事：短期怎么解这一例，拒绝怎样才可行动，受管启动是否继续依赖宿主 profile，以及支持的 DSH 版本范围。

```mermaid
flowchart LR
  P["宿主 headless profile<br/>含 insert 的 entry"] --> E["受管启动的生效配置"]
  M["Maison 受管 patch<br/>按已知 id 关闭组件<br/>不知道的 id 不会被关"] --> E
  E --> C{"白名单校验"}
  C -->|有白名单外 entry| R["拒绝：provider_authorization_unsupported"]
  C -->|通过| L["后台模型进程"]
```

## 1　现象

先由前门准备请求：

```
npm run check:component-blueprint -- --project-root <工程根> --blueprint <需求编号> --prepare-source --json
```

它返回 `request_file`。再在工程根的 `framework/harness` 下执行受管交付：

```
npm run check:component-blueprint -- --project-root <工程根> --blueprint <需求编号> --request-file <请求文件> --deliver-publication --json
```

返回（原文节选，`受管执行限定` 指这次启动的受管配置）：

```json
{
  "status": "waiting",
  "reason": "provider_authorization_unsupported: DSH 受管执行限定包含未获准的原生或外部工具组件；未启动模型请求",
  "wait_kind": "external"
}
```

消费模型只能自己写 Story、自己实现，并自报“独审未执行”。

## 2　复现

版本：Maison 3.1.0 candidate-05（源 `dd32b9a0`）；DSH 0.3.0-rc.2。

宿主 profile 文件 `~/.dsh/profiles/headless/cordis.patch.yml` 里有两段。组件是 DSH 自带的子代理工具设置项，这两段是我们加的，为了让自己的 headless 会话能显式指定子代理的 provider 和 model。校验看的是合并后的全部配置，这里只贴与本例有关的两段：

```yaml
- id: tool-subagent
  name: '@deepseek-ai/dsh-tool-subagent'
  config:
    provider: spawn
    toolName: subagent
    modelSelection: true
- insert:
    - id: subagent-model-selection-settings
      name: '@deepseek-ai/dsh-tool-subagent/model-selection-settings'
      config:
        enabled: true
        allowedModels:
          - provider: bailian
            model: deepseek-v4.1-flash-1017
          - provider: volcengine
            model: deepseek-v4.1-flash
```

受管写作那次启动的生效配置，按同样方式导出（`<framework>` 是消费工程根下的 `framework/`；两份 patch 随框架发布）：

```
dsh --profile headless \
  --patch <framework>/agents/deepseek-harness/managed-author-patch.yaml \
  --patch <framework>/agents/deepseek-harness/managed-read-patch.yaml \
  --dump-config
```

我们照 `harness/scripts/utils/adapter-model.ts:747–815` 重写了一遍检查，规则是：对每个启用的 entry，名字不以 `@deepseek-ai/dsh-` 开头、命中动作插件（`tool-bash`、`tool-pwsh`、`tool-terminal`、`tool-jobs`、`tool-workflow`、`tool-web`、`tool-goal`、`mcp-client`、`mcp-manager`、`mcp-resources`、`computer-use` 等）、或去掉前缀后以 `tool-` 开头而不在 `DSH_MANAGED_NATIVE_TOOLS` 里，都算不通过。

| 情形 | 复算出的不通过项 |
|---|---|
| 现状 | 1 项：`subagent-model-selection-settings`（`@deepseek-ai/dsh-tool-subagent/model-selection-settings`） |
| 启动参数里再加一个 patch，内容是 `- id: subagent-model-selection-settings` 和 `disabled: true` | 0 项 |

说明：

- 表里两项都是我们的复算结果，不是框架输出。禁用后我们没有重跑受管交付，因为那会真的发起一次模型请求；所以只能说到白名单这一关。
- 按代码，核验每项不通过即返回（`adapter-model.ts:755–815`）。返回的是组件白名单这一条，说明排在它前面的模型绑定、路由身份、权限预设等没有先拒。
- author patch 已把 `tool-subagent.modelSelection` 设为 `false`，但 profile 插入的 settings entry 仍在。这个 entry 在受管配置里是否真的影响能力面，我们没有验证；框架的判据是白名单外即拒绝。
- 只读独审只叠 read 那份 patch，我们没有对那份配置做复算。按 `adapter-model.ts:738–743`，profile 的 `modelSelection: true` 也会被拒。这一条是读代码得出的，没有实跑。

## 3　想请你们看的

我们会先从测试进程的前台配置来源隔离整个 DSH 环境，验证受管作者和只读者。这个方案不需要改个人配置，也不能证明原有桌面配置能与受管流程共用。

如果需要共用同一份配置，希望受管启动只对当前进程禁用已知的模型选型组件。若你们已有支持的做法，请说明如何同时用于作者与只读者。`agent-invoke.ts:832、1978` 从前台模型来源定位 DSH_HOME，并用 headless 启动，单换前台 profile 未必改变后台基底。拒绝未知组件时，希望给出具体组件标识，继续保留对未知能力的拒绝。

## 4　验收条件

在你们声明支持的 DSH 版本上（如果包括 0.3.0-rc.2，就以它为准），宿主 `headless` profile 保持上面两段不变：

- 受管写作（限定写域）与只读独审都能启动。
- 两次启动的工具面是 `DSH_MANAGED_NATIVE_TOOLS` 列出的十项：`tool-fs`、`tool-fs-search`、`tool-registry-native`、`tool-executor-native`、`tool-subagent`、`tool-subagent-control`、`tool-agent-team`、`tool-todo`、`tool-skill`、`tool-call-timeout-policy`。无 shell，子代理只在进程内且不选模型，模型为固定 pin。
- 宿主自己的 headless 会话仍能显式选子代理模型。

## 5　我们的现状

原 profile 未改。现有角色预检中受管作者与只读审查者均被拒，不能据此判断模型的成文或独审效果。

---

附：内部取证位置（交付时可删）

- 受管配置转储与复算脚本：`output/evidence/2.0.10-s16-20261220/dsh-managed-dump.yml`、`dsh-managed-dump-without-entry.yml`、`scripts/check_managed_gate.py`
- 真实运行记录：`output/story/story-suite-20261220-084956/`
