/**
 * plan 阶段 post_check（实例扩展）—— 设计里的知识判断是否**落到了契约实体上**。
 *
 * 适用性只在设计里（CU 蓝图的规约与模式适用性事实；非 CU 维护 Feature 原生契约里同形态的 `knowledge_facts`）。
 * 本阶段核这几件事（通用用例验收追溯、章节编号与阶段阻断归 Maison 原生检查）：
 *   ① **挂对地方**——must 只挂五类实体，`files` 只是预测的实现文件；`source_ref` 指激活规约的条目，text 写了，verify 取值封闭；
 *   ② **判断与义务一致**——本施工单位承接的每条适用规约条目至少有一处 must（`source_ref` 指它），
 *      CU 的每条 must 都出自本单位承接的适用条目；
 *   ③ **模式角色**——承担角色的实体带 `pattern_roles`，模式是选中的、角色是模式声明的，本单位承担的角色都有实体承担；
 *   ④ **验收的知识归属**——原生选中验收里的 `knowledge_refs` 对应本单位承接的适用规约；
 *   ⑤ **埋点原件与承载**——蓝图里落在本单位的埋点明细原件非空，plan.md「宿主扩展（可选）·埋点」非空并写出实际落实，显式契约方法引用能解析（不要求 plan.md 时契约方法说明承载）；
 *   ⑥ **宿主扩展章**——plan.md「宿主扩展（可选）」在，承接的规约、选中模式与埋点各有小节，规约编号引得到，逐点表在「埋点」小节里。
 *
 * 「义务是不是真的被应用了」「text 写的是不是本需求的设计」是语义判断，归独立审查。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';
import { activeKnowledge } from '../shared/knowledge.mjs';
import { activation, entryOf, featureKnowledge, knowledgeAcceptanceProblems, knowledgeSource, rolesOf, unitDuties } from '../shared/knowledge-application.mjs';
import { hostChapterProblems, stageNarrative } from '../shared/host-chapter.mjs';
import { obligationsFromContracts, misplacedMust, patternRolesFromContracts, unidentifiedCarriers, verifyProblem }
  from '../shared/obligations.mjs';
import { designStatPoints, planEventSectionText } from '../shared/stat-points.mjs';
import { phaseArtifacts, resolveEntityRef, resourceEntries } from '../shared/contracts.mjs';

/**
 * 埋点原件与承载：蓝图落在本单位的埋点明细原件完整非空，plan.md 的「埋点」小节非空且不引入无法解析的契约方法引用；
 * 不要求 plan.md 时确认 contracts.interfaces[].methods[].description 承载了埋点说明。列设计、方法去重与每项覆盖归独立审查。
 */
function statProblems(want, contracts, narrative, group) {
  // 先聚合全部无法解析的归属问题，绝不被其他明细或跳过分支吞掉
  if (want.problems.length) group.problems.push(...want.problems);
  if (want.state === 'none' || want.state === 'missing') { group.skipped.push({ what: '埋点落实与原件完整', why: want.why }); return; }
  if (want.state === 'unresolved') return;
  for (const d of want.details) if (d.problems?.length) group.problems.push(...d.problems);
  if (narrative.state !== 'ready') {
    if (narrative.state === 'not_required') {
      if (!contracts) {
        group.skipped.push({ what: '契约方法埋点说明', why: '原生 required_outputs 未要求生成 plan.md，且契约读不到' });
        return;
      }
      const list = (x) => (Array.isArray(x) ? x : []);
      const descMethods = list(contracts.interfaces)
        .flatMap(i => list(i?.methods).filter(m => String(m?.description ?? '').trim()));
      if (!descMethods.length) {
        group.problems.push('原生 required_outputs 未要求生成 plan.md，且落在本单位的埋点明细未在 contracts.yaml 的 interfaces[].methods[].description 写出记录方式与适用结果说明');
      }
      return;
    }
    const why = narrative.state === 'unknown' ? `输出事实未取得（${narrative.reason}），埋点小节校验未执行`
      : `${narrative.path} 缺失，埋点小节校验未执行`;
    group.skipped.push({ what: 'plan.md 埋点小节', why });
    return;
  }
  const secText = planEventSectionText(narrative.text);
  if (secText === null) {
    group.skipped.push({ what: 'plan.md 埋点小节内容', why: 'plan.md 缺少「宿主扩展（可选）·埋点」小节（见宿主扩展章报错）' });
    return;
  }
  const cleanSec = secText.replace(/<!--[\s\S]*?-->/g, '').trim();
  if (!cleanSec) {
    group.problems.push('plan.md「宿主扩展（可选）·埋点」内容为空——须按项目上报知识写清各埋点节点的适用结果、记录方法、去重与隔离方式');
    return;
  }
  if (!contracts) { group.skipped.push({ what: '埋点契约方法核对', why: '契约读不到' }); return; }
  const explicitMethodRefs = [...new Set(cleanSec.match(/\binterfaces\.[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*/g) ?? [])];
  for (const ref of explicitMethodRefs) {
    const res = resolveEntityRef(contracts, ref);
    if (!res.ok) {
      group.problems.push(`plan.md「宿主扩展（可选）·埋点」引用的契约方法 ${ref} 无效（${res.reason}）——须指向 contracts.yaml 声明的方法`);
    }
  }
}

export default guard('plan', async (ctx) => {
  const contract = { name: '契约可读与 must 挂位', problems: [], skipped: [] };
  const design = { name: '设计里的知识判断', problems: [], skipped: [] };
  const obligation = { name: '每条 must 自身', problems: [], skipped: [] };
  const consistency = { name: '判断与义务一致', problems: [], skipped: [] };
  const pattern = { name: '模式角色', problems: [], skipped: [] };
  const reference = { name: '验收的知识归属', problems: [], skipped: [] };
  const stat = { name: '埋点逐统计点落实', problems: [], skipped: [] };
  const groups = [contract, design, obligation, consistency, pattern, reference, stat];

  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'plan');
  if (!inputs.dir) return gate(ctx, { problems: inputs.problems });
  groups.unshift({ name: '原生对本阶段输入报的问题', problems: inputs.problems, skipped: [] });

  // ---- 契约可读、must 挂位、resource_keys 形状 ----
  const contracts = inputs.contracts;
  if (!contracts) {
    // 契约拿不到的原因由原生给：派生、复用或本阶段产出都没有，或原生判它不合格
    contract.skipped.push({ what: '契约实体上的义务与角色', why: inputs.why });
  } else {
    for (const bad of misplacedMust(contracts)) {
      contract.problems.push(`${bad}——must 的挂载位置是封闭集合（data_models[].fields[]、interfaces[].methods[]、components[] 及其 state[]、resource_keys 的资源条目），coding 只从这些位置读义务`);
    }
    contract.problems.push(...unidentifiedCarriers(contracts), ...resourceEntries(contracts).problems);
  }
  const noContract = contracts ? null : inputs.why;

  // ---- 设计里的知识判断：本施工单位承接的那部分 ----
  let knowledge = null;
  try {
    knowledge = activeKnowledge(ctx.projectRoot);
  } catch (e) {
    obligation.problems.push(`${e.message}——激活知识派生失败；must 的来源条目、verify 与模式角色都按它核`);
  }
  const judged = knowledge ? featureKnowledge(ctx.projectRoot, ctx.feature, contracts) : null;
  const active = knowledge ? activation(ctx.projectRoot, knowledge) : null;
  if (judged) design.problems.push(...judged.problems);
  const { applied, selected } = judged ? unitDuties(judged) : { applied: [], selected: [] };
  // 验收的知识归属：spec 被原生复用、本地没有 acceptance.yaml 时，核的也是原生选中的这一份验收
  if (judged && inputs.acceptance) {
    reference.problems.push(...knowledgeAcceptanceProblems({ knowledge, active, judged, acceptance: inputs.acceptance, phase: 'plan' }));
  } else if (judged && applied.length) {
    reference.skipped.push({ what: '验收的知识归属', why: inputs.why });
  }
  const why = noContract ?? (knowledge ? null : '激活知识派生失败');
  const obligations = contracts ? obligationsFromContracts(contracts) : [];

  // ---- 每条 must 自身：来源条目在册、text、verify；CU 的出自本单位承接的适用条目 ----
  const carried = new Set(applied.map(d => d.source_ref));
  if (why) {
    obligation.skipped.push({ what: '每条 must 的来源条目、text 与 verify', why });
  } else {
    for (const ob of obligations) {
      const at = `contracts.yaml 的 ${ob.entityPath || '(未知实体)'}`;
      if (!ob.sourceRef) { obligation.problems.push(`${at}：有一条 must 没写 source_ref——must 按它认回激活知识里的规约条目（<知识文件>#<编号>）`); continue; }
      const entry = entryOf(knowledge, knowledgeSource(active, ob.sourceRef));
      if (!entry) { obligation.problems.push(`${at}：must 的 source_ref ${ob.sourceRef} 不是激活规约的条目`); continue; }
      if (!ob.text) obligation.problems.push(`${at}：${ob.rule} 的 must 缺 text——text 写这条规约在本需求落实成什么，coding 按它落实`);
      if (!carried.has(ob.sourceRef)) {
        obligation.problems.push(`${at}：must 出自 ${ob.sourceRef}，它不是本施工单位承接的适用规约条目（蓝图的适用性事实里判定适用、落点在本单位设计责任内）`);
      }
      const verify = verifyProblem(entry, ob.verify);
      if (verify) obligation.problems.push(`${at} 的 ${ob.rule} ${verify}`);
    }
    for (const d of applied) {
      if (entryOf(knowledge, d)?.probe?.kind !== 'present_in_method') continue;
      if (!obligations.some(o => o.sourceRef === d.source_ref && o.entityKind === 'interfaces')) {
        obligation.skipped.push({ what: `${d.unit} 的探针`, why: '探针无落点：它查方法体，而这条规约没有挂在 interfaces[].methods[] 上的 must' });
      }
    }
  }

  // ---- 判断与义务一致：承接的每条适用判断都有实体扛着 ----
  if (why) {
    consistency.skipped.push({ what: '判断与义务一致', why });
  } else {
    for (const d of applied.filter(x => !obligations.some(o => o.sourceRef === x.source_ref))) {
      consistency.problems.push(`contracts.yaml：${judged.label} 判定适用的 ${d.unit}（${d.file}，落在 ${d.target_refs.join('、')}）`
        + `在契约里没有实体扛着——义务以 must（source_ref: ${d.source_ref}）挂在承担它的实体上，coding 从实体读义务`);
    }
  }

  // ---- 模式角色：实体上的 pattern_roles 认回选中模式与模式声明的角色，本单位承担的角色都有实体承担 ----
  if (why) {
    pattern.skipped.push({ what: '模式角色', why });
  } else {
    const roles = patternRolesFromContracts(contracts);
    for (const pr of roles) {
      const at = `contracts.yaml 的 ${pr.entityPath}`;
      const source = knowledgeSource(active, pr.patternRef);
      if (!source || source.kind !== 'patterns') { pattern.problems.push(`${at}：pattern_ref ${pr.patternRef || '（没写）'} 不是激活的模式`); continue; }
      if (!source.roles.has(pr.role)) { pattern.problems.push(`${at}：角色「${pr.role}」不是 ${source.file} 声明的角色（${[...source.roles].join('、')}）`); continue; }
      const row = selected.find(d => d.ref === source.ref);
      if (!row) pattern.problems.push(`${at}：${source.file} 不是本施工单位承接的选中模式`);
      else if (judged.scope && !rolesOf(row, judged.scope).some(r => r.role === pr.role)) {
        pattern.problems.push(`${at}：角色「${pr.role}」在蓝图里由别的施工单位的设计对象承担——本单位只承担落在自己设计引用内的角色`);
      }
    }
    for (const d of selected) {
      for (const r of rolesOf(d, judged.scope).filter(x => !roles.some(pr => pr.patternRef === d.ref && pr.role === x.role))) {
        pattern.problems.push(`contracts.yaml：选中模式 ${d.file} 的角色「${r.role}」（蓝图 ${r.target_ref}）没有实体承担——`
          + `在真正承担它的 components / interfaces / data_models 上写 pattern_roles: [{pattern_ref: ${d.ref}, role: ${r.role}}]`);
      }
    }
  }

  const narrative = stageNarrative(inputs, 'plan.md');
  const statWant = judged ? designStatPoints(judged) : null;
  if (statWant) statProblems(statWant, contracts, narrative, stat);

  // ---- 宿主扩展章：按 requiredOutputs + 原生 artifact 解析判定正文，再按三态分流检查可选章 ----
  const host = { name: '宿主扩展章', problems: [], skipped: [] };
  groups.push(host);
  if (narrative.state === 'unknown') {
    host.skipped.push({ what: '宿主扩展（可选）', why: `输出事实未取得（${narrative.reason}），宿主扩展章未执行` });
  } else if (narrative.state === 'not_required') {
    host.skipped.push({ what: '宿主扩展（可选）', why: '原生 required_outputs 未要求生成 plan.md；承接在契约的 must、pattern_roles 与方法说明里' });
  } else if (narrative.state === 'missing') {
    host.problems.push(`原生 required_outputs 要求交付 ${narrative.path}，但文件缺失`);
    host.skipped.push({ what: '宿主扩展（可选）', why: `${narrative.path} 缺失，宿主扩展章未执行` });
  } else {
    const hasEvents = statWant?.state === 'ready';
    const hasObligations = applied.length > 0 || selected.length > 0 || hasEvents;
    const unresolvedReasons = [
      ...(!knowledge ? ['激活知识派生失败'] : !judged ? ['蓝图读不到'] : []),
      ...(judged?.problems?.length ? ['设计里的知识判断有缺口（见设计判断组）'] : []),
      ...(statWant?.state === 'unresolved' ? [statWant.why || '埋点明细归属引用未解析'] : []),
    ];
    if (!judged) {
      host.skipped.push({ what: '宿主扩展（可选）', why: unresolvedReasons.join('；') });
    } else {
      const canOmit = !unresolvedReasons.length && !hasObligations;
      host.problems.push(...hostChapterProblems(narrative.text, {
        file: 'plan.md', anchor: '宿主扩展（可选）', judged,
        acceptance: inputs.acceptance, acceptanceSource: inputs.acceptanceSource,
        events: hasEvents, allowOmit: canOmit,
      }));
      if (unresolvedReasons.length) {
        host.skipped.push({ what: hasObligations ? '宿主扩展（可选）未解析部分' : '宿主扩展（可选）', why: `${unresolvedReasons.join('；')}——不得以空集合判确无义务` });
      }
      if (!inputs.acceptance) host.skipped.push({ what: '扩展章引用的验收编号', why: inputs.why });
    }
  }

  // ---- 本阶段审查报告（C08）：同 subject 首报保护 ----
  groups.push({ name: '审查报告（C08）', problems: c08ReportProblems(ctx.projectRoot, ctx.feature, 'plan'), skipped: [] });

  return gate(ctx, { groups });
});
