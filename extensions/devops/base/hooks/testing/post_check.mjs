/**
 * testing 阶段 post_check（实例扩展）—— 知识义务派生的实机测试结构映射核对。
 *
 * 按共享分派器 `dispatchAcceptanceScenarios` 从 `must.source_ref` 与 `acceptance.yaml` 的
 * `knowledge_refs` + 每条 AC 的 `ut_layer` 取出本阶段实际承担的场景，再调用 Maison 原生
 * `extractTcAcceptanceRefs`（`readTestingPlanTcRefs`）读取当前阶段 `testing/test-plan.md` 的结构化「关联 AC」列。
 * 区分计划未建（skipped）与计划已建却零映射 / 漏映射（problems）；散文、用例名或报告里裸提编号不算映射。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { readTextOrNull } from '../shared/paths.mjs';
import { phaseArtifacts } from '../shared/contracts.mjs';
import { readTestingPlanTcRefs } from '../shared/framework-access.mjs';
import { dispatchAcceptanceScenarios, obligationsFromContracts } from '../shared/obligations.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';

export default guard('testing', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'testing', ctx.runId);
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'testing') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '验收条目实机覆盖', why: inputs.why }] });
  const obligations = obligationsFromContracts(contracts);
  if (!obligations.length) {
    return done({ skipped: [{ what: '验收条目实机覆盖', why: '契约里没有 must' }] });
  }

  const acceptance = inputs.acceptance;
  if (!acceptance) {
    return done({ problems: [`验收拿不到（${inputs.why}）——义务按验收条目分派，没有验收就核不了实机场景覆盖`] });
  }

  const dispatch = dispatchAcceptanceScenarios(obligations, acceptance, 'testing', inputs.acceptanceSource);
  const problems = [...dispatch.problems];
  const skipped = [...dispatch.skipped];

  if (!dispatch.wanted.length) {
    if (!problems.length) {
      skipped.push({ what: '验收条目实机结构映射', why: '本单位知识义务无分派到实机侧的验收条目（其余条目已按 ut_layer / must.verify 显式分派到 UT、人工或审查）' });
    }
    return done({ problems, skipped });
  }

  const planArt = inputs.artifact('testing/test-plan.md');
  const planMd = planArt?.exists && planArt.actualPath ? readTextOrNull(planArt.actualPath) : null;
  if (planMd === null) {
    skipped.push({ what: '验收条目实机结构映射', why: 'testing/test-plan.md 尚未建立' });
    return done({ problems, skipped });
  }

  let parsed;
  try {
    parsed = readTestingPlanTcRefs(ctx.projectRoot, planMd);
  } catch (e) {
    skipped.push({ what: '验收条目实机结构映射', why: `原生 extractTcAcceptanceRefs 读取失败（${String(e?.message ?? e)}）——交独立审查核对测试计划` });
    return done({ problems, skipped });
  }

  const { tcToAc, acToTcs } = parsed;
  if (tcToAc.size === 0 || acToTcs.size === 0) {
    problems.push('testing/test-plan.md：测试计划已建立，但结构化「测试用例」表的「关联 AC」列零映射——门禁复用 Maison 原生 extractTcAcceptanceRefs 读取结构化列，不在散文或报告正文里搜裸编号');
  }

  const reported = new Set();
  for (const w of dispatch.wanted) {
    const key = `${w.sourceRef}|${w.id}`;
    if (reported.has(key)) continue;
    reported.add(key);
    if (!acToTcs.has(w.id)) {
      problems.push(`testing/test-plan.md：义务 ${w.rule}（${w.sourceRef}）的验收条目 ${w.id} 未在结构化「关联 AC」列绑定到任何 TC`
        + '——门禁复用 Maison 原生 extractTcAcceptanceRefs 读取当前阶段测试计划的「关联 AC」列，散文、备注或旧报告中出现编号不算映射；本阶段是这些约束的最后一道关，漏了就再没有人验');
    }
  }

  return done({ problems, skipped });
});
