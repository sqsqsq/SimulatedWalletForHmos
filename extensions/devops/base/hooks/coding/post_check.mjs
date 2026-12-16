/**
 * coding 阶段 post_check（实例扩展）—— 义务在代码里**真的落到了那个实体上**吗。
 *
 * 本阶段的证据是代码本身。机械层只查它判得了、且对已知违规有区分力的几件事：
 *   ① 契约点名的实体，在实际实现文件里在不在（抹掉注释再找：只在注释里出现不算）；
 *   ② 规约自带探针的，对形态匹配的每处落点自动跑——带「阻断：」的形态就是要求，
 *      不过即这处未落实、后果按强制力；不带的只是取证线索，不过记证据缺口；
 *   ③ 注释里不写激活清单里的规约编号——追踪链在契约与验收里，注释只写代码意图。
 *
 * 模式角色的真实调用、注册与协作（含同文件有效协作与空挂角色）由独立审查按 `patternRolesFromContracts` 与实际源码裁定，
 * 不再对每个角色默认强制跨文件 `referenced_outside_definition`。规约自己明确声明的探针仍由 ② 消费。
 *
 * **本文件不含任何规则编号、域前缀或来自规约的正则字面**：探针表达式随知识走
 * （规约表的「探针」列），换一套知识这里一个字都不用改。
 *
 * 实际实现文件取原生的定位（契约预测的引用加有效基线以来的实际源码变更），预测不是白名单；基线不可得时只剩预测，
 * 「找不到实体」「没有调用」不下结论，报这组证据缺口。
 *
 * 「落得对不对」是语义判断，归 overlay。机械层越权下语义结论，就成了「写了字就算做了」。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { contractFiles, phaseArtifacts, resolveEntityRef } from '../shared/contracts.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';
import { activeKnowledge } from '../shared/knowledge.mjs';
import { implementationInputs } from '../shared/framework-access.mjs';
import { activation, entryOf, knowledgeSource } from '../shared/knowledge-application.mjs';
import { obligationsFromContracts, patternRolesFromContracts } from '../shared/obligations.mjs';
import { blankComments, runProbe } from '../shared/probes.mjs';


/** 落点末段标识符：`data_models.A.b` → `b`；`files.dir/X.ext` → `X`。 */
function tailIdentifier(entityPath) {
  const raw = String(entityPath ?? '');
  const last = raw.split('.').pop() ?? '';
  return last.includes('/') ? (last.split('/').pop() ?? '').replace(/\.[^.]+$/, '') : last;
}

/** 实现文件原文；读不到的不列。 */
function sources(projectRoot, files) {
  return files.map(rel => {
    try {
      return { rel, text: fs.readFileSync(path.resolve(projectRoot, rel), 'utf-8') };
    } catch {
      return null;
    }
  }).filter(Boolean);
}

export default guard('coding', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'coding', ctx.runId);
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'coding') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '义务落点与探针', why: inputs.why }] });

  let knowledge;
  try {
    knowledge = activeKnowledge(ctx.projectRoot);
  } catch (e) {
    return done({ problems: [`激活知识派生失败（coding 门禁按激活知识取规约的探针与编号）：${e.message}`] });
  }

  const obligations = obligationsFromContracts(contracts);
  const roles = patternRolesFromContracts(contracts);
  if (!obligations.length && !roles.length) {
    return done({
      skipped: [{ what: '义务落点与探针', why: '契约里没有 must，也没有承担模式角色的实体' }],
    });
  }

  let actual;
  try {
    actual = implementationInputs(ctx.projectRoot, ctx.feature, contractFiles(contracts), contracts.modules ?? [], ctx.runId);
  } catch (e) {
    return done({ problems: [`实际实现文件取不到（原生 diff-scope）：${e.message}`] });
  }
  const present = actual.files;
  // 基线不可得：集合只剩契约预测的引用，「找不到」「没调用」不能当未落实
  const partial = actual.baseline.available ? null
    : `有效基线不可得（${actual.baseline.reason}），实现文件只剩契约预测的引用；没找到不判未落实`;
  if (!present.length) {
    // 一个现存实现文件都没有：框架原生的文件完整性门禁会报，这里不重复；但要报出这组判据没跑成
    return done({
      skipped: [{ what: '义务落点与探针', why: partial ?? '契约预测的引用与实际源码变更里都还没有现存实现文件' }],
    });
  }

  const problems = [];
  const warnings = [];
  const unproven = [];
  const code = sources(ctx.projectRoot, present).map(s => ({ ...s, blank: blankComments(s.text) }));

  // ---- 1. 落点实体在代码里存在（注释抹掉之后）----
  for (const ob of obligations) {
    const resolved = resolveEntityRef(contracts, ob.entityPath);
    if (/[/\\]/.test(resolved.tail)) continue;            // 路径类落点同上
    const name = tailIdentifier(ob.entityPath);
    if (!name) continue;
    const re = new RegExp(`\\b${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`);
    if (code.some(s => re.test(s.blank))) continue;
    if (partial) unproven.push(`义务 ${ob.rule} 的落点「${name}」`);
    else {
      problems.push(`义务 ${ob.rule} 挂在「${ob.entityPath}」上，代码里找不到「${name}」`
        + '——门禁取 contracts.yaml 落点的末段标识符，在实际实现文件（契约预测的引用加有效基线以来的实际源码变更）里抹掉注释后按整词找');
    }
  }

  // ---- 2. 规约自带的探针：对形态匹配的每处落点跑，结果按「阻断」声明与强制力处置 ----
  // 不按实体收窄的探针，同一判断挂几处就会扫同一批文件、得同一个结果：按判断 + 结果只报一次。
  // 编号不是身份：不同来源的同编号规约是不同判断，强制力各自处置
  const reported = new Set();
  const active = activation(ctx.projectRoot, knowledge);
  for (const ob of obligations) {
    const entry = entryOf(knowledge, knowledgeSource(active, ob.sourceRef));
    const probe = entry?.probe;
    if (!probe || (probe.kind === 'present_in_method' && ob.entityKind !== 'interfaces')) continue;
    const r = runProbe(probe, {
      projectRoot: ctx.projectRoot,
      files: present,
      entityName: tailIdentifier(ob.entityPath),
      entityKind: ob.entityKind,
    });
    const where = `义务 ${ob.rule}（${ob.entityPath}，出自 ${ob.sourceRef}）的探针`;
    const key = `${ob.sourceRef}|${r.ok}|${r.detail}`;
    if (reported.has(key)) continue;
    reported.add(key);
    if (!r.scanned) {
      // 0 命中要出声：探针写错了与代码没问题，在结果上完全同形
      warnings.push(`${where}扫描 0 个文件——形态可能不匹配本工程：${r.detail}`);
    } else if (r.ok) {
      continue;
    } else if (!probe.blocking) {
      warnings.push(`${where}没认出要找的形态（证据缺口，落没落实交 verifier 与实机判）：${r.detail}`);
    } else if (entry.force === '红线') {
      problems.push(`${where}未过：${r.detail}——探针带「阻断：」前缀，形态本身就是要求，而这条规约是红线：未过即阻断`);
    } else {
      warnings.push(`${where}未过，这一处记未落实（${entry.force}，review 复核表要写依据）：${r.detail}`);
    }
  }

  // ---- 2.5. 模式角色实体的确定性可证检查：实体存在且非零引用孤立定义（允许同文件有效协作，不强制跨文件）----
  for (const pr of roles) {
    const entity = String(pr.entity ?? '').trim();
    if (!entity) continue;
    const esc = entity.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const wordRe = new RegExp(`\\b${esc}\\b`, 'g');
    const entryRe = new RegExp(`@Entry\\b[\\s\\S]{0,120}\\b${esc}\\b`);
    let hits = 0;
    let isEntry = false;
    for (const s of code) {
      const m = s.blank.match(wordRe);
      if (m) hits += m.length;
      if (entryRe.test(s.blank)) isEntry = true;
    }
    if (hits === 0) {
      if (partial) unproven.push(`模式 ${pr.patternRef} 的角色「${pr.role}」（${pr.entityPath}）的存在性`);
      else {
        problems.push(`模式 ${pr.patternRef} 的角色「${pr.role}」挂在「${pr.entityPath}」上，实际实现代码里找不到「${entity}」`
          + '——门禁在抹掉注释后的实际实现文件里按整词核实体存在性，只在注释里出现不算');
      }
    } else if (hits === 1 && !isEntry) {
      if (partial) unproven.push(`模式 ${pr.patternRef} 的角色「${pr.role}」（${pr.entityPath}）的调用或协作`);
      else {
        problems.push(`模式 ${pr.patternRef} 的角色「${pr.role}」（${pr.entityPath}）在全部实际实现代码里仅出现 1 次（仅定义、同文件与跨文件均无任何调用或引用）`
          + '——允许同文件有效协作，但仅声明从未引用的空挂角色不构成模式落地');
      }
    }
  }

  // ---- 3. 注释里的规约编号：只扫注释，只认激活清单里的编号；它治习惯，不是落实证明 ----
  const ids = new Set(knowledge.entries.map(e => e.id));
  for (const s of code) {
    const blank = s.blank.split(/\r?\n/);
    s.text.split(/\r?\n/).forEach((line, i) => {
      let note = '';
      for (let k = 0; k < line.length; k++) if (blank[i][k] !== line[k]) note += line[k];
      for (const m of note.matchAll(/\b[A-Z][A-Z0-9]*-\d+\b/g)) {
        if (ids.has(m[0])) {
          problems.push(`${s.rel}:${i + 1} 注释里写了规约编号 ${m[0]}——门禁只扫注释、只认激活清单里的编号；编号的追踪链在契约与验收里，注释只写这段代码的意图`);
        }
      }
    });
  }

  return done({ problems, warnings, skipped: unproven.map(what => ({ what, why: partial })) });
});
