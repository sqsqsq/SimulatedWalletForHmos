/**
 * ut 阶段 post_check（实例扩展）—— 知识义务派生的 UT 场景结构映射核对。
 *
 * 按共享分派器 `dispatchAcceptanceScenarios` 从 `must.source_ref` 与 `acceptance.yaml` 的
 * `knowledge_refs` + 每条 AC 的 `ut_layer` 取出本阶段实际承担的场景，再调用 Maison 原生结构读口
 * (`readUtStructuralMapping` → `loadUtCoverageTargets / inspectCoverageEvidence / loadDagFiles / readUtAcceptanceCases`)
 * 区分正式映射、仅候选用例、零映射、原生非覆核模式与读取缺口。
 * 退出旧版递归文件/报告搜号；仅靠摘要标绿、测试名外散文或别的目标集不构成覆盖。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { phaseArtifacts } from '../shared/contracts.mjs';
import { readUtStructuralMapping } from '../shared/framework-access.mjs';
import { dispatchAcceptanceScenarios, obligationsFromContracts } from '../shared/obligations.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';

export default guard('ut', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'ut', ctx.runId);
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'ut') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '验收条目 UT 覆盖', why: inputs.why }] });
  const obligations = obligationsFromContracts(contracts);
  if (!obligations.length) {
    return done({ skipped: [{ what: '验收条目 UT 覆盖', why: '契约里没有 must' }] });
  }

  const acceptance = inputs.acceptance;
  if (!acceptance) {
    return done({ problems: [`验收拿不到（${inputs.why}）——义务按验收条目分派，没有验收就核不了 UT 场景覆盖`] });
  }

  const dispatch = dispatchAcceptanceScenarios(obligations, acceptance, 'ut', inputs.acceptanceSource);
  const problems = [...dispatch.problems];
  const warnings = [];
  const skipped = [...dispatch.skipped];

  if (!dispatch.wanted.length) {
    if (!problems.length) {
      skipped.push({ what: '验收条目 UT 结构映射', why: '本单位知识义务无分派到 UT 侧的验收条目（其余条目已按 ut_layer / must.verify 显式分派到设备、人工或审查）' });
    }
    return done({ problems, warnings, skipped });
  }

  const uniqueItems = [...new Map(dispatch.wanted.map(w => [w.id, w.item])).values()];
  const mapped = readUtStructuralMapping(ctx.projectRoot, ctx.feature, {
    acceptance,
    contracts,
    runId: inputs.runId ?? ctx.runId ?? undefined,
    items: uniqueItems,
  });

  if (mapped.status === 'skipped') {
    skipped.push({ what: '验收条目 UT 结构映射', why: mapped.reason });
    return done({ problems, warnings, skipped });
  }
  if (mapped.status === 'unavailable') {
    skipped.push({ what: '验收条目 UT 结构映射', why: `原生 UT 结构读取不可用（${mapped.reason}）——不以目录搜号替代，交独立审查核查实际用例与执行证据` });
    return done({ problems, warnings, skipped });
  }
  if (mapped.problems.length) problems.push(...mapped.problems);

  const reported = new Set();
  for (const w of dispatch.wanted) {
    const key = `${w.sourceRef}|${w.id}`;
    if (reported.has(key)) continue;
    reported.add(key);
    const hit = mapped.byId[w.id];
    const formal = hit?.formal ?? [];
    const candidates = hit?.candidates ?? [];
    if (formal.length > 0) continue;
    if (candidates.length > 0) {
      warnings.push(`ut/：义务 ${w.rule}（${w.sourceRef}）的验收条目 ${w.id} 在原生 UT 结构映射中仅匹配到候选用例（${candidates.map(c => `${c.file}::${c.name}`).join('、')}），缺少正式精确映射（[AC-id] 或绑定 use_case 的 DAG 分支）——交独立审查核实断言与归属`);
    } else {
      problems.push(`ut/：义务 ${w.rule}（${w.sourceRef}）的验收条目 ${w.id} 在原生 UT 结构映射中零匹配`
        + '——门禁调用 Maison 原生 readUtAcceptanceCases 核当前责任域测试源码与 DAG/覆盖映射，不再凭目录搜号或摘要文本放行；按实际验法补齐对应测试与映射');
    }
  }

  return done({ problems, warnings, skipped });
});
