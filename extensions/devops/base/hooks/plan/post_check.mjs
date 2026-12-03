/**
 * plan 阶段 post_check（实例扩展）—— 设计里的知识判断是否**落到了契约实体上**。
 *
 * 适用性只在设计里（CU 蓝图的规约与模式适用性事实；非 CU 维护 Feature 原生契约里同形态的 `knowledge_facts`）。
 * 本阶段核这几件事：
 *   ① **挂对地方**——must 只挂五类实体，`files` 只是预测的实现文件；`source_ref` 指激活规约的条目，text 写了，verify 取值封闭；
 *   ② **判断与义务一致**——本施工单位承接的每条适用规约条目至少有一处 must（`source_ref` 指它），
 *      CU 的每条 must 都出自本单位承接的适用条目；
 *   ③ **模式角色**——承担角色的实体带 `pattern_roles`，模式是选中的、角色是模式声明的，本单位承担的角色都有实体承担；
 *   ④ **引用**——用例引的验收编号存在；
 *   ⑤ **埋点逐点落实**——蓝图里落在本单位的每个统计点，plan.md 的逐点表里有行，责任方法是契约声明的方法。
 *   ⑥ **宿主扩展章**——plan.md「宿主扩展（可选）」在，承接的规约、选中模式与埋点各有小节，规约编号引得到，逐点表在「埋点」小节里。
 *   ⑦ **章节编号与本文引用**——plan.md 带号子节以父节号开头、同一层不重号；表里「承载设计章」列的「号. 章名」指本文同一章。
 *
 * 「义务是不是真的被应用了」「text 写的是不是本需求的设计」是语义判断，归独立审查。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { guard, gate } from '../shared/gate.mjs';
import { activeKnowledge } from '../shared/knowledge.mjs';
import { activation, entryOf, featureKnowledge, knowledgeAcceptanceProblems, knowledgeSource, rolesOf, unitDuties } from '../shared/knowledge-application.mjs';
import { chapterNumberProblems, chapterRefProblems } from '../shared/chapters.mjs';
import { hostChapterProblems } from '../shared/host-chapter.mjs';
import { obligationsFromContracts, misplacedMust, patternRolesFromContracts, unidentifiedCarriers, verifyProblem }
  from '../shared/obligations.mjs';
import { readTextOrNull } from '../shared/paths.mjs';
import { designStatPoints, planStatRows, planStatTableIssues, pointKey } from '../shared/stat-points.mjs';
import { acceptanceIds, entityId, phaseArtifacts, resourceEntries } from '../shared/contracts.mjs';
import { reportProblems } from '../shared/verifier-report.mjs';

const hasPhysicalAcceptance = (dir) => Boolean(dir && fs.existsSync(path.join(dir, 'acceptance.yaml')));

/**
 * `use-cases.yaml` 里 `linked_acceptance` 引的编号都要在 `acceptance.yaml` 里存在。
 * 验收编号取 acceptance 顶层各列表条目的 `id`，不认前缀；文件缺席或读不了与悬空引用分开报。
 */
function acceptanceRefProblems(inputs, group) {
  const cases = inputs.useCases;
  if (!cases) return [];
  if (!inputs.acceptance) {
    group.skipped.push({ what: '用例的验收引用', why: inputs.why });
    return [];
  }
  const ids = acceptanceIds(inputs.acceptance);
  const dangling = new Map();
  const walk = (node, at) => {
    if (Array.isArray(node)) { node.forEach(n => walk(n, at)); return; }
    if (!node || typeof node !== 'object') return;
    const here = node.id ? String(node.id) : at;
    for (const ref of Array.isArray(node.linked_acceptance) ? node.linked_acceptance : []) {
      if (!ids.has(String(ref))) dangling.set(String(ref), [...(dangling.get(String(ref)) ?? []), here]);
    }
    Object.values(node).forEach(v => walk(v, here));
  };
  walk(cases, '');
  const src = hasPhysicalAcceptance(inputs.dir) ? 'acceptance.yaml ' : '原生派生验收';
  return [...dangling].map(([ref, at]) => `use-cases.yaml 引了验收 ${ref}（${[...new Set(at)].join('、')}），${src}里没有这个编号——验收编号取本阶段有效验收各列表条目的 id，下游按编号取验收`);
}

/**
 * 埋点逐点落实：蓝图落在本单位的每个统计点在 plan.md 的逐点表里有行，每行的责任方法是契约声明的方法。
 * 区分无蓝图、合法无本单位义务（或归属他方 CU）、纯外部取数、归属引用无法解析（阻塞）与有明细却缺点位表（阻塞）。
 */
function statProblems(inputs, design, contracts, group) {
  const want = designStatPoints(design);
  // 先聚合全部无法解析的归属问题，绝不被其他明细或跳过分支吞掉
  if (want.problems.length) group.problems.push(...want.problems);
  if (want.state === 'none' || want.state === 'missing') { group.skipped.push({ what: '埋点逐统计点落实', why: want.why }); return; }
  if (want.state === 'unresolved') return;
  for (const d of want.details) if (!d.lead) group.problems.push(`埋点明细「${d.title}」（${d.id}）缺定义段——由设计负责方在蓝图补齐`);
  if (want.state === 'empty') { group.skipped.push({ what: '埋点逐统计点落实（无本端统计点表）', why: `落在本施工单位的埋点明细（${want.details.map(d => d.id).join('、')}）无「统计点」表；机械层不按正文词句豁免，已连同原文与关联缺口交独立审查核实本端观察什么、谁能结算及是否缺设计` }); return; }
  const tableless = want.details.filter(d => !d.rows.length);
  if (tableless.length) group.skipped.push({ what: '无统计点表的埋点明细（与有效表并存）', why: `明细（${tableless.map(d => d.id).join('、')}）无「统计点」表，机械层未签适用性，已连同原文与关联缺口交独立审查核实` });
  const planText = readTextOrNull(path.join(inputs.dir, 'plan', 'plan.md'));
  if (planText === null) {
    // 埋点义务照样送到审查：它对着契约方法说明与验收逐点核；这里只是 Markdown 逐点表的一致性不适用
    group.skipped.push({ what: 'plan.md 逐点表一致性', why: '这一次没有 plan.md；统计点由契约方法说明与验收承载，交独立审查逐点核' });
    return;
  }
  const tableIssues = planStatTableIssues(planText);
  if (tableIssues.length) group.problems.push(...tableIssues);
  const rows = planStatRows(planText);
  const points = want.details.flatMap(d => d.rows.map(r => r[0]));
  const have = new Set(rows.map(r => pointKey(r.point)));
  const missing = [...new Set(points.filter(p => !have.has(pointKey(p))))];
  if (missing.length && (!tableIssues.length || rows.length)) {
    group.problems.push(`plan.md：蓝图埋点明细的这些统计点在逐点表里没有行：${missing.join('、')}——逐点表是表头含「统计点」与「责任方法」的表，`
      + '统计点名去掉空白与标记后按名比对，每个统计点列出适用结果及责任方法，允许多行');
  }
  if (!contracts) { group.skipped.push({ what: '责任方法', why: '契约读不到' }); return; }
  const list = (x) => (Array.isArray(x) ? x : []);
  const declared = new Set(list(contracts.interfaces).flatMap(i => list(i?.methods).map(m => `${entityId('interfaces', i)}.${m?.name}`)));
  const seen = new Map();
  for (const r of rows) {
    const k = (seen.get(pointKey(r.point)) ?? 0) + 1;
    seen.set(pointKey(r.point), k);
    const at = `plan.md 逐点表「${r.point}」第 ${k} 条结果行`;
    if (r.result === '') group.problems.push(`${at}显式「结果」列为空——逐点表含「结果」列时每行须写清适用的业务结果`);
    if (!r.methods.length) group.problems.push(`${at}没写责任方法——「责任方法」列按「接口.方法」读，指向 contracts.yaml 里决定这个结果的那个方法`);
    const unknown = r.methods.filter(m => !declared.has(m));
    if (unknown.length) {
      group.problems.push(`${at}的责任方法 ${unknown.join('、')} 在 contracts.yaml 的 interfaces[].methods[] 里找不到——责任方法按「接口.方法」与契约声明的方法比对`);
    }
  }
}

export default guard('plan', async (ctx) => {
  const contract = { name: '契约可读与 must 挂位', problems: [], skipped: [] };
  const design = { name: '设计里的知识判断', problems: [], skipped: [] };
  const obligation = { name: '每条 must 自身', problems: [], skipped: [] };
  const consistency = { name: '判断与义务一致', problems: [], skipped: [] };
  const pattern = { name: '模式角色', problems: [], skipped: [] };
  const reference = { name: '验收的知识归属与用例引用', problems: [], skipped: [] };
  const stat = { name: '埋点逐统计点落实', problems: [], skipped: [] };
  const groups = [contract, design, obligation, consistency, pattern, reference, stat];

  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'plan');
  if (!inputs.dir) return gate(ctx, { problems: inputs.problems });
  groups.unshift({ name: '原生对本阶段输入报的问题', problems: inputs.problems, skipped: [] });
  reference.problems.push(...acceptanceRefProblems(inputs, reference));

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

  if (judged) statProblems(inputs, judged, contracts, stat);

  // ---- 宿主扩展章：plan.md「宿主扩展（可选）」在，承接的规约、选中模式与埋点各有小节，逐点表在「埋点」小节里 ----
  const planText = inputs.dir ? readTextOrNull(path.join(inputs.dir, 'plan', 'plan.md')) : null;
  const host = { name: '宿主扩展章', problems: [], skipped: [] };
  groups.push(host);
  if (planText === null) host.skipped.push({ what: '宿主扩展（可选）', why: '这一次没有 plan.md；承接在契约的 must、pattern_roles 与方法说明里' });
  else if (!judged) host.skipped.push({ what: '宿主扩展（可选）', why: '激活知识派生失败，承接范围无从确定' });
  else {
    host.problems.push(...hostChapterProblems(planText, { file: 'plan.md', anchor: '宿主扩展（可选）', judged,
      acceptance: inputs.acceptance, acceptanceSource: hasPhysicalAcceptance(inputs.dir) ? 'acceptance.yaml' : '原生派生验收',
      events: designStatPoints(judged).state === 'ready' }));
    if (!inputs.acceptance) host.skipped.push({ what: '扩展章引用的验收编号', why: inputs.why });
  }

  // ---- 章节编号与本文引用：只核 plan.md 自己的号与标题，不定固定章号 ----
  const numbering = { name: '章节编号与本文引用', problems: [], skipped: [] };
  groups.push(numbering);
  if (planText === null) numbering.skipped.push({ what: 'plan.md 章节编号与本文引用', why: '这一次没有 plan.md' });
  else {
    numbering.problems.push(...[...chapterNumberProblems(planText), ...chapterRefProblems(planText, '承载设计章')]
      .map(p => `plan.md：${p}`));
  }

  // ---- 本阶段审查报告：格式、判据全不全、一对象一结论、WARN 行的处置 ----
  groups.push({ name: '审查报告', problems: reportProblems(ctx.projectRoot, ctx.feature, 'plan'), skipped: [] });

  return gate(ctx, { groups });
});
