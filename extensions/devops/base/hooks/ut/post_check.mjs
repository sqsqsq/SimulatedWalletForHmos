/**
 * ut 阶段 post_check（实例扩展）—— 按验收自身层级（`ut_layer`）核知识义务的 UT 用例结构映射。
 *
 * **不重复造覆盖判据，也不再扫目录匹配编号**：
 *   1. 通过 `knowledgeCriteria(acceptance)` 认回关联规约条目，按每条 AC 自己的原生 `ut_layer`
 *      （`unit` / `both` 归 UT，`device` 归实机）决定本阶段要核的集合；校验缺失/非法 `ut_layer`
 *      及 `must.verify` 与 `ut_layer` 分层矛盾；
 *   2. 调用 `utCoverageQuery` 复用原生 `loadUtCoverageTargets` / `inspectCoverageEvidence` /
 *      `loadDagFiles` / `readUtAcceptanceCases` 取当前范围的精确映射与 `candidate` 猜想；
 *   3. 明确区分无产物、工作模式分流、不可用（未知）、零映射与仅有 candidate；不读 `script-report.json`。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { knowledgeCriteria, phaseArtifacts } from '../shared/contracts.mjs';
import { utCoverageQuery, utLayerClassifier } from '../shared/framework-access.mjs';
import { obligationsFromContracts } from '../shared/obligations.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';

export default guard('ut', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'ut');
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'ut') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '验收条目 UT 覆盖', why: inputs.why }] });
  const obligations = obligationsFromContracts(contracts);
  if (!obligations.length) {
    return done({ skipped: [{ what: '验收条目 UT 覆盖', why: '契约里没有 must' }] });
  }

  // 桥接：acceptance.yaml 的 knowledge_refs 把验收条目认回义务出自的规约条目。
  // 同一规约常有多个不同层级/场景的验收条目，逐条按自身 ut_layer 分派，不以单条覆盖。
  const acceptance = inputs.acceptance;
  if (!acceptance) {
    return done({ problems: [`验收拿不到（${inputs.why}）——义务按验收条目及原生 ut_layer 分派，没有验收就核不了 UT 覆盖`] });
  }
  const { byRef, problems: accProblems } = knowledgeCriteria(acceptance);
  const { validLayers, normalizeUtLayer, isUnitUtLayer } = utLayerClassifier(ctx.projectRoot);
  const problems = [...accProblems];
  const skipped = [];

  const wantedBySource = new Map();
  for (const ob of obligations) {
    if (!ob.sourceRef) continue;
    const sides = wantedBySource.get(ob.sourceRef) ?? new Set();
    if (ob.verify === 'ut' || ob.verify === 'both') sides.add('ut');
    if (ob.verify === 'device' || ob.verify === 'both') sides.add('device');
    wantedBySource.set(ob.sourceRef, sides);
  }

  const neededUtAcs = new Map();
  const seenLayerCheck = new Set();
  const seenMismatch = new Set();
  for (const ob of obligations) {
    const rule = String(ob.rule ?? '?');
    const entries = byRef.get(ob.sourceRef) ?? [];
    for (const c of entries) {
      const id = String(c.id ?? '').trim();
      if (!id) {
        const key = `no-id|${ob.sourceRef}|${rule}`;
        if (!seenLayerCheck.has(key)) {
          seenLayerCheck.add(key);
          problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.sourceRef}）有一条关联验收条目没写 id——UT 覆盖映射按验收编号识别`);
        }
        continue;
      }
      const layer = normalizeUtLayer(c.ut_layer);
      if (!layer) {
        const key = `bad-layer|${id}|${ob.sourceRef}`;
        if (!seenLayerCheck.has(key)) {
          seenLayerCheck.add(key);
          problems.push(`${inputs.acceptanceSource}：义务 ${rule} 关联的验收条目 ${id} 的 ut_layer 为「${c.ut_layer ?? '未写'}」——原生验收层级须显式声明为 ${validLayers.join(' / ')}`);
        }
        continue;
      }
      if (isUnitUtLayer(layer)) {
        if (!wantedBySource.get(ob.sourceRef)?.has('ut')) {
          const key = `extra-unit|${ob.sourceRef}|${id}`;
          if (!seenMismatch.has(key)) {
            seenMismatch.add(key);
            problems.push(`${inputs.acceptanceSource}：验收条目 ${id} 标了 ut_layer: ${layer} 且 knowledge_refs 引用 ${ob.sourceRef}，但契约中对应 must.verify 均不含 ut/both——must.verify 与 acceptance ut_layer 分层不一致`);
          }
        } else {
          const slot = neededUtAcs.get(id) ?? { rules: new Set() };
          slot.rules.add(rule);
          neededUtAcs.set(id, slot);
        }
      }
    }

    if (ob.verify !== 'ut' && ob.verify !== 'both') continue;
    if (!entries.length) {
      problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.entityPath}）标了 verify: ${ob.verify}，但没有 knowledge_refs 列着 ${ob.sourceRef || '（must 没写 source_ref）'} 的验收条目`
        + '——门禁按它把验收条目认回义务出自的规约条目，再按 ut_layer 分派场景');
      continue;
    }
    const validEntries = entries.filter(c => normalizeUtLayer(c.ut_layer));
    if (validEntries.length === entries.length && !validEntries.some(c => isUnitUtLayer(normalizeUtLayer(c.ut_layer)))) {
      problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.entityPath}）标了 verify: ${ob.verify}，但同源验收条目（${entries.map(c => `${c.id}:${c.ut_layer}`).join('、')}）没有 ut_layer 为 unit/both 的场景——must.verify 与 acceptance ut_layer 分层不一致`);
    }
  }

  if (!neededUtAcs.size) {
    if (!problems.length) {
      skipped.push({ what: '验收条目 UT 覆盖', why: '本单位没有须 UT 侧验证（unit / both）的知识义务验收条目' });
    }
    return done({ problems, skipped });
  }

  const utQuery = utCoverageQuery(ctx.projectRoot, ctx.feature);
  if (!utQuery.ok) {
    if (utQuery.status === 'invalid_coverage' || utQuery.status === 'invalid_dags') {
      problems.push(utQuery.reason);
    } else {
      skipped.push({ what: '验收条目 UT 覆盖映射', why: utQuery.reason });
    }
    return done({ problems, skipped });
  }
  if (utQuery.status === 'non_feature_mode') {
    skipped.push({ what: '验收条目 UT 覆盖映射', why: utQuery.reason });
    return done({ problems, skipped });
  }
  if (!utQuery.hasUtArtifacts) {
    skipped.push({ what: '验收条目 UT 覆盖映射', why: 'UT 用例、DAG 与 coverage-evidence.json 产物尚未建立（交原生 check-ut 门禁；建立后按 unit/both 验收核精确用例映射）' });
    return done({ problems, skipped });
  }

  for (const [id, slot] of neededUtAcs.entries()) {
    const ruleText = [...slot.rules].join('、');
    const resolved = utQuery.casesByAc?.[id];
    const exact = resolved?.exactCases ?? [];
    const candidates = resolved?.candidateCases ?? [];
    if (exact.length) continue;
    if (candidates.length) {
      problems.push(`ut/：义务 ${ruleText} 的验收条目 ${id} 仅有未定责/未绑定分支的 candidate 猜想（${candidates.map(c => `${c.file} :: ${c.name}`).join('；')}），缺少精确 UT 用例映射（[AC-N] 标记、明确 linked_branch、coverage-evidence.json 或关联 DAG）——不得把未分派候选当作已覆盖`);
    } else {
      problems.push(`ut/：UT 产物已建，但义务 ${ruleText} 的验收条目 ${id} 在当前目标范围（targetCaseView）、DAG 与 coverage-evidence.json 中没有精确用例映射（零映射）`);
    }
  }

  return done({ problems, skipped });
});
