# 请 Maison 确认：同一请求已明确要 Spec 和 Plan，修订时应怎样保留原授权？

2026-12-11 · DevOps 2.0.9 第四需求 · 供 AgentMaison 维护者独立复核

**先请确认一种受支持的调用方式。** 用户明确要求执行 Spec、Plan 并交付两份当前正文，止于 Plan。我们已经在 `--requested-phases spec,plan` 中声明这两个动作。如果验收和设计定义都已具备，首次交付两稿可以成功，但只在 `--requested-results` 中登记两个文件时，随后同一请求内的定义修订会被判为新增阶段。首次冻结时把两个阶段 ID 也列入结果，固定版能完成同样的修订。请确认这一写法的契约地位，以及已按文件名冻结的请求应如何合法接续。

| 需要维护者答复的问题 | 对 DevOps 的影响 |
|---|---|
| 对新请求，请求阶段与两个正文都已明确时，`requested_results = ["spec.md","plan.md","spec","plan"]` 是否为正式支持的表达？如果有更合适的公开入口，请给出推荐调用和可核对的输出。 | 若混合表达受支持，DevOps 在首次派发时按原授权一次完成转换，并保留禁止新增阶段的对照。此路径可由调用方解决。 |
| 既有请求已显式指定 `requested_phases` 且只列文件结果，已签稿后同一义务的验证映射改变，原生应接受同阶段修订，还是要求另一种合法接续？ | 原生拒绝在已冻结请求里变更结果数组。若存在已支持的接续，请说明如何保持原 owner、原请求及已签材料的可追溯性。 |
| 若文件结果本应足以保留已声明阶段，能否在原生端保留这一授权，并继续拒绝只借用验收/契约输入的其他阶段取得修改权？ | 仅在现有调用契约无法表达时才需要改框架。期望得到适用提交、测试入口或可联验的版本。 |

## 1. 版本与复核结论

| 对象 | 已核范围 | 结果 |
|---|---|---|
| 当前开发固定版 `70249c2039279e6d440b51a427572a2dda3f6600` | 同一 Feature 内首次准备、冻结、两阶段收件、契约实变、再次签收、`--sync-closure` 和最终处置。两组互相隔离。 | 文件名组在范围收尾失败。混合组追加了恰好一次 `scope_revised`，仍由同一 Feature 持有，最终 `completion_eligible=true`。 |
| 复核时远端 main `1bb75448234a4428deea9020d3b43e044414e03e` | 比固定版多 15 个提交。使用该提交自带的 `setupRunlessProject()`，走真实 prepare、冻结、正文投影与原生修订解析。 | 文件名组依旧拒绝。混合组要求交两份正文且能解析同阶段修订。最新版本验到修订解析，尚未跑完整独审、追加及收尾。 |

两版均标为 3.1.0。上游的 `da86c88a` 和 `1bb75448` 已调整冻结定义交接、输入核对及重签；以下相同前提下的授权差异在 main 仍可复现。直接用旧车案蓝图在新版本重建，会因蓝图 schema 和质询身份变化进入“缺定义”分支并排出非空链。因此下面采用该版本自己的合法样本比较。升级联验与 DevOps 2.0.10 的协议适配单独处理。

## 2. 先排除调用方问题

- DevOps 既往真实运行曾把两个正文写成一句自然语言。文件结果未被逐项匹配是 DevOps 的错误。下列两组均显式列出了两个文件，不依赖原模型输出。
- 部分或空的 `phase_chain` 在已有定义可用时符合原生调度。固定版已证明可以显式执行独立阶段。这里不请求强制排出 Spec 或 Plan，也不要求已有验收自动充当已交正文。
- 不使用 `completion_target=feature` 扩大该次请求的授权。仅列阶段 ID 的对照能保留阶段权限，却不会把 `spec.md` 和 `plan.md` 同时列为必交正文。只在**新建**对照中同时声明两种结果。已冻结后改结果会触发 `revision changes request boundary`，不能视为接续方案。
- 本次未要求新增 Coding、Review、UT 或 Testing。两阶段的业务内容和授权终点都不变。保留当前 owner、原冻结记录和当前签名，未通过移动记录、手写冻结或改产品源码使实验成立。

## 3. 固定版的端到端对照

使用已接受的余额刷新 CU，Feature 持有、无 run。两个独立样本均先通过原生设计准备取得可用的 `acceptance` 和 `contracts`，再以同一份需求原件准备范围。参数的关键差异如下，结果项使用可重复选项。

```text
共同参数   --prepare-scope --completion-target request --requested-phases spec,plan
A 文件名   --requested-results spec.md --requested-results plan.md
B 混合     --requested-results spec.md --requested-results plan.md --requested-results spec --requested-results plan
```

1. 两组均为 `phase_chain=[]`，此前的输入证明分别满足验收与设计定义。沿同一 Feature 完成 Spec 与 Plan 的原生签发及收件。两稿均进入各自的已签材料，摘要与对应正文相符，首次阶段均为 `PASS / closed`，允许完成。
2. 只改 `contracts.yaml` 中 `change_unit.predicate_mappings` 的 `balance-refreshed` 一条验证映射，把 `planned:` 测试引用的符号从 `#refreshBalance` 改为 `#refreshBalanceWhenReturningHome`。这是待施工测试的引用，未运行该业务测试。Plan 正文字节未改。两组修改的契约差异相同。
3. 两组再次运行 Plan，原生生成 `design_scope_facts=PASS`，说明为 `plan: contracts 已产生新的真实绑定`。提案保留各自的原结果数组、原终点，`requested_phases=["plan"]`。独立回件使用测试替身，原生 `check-receipt` 均返回 0。再对相同 Feature 运行 `harness-runner.ts --phase plan --sync-closure`。
4. A 组的阶段 summary 已为 `PASS / closed`，范围收尾仍退出 1，输出 `[execution-scope] request-scope revision cannot add phases`。该组首次与末次冻结文件 SHA-256 均为 `63c5bb47260539a34343fa204073a989538e6846164ce21afa4edbab5b56ec87`，修订数 0。B 组退出 0，新增修订 #1，触发器 `plan/design_scope_facts`，原生处置允许完成。

作者稿和独审回复由离线夹具提供。准备、冻结、真实新绑定识别、签名对象构造、回件校验和同步都走产品入口。此实验针对授权和收尾，与模型写作的业务正确性分开判。

## 4. 最新 main 可直接复现的最小样本

在上述 main 提交的 Maison 源码仓，使用仓库规定的 Node 及已安装的 harness 开发依赖。在 `harness/` 目录将下方代码存为临时 `check-revision.cjs`，运行 `node -r ts-node/register/transpile-only check-revision.cjs`。使用 Maison 自带的临时工程，不需要 DevOps、业务仓、账号或模型。每组创建全新样本，`--overwrite` 仅用于样本自带的、尚未冻结的测试候选。样本可能打印 generic profile 的模块探测警告，以下结果取每组 JSON。更改验收步骤后用原生候选生成器取得新的事实，向接收器提交与生产者同形的 `[spec]`。最后的扩权反例额外请求 `coding`。

| 首次结果项 | 自动阶段链 | 还原的阶段权限 | 必交正文 | 同阶段修订 | 额外申请 Coding |
|---|---|---|---|---|---|
| 两个文件名 | 空 | 空 | 两份 | 拒绝新增阶段 | 拒绝 |
| 仅两个阶段 ID | 空 | Spec、Plan | 无 | 返回修订 | 拒绝 |
| 两个文件名及两个阶段 ID | 空 | Spec、Plan | 两份 | 返回修订 | 拒绝 |

```js
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const yaml = require('yaml');
const { setupRunlessProject } = require('./tests/unit/execution-scope.unit.test');
const { loadWorkflowSpec } = require('./workflow-loader');
const track = require('./scripts/utils/feature-track');
const freeze = require('./scripts/utils/feature-execution-scope');
const { authorizedScopePhases } = require('./scripts/utils/execution-scope');
const { resolveFeaturePhaseCapabilityInput } =
  require('./scripts/utils/capability-resolution-entry-input');

for (const results of [['spec.md', 'plan.md'], ['spec', 'plan'],
                       ['spec.md', 'plan.md', 'spec', 'plan']]) {
  const { root: projectRoot, frameworkRoot, feature } = setupRunlessProject();
  const requirement = '把 value 改成 42';
  const workflow = loadWorkflowSpec(frameworkRoot, 'd1');
  const ctx = { projectRoot, frameworkRoot, feature, requirement, workflow };
  execFileSync(process.execPath, [
    '-r', 'ts-node/register/transpile-only', 'scripts/goal-mode-entry.ts',
    '--project-root', projectRoot, '--framework-root', frameworkRoot,
    '--feature', feature, '--prepare-scope', '--completion-target', 'request',
    '--requested-phases', 'spec,plan', '--requirement', requirement, '--overwrite',
    ...results.flatMap(value => ['--requested-results', value])
  ]);
  const scope = track.resolveFeatureExecutionScope(
    projectRoot, feature, workflow, frameworkRoot, requirement);
  freeze.freezeFeatureExecutionScope({ projectRoot, feature, scope,
    candidateFingerprint: track.featureScopeCandidateFingerprint(projectRoot, feature) });
  const previous = freeze.readFeatureFrozenScope(projectRoot, feature).execution_scope;
  const authorizedPhases = authorizedScopePhases(previous, workflow);
  const outputs = ['spec', 'plan'].map(phase =>
    resolveFeaturePhaseCapabilityInput(
      { ...ctx, featuresDir: 'doc/features', phase }, workflow, { requirement }
    ).inputContext.required_outputs);
  const file = path.join(projectRoot, 'doc/features', feature, 'acceptance.yaml');
  const original = fs.readFileSync(file);
  try {
    const ac = yaml.parse(original.toString());
    ac.criteria[0].verification_steps = ['read the exported numeric value from src/demo/value.ts'];
    fs.writeFileSync(file, yaml.stringify(ac));
    const proposal = track.buildFeatureScopeCandidate({ ...ctx,
      completionTarget: 'request', requestedResults: results, requestedPhases: ['spec', 'plan'] });
    function decide(phases) {
      const request = { ...proposal.request, requested_phases: phases };
      try {
        const result = track.resolveScopeRevisionProposal({ ...ctx, previous, authorizedPhases,
          proposals: [{ ...proposal, request }], currentPhase: 'spec', completedPhases: new Set(['spec']) });
        return result ? 'revision' : 'no-op';
      } catch (err) { return err.message; }
    }
    console.log(JSON.stringify({ results, chain: previous.phase_chain, authorizedPhases,
      outputs, samePhase: decide(['spec']), expand: decide(['spec', 'coding']) }));
  } finally { fs.writeFileSync(file, original); }
}
```

## 5. 请核对的源码位置和验收边界

以下链接固定到上游复核提交，便于复核时定位。

- CLI 将 `requested_phases` 说明为本次实际请求的工作。已有 required 定义义务时不会另建该阶段的显式请求标记，冻结结果保留结果项与投影后的阶段链。[参数说明](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/goal-mode-entry.ts#L1085) · [范围生成](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/execution-scope.ts#L620)
- 正文选择认文件路径或 basename。修订权限认阶段链、复用及符合条件的义务，也认与阶段 ID 完全一致的结果。仅由输入证明满足的定义义务被排除。在此组合下，正文是必交件，但两个阶段都不在后续授权集合里。[正文选择](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/capability-resolution-entry-input.ts#L1065) · [权限还原](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/execution-scope.ts#L788)
- 生产侧在 request 终点以当前阶段提出定义修订，消费侧按最初冻结的权限执行检查。请确认两者期望的契约。[提案](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/blueprint-skill-projection.ts#L174) · [收尾入口](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/feature-execution-scope.ts#L590) · [修订判据](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/scripts/utils/feature-track.ts#L1444)
- 建议同时验证三个边界：同一获授权的正文定义实变能合法接续；只引用现有验收/契约作阅读输入的请求不能取得修改权；未获准增加的阶段必须拒绝。保留现有纯 review 借用设计输入的反例。请一并说明新旧冻结请求的处理办法。[既有负例](https://github.com/sqsqsq/agent-maison/blob/1bb75448234a4428deea9020d3b43e044414e03e/harness/tests/unit/repair-dependencies.unit.test.ts#L216)

## 6. 对 DevOps 2.0.9 开工的影响

**此项不阻塞产品开工。** 仓内的独立测试专项准入另按现行总方案执行。 第一批的共同设计定稿、业务稿和独立阅读不依赖本次修订授权。第二批的 CU 首次派发、初次正文签收、合法复用和独立测试可继续。只有“已有冻结没有相应阶段权限、同一请求内定义真实改动、需要原 owner 追加修订”这条路径需要明确支持方式。新请求已有混合对照通过，待确认正式契约；已冻结项目遇到拒绝时保留原件，单列受影响的交付。此事无需提前合入新框架，也不能据此给未完成的修订签收。
