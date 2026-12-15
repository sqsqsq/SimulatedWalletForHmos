/**
 * testing 阶段 post_check（实例扩展）—— 按验收自身层级（`ut_layer`）核设备/实机计划映射。
 *
 * 与 UT 对称，不再扫 `testing/` 目录文件全文匹配编号：
 *   1. 通过 `knowledgeCriteria(acceptance)` 认回关联规约条目，按每条 AC 自己的原生 `ut_layer`
 *      （`device` / `both` 归实机，`unit` 归 UT）决定本阶段要核的集合；校验缺失/非法 `ut_layer`
 *      及 `must.verify` 与 `ut_layer` 分层矛盾；
 *   2. 调用 `testingPlanQuery` 复用原生 `resolveFeatureArtifact(..., 'test-plan.md')` 与
 *      `extractTcAcceptanceRefs`，取「测试用例」表里的结构化 TC→AC 映射；
 *   3. 明确区分无产物、已有他件但缺 `test-plan.md`、零映射与缺失映射；不读 `script-report.json`。
 *
 * **本阶段是这些约束的最后一道关**：「已验证」三个字不构成结论，实际执行证据与设备/模拟边界归 overlay 与独立审查。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { knowledgeCriteria, phaseArtifacts } from '../shared/contracts.mjs';
import { testingPlanQuery, utLayerClassifier } from '../shared/framework-access.mjs';
import { obligationsFromContracts } from '../shared/obligations.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';

export default guard('testing', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'testing');
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'testing') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '验收条目实机覆盖', why: inputs.why }] });
  const obligations = obligationsFromContracts(contracts);
  if (!obligations.length) {
    return done({ skipped: [{ what: '验收条目实机覆盖', why: '契约里没有 must' }] });
  }

  // 桥接：acceptance.yaml 的 knowledge_refs 把验收条目认回义务出自的规约条目。
  // 同一规约常有多个不同层级/场景的验收条目，逐条按自身 ut_layer 分派，不以单条覆盖。
  const acceptance = inputs.acceptance;
  if (!acceptance) {
    return done({ problems: [`验收拿不到（${inputs.why}）——义务按验收条目及原生 ut_layer 分派，没有验收就核不了实机覆盖`] });
  }
  const { byRef, problems: accProblems } = knowledgeCriteria(acceptance);
  const { validLayers, normalizeUtLayer, isDeviceUtLayer } = utLayerClassifier(ctx.projectRoot);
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

  const neededDeviceAcs = new Map();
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
          problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.sourceRef}）有一条关联验收条目没写 id——实机测试计划按验收编号建立 TC→AC 映射`);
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
      if (isDeviceUtLayer(layer)) {
        if (!wantedBySource.get(ob.sourceRef)?.has('device')) {
          const key = `extra-device|${ob.sourceRef}|${id}`;
          if (!seenMismatch.has(key)) {
            seenMismatch.add(key);
            problems.push(`${inputs.acceptanceSource}：验收条目 ${id} 标了 ut_layer: ${layer} 且 knowledge_refs 引用 ${ob.sourceRef}，但契约中对应 must.verify 均不含 device/both——must.verify 与 acceptance ut_layer 分层不一致`);
          }
        } else {
          const slot = neededDeviceAcs.get(id) ?? { rules: new Set() };
          slot.rules.add(rule);
          neededDeviceAcs.set(id, slot);
        }
      }
    }

    if (ob.verify !== 'device' && ob.verify !== 'both') continue;
    if (!entries.length) {
      problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.entityPath}）标了 verify: ${ob.verify}，但没有 knowledge_refs 列着 ${ob.sourceRef || '（must 没写 source_ref）'} 的验收条目`
        + '——门禁按它把验收条目认回义务出自的规约条目，再按 ut_layer 分派场景');
      continue;
    }
    const validEntries = entries.filter(c => normalizeUtLayer(c.ut_layer));
    if (validEntries.length === entries.length && !validEntries.some(c => isDeviceUtLayer(normalizeUtLayer(c.ut_layer)))) {
      problems.push(`${inputs.acceptanceSource}：义务 ${rule}（${ob.entityPath}）标了 verify: ${ob.verify}，但同源验收条目（${entries.map(c => `${c.id}:${c.ut_layer}`).join('、')}）没有 ut_layer 为 device/both 的场景——must.verify 与 acceptance ut_layer 分层不一致`);
    }
  }

  if (!neededDeviceAcs.size) {
    if (!problems.length) {
      skipped.push({ what: '验收条目实机覆盖', why: '本单位没有须设备/实机验证（device / both）的知识义务验收条目' });
    }
    return done({ problems, skipped });
  }

  const testQuery = testingPlanQuery(ctx.projectRoot, ctx.feature);
  if (!testQuery.ok) {
    skipped.push({ what: '验收条目实机覆盖', why: testQuery.reason });
    return done({ problems, skipped });
  }
  if (testQuery.status === 'no_artifacts') {
    skipped.push({ what: '验收条目实机覆盖', why: '测试产物与 test-plan.md 还没建（交原生 check-testing 门禁；建立后核 TC→AC 映射）' });
    return done({ problems, skipped });
  }
  if (testQuery.status === 'missing_plan') {
    problems.push('testing/：已有实机测试产物但缺少 test-plan.md——设备侧须在 test-plan.md 的「测试用例」表中写出 TC→AC 关联映射');
    return done({ problems, skipped });
  }
  if (testQuery.status === 'zero_mapping') {
    problems.push(`${testQuery.planRel}：已建立实机测试计划，但「测试用例」表中没有任何 TC→AC 映射（零映射）——须把每条待测 device/both 验收关联到具体 TC`);
    return done({ problems, skipped });
  }

  for (const [id, slot] of neededDeviceAcs.entries()) {
    const ruleText = [...slot.rules].join('、');
    const tcs = testQuery.acToTcs?.[id.toUpperCase()] ?? [];
    if (!tcs.length) {
      problems.push(`${testQuery.planRel}：义务 ${ruleText} 的验收条目 ${id} 在「测试用例」表的关联 AC 列里没有对应 TC 用例——本阶段是这些约束的最后一道关，漏了就再没有人验`);
    }
  }

  return done({ problems, skipped });
});
