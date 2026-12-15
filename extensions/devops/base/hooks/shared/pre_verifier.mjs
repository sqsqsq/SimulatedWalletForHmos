/**
 * pre_verifier —— 告诉 verifier **本阶段的知识判断在哪份文件里、按什么判**。
 *
 * 契约：stdin JSON ctx → stdout JSON { promptFragments: string[] }（总注入严格 <= 3072 UTF-8 B；
 * 超限时先幂等写入 `<cu>/context/verifier-obligations-<phase>-<完整内容SHA>.md` 再注入汇总与文件指针）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { phaseArtifacts, knowledgeCriteria } from './contracts.mjs';
import { featureDir, utLayerClassifier } from './framework-access.mjs';
import { overlayChecks } from './gate.mjs';
import { activeKnowledge, knowledgeGuide } from './knowledge.mjs';
import { activation, entryOf, featureKnowledge, knowledgeSource, unitContext } from './knowledge-application.mjs';
import { knowledgeTaskData } from './knowledge-task.mjs';
import { obligationsFromContracts, patternRolesFromContracts } from './obligations.mjs';
import { extensionRoot, featureRoot, relDisplay } from './paths.mjs';
import { stageNarrative } from './host-chapter.mjs';
import { ensureMermaid } from '../../skills/story/scripts/core/figures.mjs';
import { designStatPoints, externalGapLines, formatAcceptanceEntries, formatGapDetail, planEventSectionText, statDelivery, statDetailMeta } from './stat-points.mjs';

/** 知识类判据的命名前缀 —— 只用来决定这一段要不要讲「知识判断在哪份文件里」。 */
const KNOWLEDGE_CHECK_PREFIX = 'knowledge_';

/** 本阶段被审的知识判断在哪：判断由蓝图设计形成，spec 核验收承接，plan 冻结成契约上的 must，之后各阶段按它落实与取证。 */
const SOURCE_OF_TRUTH = {
  spec: { file: 'acceptance.yaml', what: '本施工单位承接的适用规约条目（蓝图适用性事实里判定适用的）有没有验收条目承接（`knowledge_refs` 列着它）' },
  plan: { file: 'contracts.yaml', what: '每条承接的适用规约条目挂在哪个实体上（`must`，`source_ref` 指条目）、选中模式的角色由哪个实体承担（`pattern_roles`）' },
  coding: { file: 'contracts.yaml', what: '契约实体上的每条 `must` 与 `pattern_roles`，代码里有没有真实入口、调用与协作行为' },
  review: { file: 'contracts.yaml', what: '契约实体上的每条 `must`（按完整 `source_ref` + `落点`）与 `pattern_roles`（按完整 `pattern_ref` + `role` + `落点`）在复核表里的逐处结论与实物证据' },
  ut: { file: 'contracts.yaml', what: '关联到 `acceptance.yaml` 里按原生 `ut_layer`（`unit` / `both`）归单测的验收条目、`ut_focus` 与真实执行证据（并核 `must.verify` 一致性）' },
  testing: { file: 'contracts.yaml', what: '关联到 `acceptance.yaml` 里按原生 `ut_layer`（`device` / `both`）归实机的验收条目、`device_focus`、`test-plan.md` TC 映射与真实执行原件（并核 `must.verify` 一致性）' },
};

/** 表格一格：竖线转义、换行压成空格，空值写「—」。 */
const cell = (value) => String(value ?? '').replace(/\|/g, '\\|').replace(/\s*\r?\n\s*/g, ' ').trim() || '—';

/**
 * spec：本施工单位相关的知识判断一条一行（规约逐条、整域无关一行、选中或拒绝的模式一行），原条目、判定、理由与落点并列；
 * 审查对着原文核验收是否承接了适用的那些。
 */
function decisionTable(projectRoot, feature, knowledge, inputs) {
  const judged = featureKnowledge(projectRoot, feature, inputs.contracts);
  const { mine, common } = unitContext(judged);
  const gaps = judged.problems.map(p => `- **设计缺口**：${p}`);
  if (!mine.length && !common.length) return [`${judged.label} 里没有与本施工单位相关的知识判断。`, ...gaps];
  // 没有承担实体的：适用的评审动作指向需求级对象，不适用与拒绝是需求级公共依据（宿主扩展章引用其理由），
  // 只指决定或缺口的待定是归属待核的公共缺口；承担实体在别的单位的不列
  const where = d => (mine.includes(d) ? cell(d.target_refs.join('、'))
    : d.outcome === 'pending' ? cell(`归属待核的公共知识缺口（${d.target_refs.join('、')}）`)
      : d.outcome === 'applied' && d.reviewAction ? cell(`需求级评审动作（${d.target_refs.join('、') || '无对象'}）`)
        : '需求级公共依据（无落点）');
  const what = d => (d.kind === 'patterns' ? '模式' : d.domain ? '整域' : d.unit);
  return ['| 来源 | 条目 | 原文 | 判定 | 理由 | 落点 |', '|---|---|---|---|---|---|',
    ...[...mine, ...common].map(d => `| ${d.source_ref} | ${what(d)} `
      + `| ${cell(entryOf(knowledge, d)?.constraint ?? (d.kind === 'patterns' ? '（模式，见知识任务原文）' : '（整域，见知识任务原文）'))} `
      + `| ${d.outcome} | ${cell(d.rationale)} | ${where(d)} |`),
    ...gaps];
}

/**
 * plan 及之后：每条出现过的规约一行，原条目与契约上挂着它的全部 `must` 并列。
 * 审查判「must 是不是这条规约要求的那件事、是否改变了规约原义」，要对着原文判。
 */
function obligationTable(projectRoot, feature, knowledge, inputs) {
  const contracts = inputs.contracts;
  if (!contracts) return [`**契约拿不到**：${inputs.why}——原义与 must 无从并列，未验证。`];
  const musts = obligationsFromContracts(contracts).filter(o => o.sourceRef);
  const roles = patternRolesFromContracts(contracts);
  if (!musts.length && !roles.length) return ['契约上一条 `must` 与 `pattern_roles` 都没有。'];
  // 条目按义务出自的来源找（知识文件 + 编号）：不同文件同编号的规约各成一行
  const active = activation(projectRoot, knowledge);
  const rows = [];
  if (musts.length) {
    const groups = new Map();
    for (const o of musts) groups.set(o.sourceRef, [...(groups.get(o.sourceRef) ?? []), o]);
    rows.push('| 条目（source_ref） | 约束原文 | 命中后要给出 | 附注 | 契约上的 must（实体：要落实成什么 · verify） |',
      '|---|---|---|---|---|');
    for (const [ref, list] of groups) {
      const e = entryOf(knowledge, knowledgeSource(active, ref));
      const cells = list.map(o => `${o.entityPath}：${o.text || '（没写 text）'} · ${o.verify || '—'}`);
      rows.push(`| ${cell(ref)} | ${cell(e?.constraint ?? '（认不回激活规约的条目）')} | ${cell(e?.handling)} | ${cell(e?.note)} `
        + `| ${cells.map(cell).join('<br>')} |`);
    }
  } else {
    rows.push('契约上一条 `must` 都没有。');
  }
  if (roles.length) {
    rows.push('', '**契约承担的模式角色（`pattern_roles`，review 按完整 `pattern_ref` + `role` + `落点` 逐处核实际协作证据）**：',
      '', '| pattern_ref | 角色（role） | 承担实体（落点） | 预测实现文件 |', '|---|---|---|---|',
      ...roles.map(r => `| ${cell(r.patternRef)} | ${cell(r.role)} | ${cell(r.entityPath)} | ${cell(r.path ?? '—')} |`));
  }
  return rows;
}

/**
 * ut / testing：按验收条目自身原生 `ut_layer` 并列给独核，说明哪些场景归本侧、哪些归另一侧及执行取证边界（不读 `script-report.json`）。
 */
function acceptanceLayerSection(projectRoot, phase, inputs) {
  if (phase !== 'ut' && phase !== 'testing') return [];
  if (!inputs.contracts) return [];
  const musts = obligationsFromContracts(inputs.contracts);
  if (!musts.length) return [];
  if (!inputs.acceptance) {
    return ['', `**验收分派拿不到**：${inputs.why}——无法按原生 ut_layer 确认本阶段待核验收条目。`];
  }
  const { byRef, problems } = knowledgeCriteria(inputs.acceptance);
  const { normalizeUtLayer, isUnitUtLayer, isDeviceUtLayer } = utLayerClassifier(projectRoot);
  const wantCheck = phase === 'ut' ? isUnitUtLayer : isDeviceUtLayer;
  const focusKey = phase === 'ut' ? 'ut_focus' : 'device_focus';
  const rows = ['', `**本阶段按验收层级（\`ut_layer\`）分派的场景与取证边界（\`${inputs.acceptanceSource}\`）**：`, ''];
  if (problems.length) rows.push(...problems.map(p => `- **验收桥接缺口**：${p}`), '');
  const seenRefs = new Set();
  const tableRows = [];
  for (const ob of musts) {
    if (!ob.sourceRef || seenRefs.has(ob.sourceRef)) continue;
    seenRefs.add(ob.sourceRef);
    const entries = byRef.get(ob.sourceRef) ?? [];
    if (!entries.length) {
      tableRows.push(`| ${cell(ob.sourceRef)} | ${cell(ob.verify)} | — | — | 无 \`knowledge_refs\` 关联验收条目（待核） |`);
      continue;
    }
    for (const c of entries) {
      const layer = normalizeUtLayer(c.ut_layer);
      const inScope = layer ? wantCheck(layer) : false;
      const focus = c[focusKey] ?? c.expected ?? c.scenario ?? c.description;
      const scopeTag = !layer ? `非法层级(${c.ut_layer ?? '空'})` : inScope ? '本阶段须核' : `归另一侧(${layer})`;
      tableRows.push(`| ${cell(ob.sourceRef)} | ${cell(ob.verify)} | ${cell(c.id)} | ${cell(layer ?? c.ut_layer ?? '未写')} | ${scopeTag}：${cell(focus)} |`);
    }
  }
  if (tableRows.length) {
    rows.push('| source_ref | must.verify | 验收编号 | ut_layer | 本侧核查重点 |', '|---|---|---|---|---|', ...tableRows);
  }
  if (phase === 'ut') {
    rows.push('', '- **UT 执行取证边界**：若运行后结果中的 `executedUtChecks` 不含 `executionOriginals`，单凭 `ac-coverage.json` 或用例 `[AC-N]` 标签不足以证明断言已真实运行通过；若存在 `unsupported_gap` 仍须保留在分母中如实披露，不得算作 PASS 或忽略；`candidate` 候选映射不算精确覆盖。');
  } else {
    rows.push('', '- **实机执行取证边界**：interactive 模式缺少 goal 规范的 `device-test-evidence.json` 时，须核当前 `test-plan.md` 结构化 TC→AC 映射、实际设备/模拟范围、当前 HAP 指纹、截图/日志或人工走查原件与两侧结果；存在 `unsupported_gap` 仍留分母、不算 PASS；未实测或缺支持写明未验证与缺口原因。');
  }
  return rows;
}

/**
 * plan：把蓝图 `kind: event` 埋点明细原文、关联缺口、契约方法说明与当前 plan.md「宿主扩展（可选）·埋点」原文并列给独核；
 * 不再固定「统计点 / 责任方法 / 结果」列名，改为逐业务节点与适用结果走查。
 */
function statPointTable(projectRoot, feature, inputs) {
  const judged = featureKnowledge(projectRoot, feature, inputs.contracts);
  const design = designStatPoints(judged);
  const unresolvedHead = design.problems.length ? ['**埋点归属解析失败（阻塞，不能当作无埋点义务跳过）**：', ...design.problems.map(p => `- ${p}`), ''] : [];
  if (design.state === 'none' || design.state === 'missing') {
    const ext = externalGapLines(design.externalGaps);
    return ext.length
      ? [...unresolvedHead, `${design.why}：暂未指向本施工单位设计节点，须独立核对以下缺口责任方、解锁条件与影响的真实归属：`, '', ...ext]
      : [...unresolvedHead, `${design.why}：埋点这一项按本阶段原有要求审，不另立缺口。`];
  }
  if (design.state === 'unresolved') return [...unresolvedHead.slice(0, -1), ...(design.externalGaps?.length ? ['', ...externalGapLines(design.externalGaps)] : [])];
  const narrative = stageNarrative(inputs, 'plan.md');
  if (narrative.state !== 'ready') {
    const head = narrative.state === 'unknown' ? `**原生输出事实未取得（${narrative.reason}）**：不能按无 \`plan.md\` 豁免，须先取得有效的 \`required_outputs\` 并补核埋点方案或契约说明。`
      : narrative.state === 'missing' ? `**原生 \`required_outputs\` 要求交付 \`${narrative.path}\`，但文件缺失**：不能按无 \`plan.md\` 豁免；补齐 \`${narrative.path}\` 及其「埋点」小节后再审。`
        : '原生 `required_outputs` 未要求生成 `plan.md`（即使磁盘残留旧 `plan/plan.md` 也不读入）：这一次没有 plan.md，逐个业务节点核契约方法说明与验收里有没有写出适用结果、记录方法、去重、隐私与验证方式，缺哪个点名哪个。';
    return [...unresolvedHead, ...(narrative.state === 'not_required' ? [...statDelivery(judged, inputs.contracts), '', head]
      : [head, '', ...statDelivery(judged, inputs.contracts)])];
  }
  const planText = narrative.text;
  const eventBody = planEventSectionText(planText);
  const bodyIssues = design.details.flatMap(d => d.problems);
  const gapLines = design.details.filter(d => d.gapDetails?.length).map(d => `- **${d.title}**（${d.id}）关联缺口：${d.gapDetails.map(formatGapDetail).join('；')}`);
  const rows = [
    ...unresolvedHead,
    ...(!planText.trim() ? [`- **\`${narrative.path}\` 为空文件**：原生要求交付但正文为空，不得按无 \`plan.md\` 豁免，全部埋点义务均视为缺失。`, ''] : []),
    ...(bodyIssues.length ? [...bodyIssues.map(i => `- **设计侧埋点原件缺口**：${i}`), ''] : []),
    ...statDelivery(judged, inputs.contracts),
    '',
    `**本次 \`${narrative.path}\`「宿主扩展（可选）·埋点」原文**：`,
    '',
    ...(eventBody === null
      ? ['（`plan.md` 缺少「宿主扩展（可选）·埋点」小节）']
      : !eventBody
        ? ['（「宿主扩展（可选）·埋点」小节内容为空）']
        : eventBody.split(/\r?\n/).map(l => (l ? `> ${l}` : '>'))),
  ];
  if (gapLines.length) rows.push('', '**埋点关联缺口（含负责方、解锁条件与影响）**：', ...gapLines);
  rows.push('', '从每个业务节点走完适用的各个结果，在本次方案中找到谁何时获知、用哪个方法记录、如何避免重记，并检查缺项与错配；'
    + '按读者含 plan 的项目上报知识核项目规则可得字段是否给出具体值、尝试去重与迟到/跨日口径、允许上报的隐私字段白名单（脱敏展示字段不自动可上报）、上报失败隔离、验证责任与有效验收编号，'
    + '以及知识要求的角色在契约里是否都有承载它的实体与方法。');
  return rows;
}

const VERIFIER_INJECT_LIMIT = 3072;

function allChecksFragment(checks) {
  const rows = Object.entries(checks).map(([id, c]) => {
    const first = String(c?.description ?? '').replace(/\s+/g, ' ').trim().split(/(?<=[。；])/)[0];
    return `- \`${id}\`（${c?.severity ?? '未定级'}）：${first}`;
  });
  return ['## 本阶段扩展语义判据（按原生 Verifier 合同逐条出结论）', '', ...rows].join('\n');
}

function capInjectedFragment(projectRoot, feature, phase, checkIds, checks, source, fullText, summaryLine) {
  if (Buffer.byteLength(fullText, 'utf8') <= VERIFIER_INJECT_LIMIT) return [fullText];
  const fullSha = crypto.createHash('sha256').update(fullText, 'utf8').digest('hex');
  const cuDir = featureDir(projectRoot, feature) || featureRoot(projectRoot, feature);
  const outPath = path.join(cuDir, 'context', `verifier-obligations-${phase}-${fullSha}.md`);
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  if (!fs.existsSync(outPath)) fs.writeFileSync(outPath, fullText, 'utf8');
  const rel = relDisplay(projectRoot, outPath);
  const checkRows = checkIds.map(id => `- \`${id}\`（${checks[id]?.severity ?? 'MAJOR'}）`);
  const core = [
    `## 本阶段扩展语义判据与完整对照表指针（${phase}）`,
    `- 被审真相：\`${source.file}\`（${source.what}）`,
    ...checkRows,
    `- 完整对照表路径：\`${rel}\``,
    `- 完整对照表 SHA-256：\`sha256:${fullSha}\``,
    '- **必做**：实际内容超过 3072 B 注入上限，已完整落盘上列文件（零删减）；派发后须先完整读取该文件及所列原件，再按原生 Verifier 合同逐条裁决。',
  ];
  const compactCore = [
    `## 本阶段扩展语义判据与完整对照表指针（${phase}）`,
    `- 被审真相：\`${source.file}\``,
    `- 语义判据（${checkIds.length} 项）：${checkIds.join('、')}`,
    `- 完整对照表路径：\`${rel}\``,
    `- 完整对照表 SHA-256：\`sha256:${fullSha}\``,
    '- **必做**：实际内容超出 3072 B 注入上限，已完整落盘上列文件（零删减）；先完整读取该文件及所列原件，再逐条裁决。',
  ];
  const withHint = summaryLine ? [...core, `- 义务概况：${summaryLine}`] : core;
  let text = withHint.join('\n');
  if (Buffer.byteLength(text, 'utf8') > VERIFIER_INJECT_LIMIT) text = core.join('\n');
  if (Buffer.byteLength(text, 'utf8') > VERIFIER_INJECT_LIMIT) text = compactCore.join('\n');
  if (Buffer.byteLength(text, 'utf8') > VERIFIER_INJECT_LIMIT) {
    text = [
      `## 本阶段扩展语义判据与完整对照表指针（${phase}）`,
      `- 被审真相：\`${source.file}\``,
      `- 语义判据：共 ${checkIds.length} 项（详见证对照表及 overlay）`,
      `- 完整对照表路径：\`${rel}\``,
      `- 完整对照表 SHA-256：\`sha256:${fullSha}\``,
      '- **必做**：超出注入上限已完整落盘（零删减），先完整读取该文件再裁决。',
    ].join('\n');
  }
  return [text];
}

/**
 * 审查者的知识任务：与作者动笔前取的是同一个加载器，受众换成审查者。
 * 取不到时写明缺口与责任，审查按未验证处理依赖知识的部分。
 */
function reviewerKnowledgeData(ctx) {
  try {
    return { ok: true, ...knowledgeTaskData(ctx.projectRoot, { action: ctx.phase, audience: 'reviewer', feature: ctx.feature }) };
  } catch (e) {
    return {
      ok: false,
      hasAcceptance: false,
      text: ['## 知识任务（取不到）', '', String(e?.message ?? e), '', '依赖知识的判断写未验证，并在结论里点名上面的缺口。'].join('\n'),
    };
  }
}

export default async function preVerifier(ctx) {
  // 正常阶段已由 pre_phase 的 story-view 处理；单独调用时同样先回到正式形态，审查只读正式正文
  if (ctx?.feature && ctx?.projectRoot) {
    const back = ensureMermaid(featureRoot(ctx.projectRoot, ctx.feature));
    if (back.problems.length) throw new Error(`story 回不到正式形态：${back.problems.join('；')}`);
  }
  const phase = ctx?.phase;
  if (!phase || !ctx?.feature || !ctx?.projectRoot) return {};
  const source = SOURCE_OF_TRUTH[phase];
  if (!source) throw new Error(`hooks/shared/pre_verifier.mjs 的 SOURCE_OF_TRUTH 没有阶段「${phase}」——manifest 给哪些阶段登记了 pre_verifier，这张表就按阶段写明被审的知识判断在哪份文件`);
  const { checks, error } = overlayChecks(ctx.projectRoot, phase);
  const checkIds = Object.keys(checks);
  if (error) {
    return {
      promptFragments: [[
        '## 实例扩展知识判据（清单读取失败，须人工确认）',
        '',
        `无法确定本阶段该产出哪些判据结论：${error}。`,
        '',
        '**这不是「本阶段没有扩展判据」**——请打开本阶段的 overlay 自行确认判据清单，',
        `再按 \`${source.file}\` 里的判断逐项审查。`,
      ].join('\n')],
    };
  }

  const knowledgeIds = checkIds.filter(id => id.startsWith(KNOWLEDGE_CHECK_PREFIX));
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, phase);
  const fragments = [];
  let knowledge = null;
  let knowledgeGap = '';
  try {
    knowledge = activeKnowledge(ctx.projectRoot);
  } catch (e) {
    knowledgeGap = e.message;
  }
  const table = !knowledge ? [`**激活知识派生失败**：${knowledgeGap}——原义无从并列，按规约文件逐条读，结论写未验证的部分。`]
    : !knowledge.entries.length ? ['激活清单里没有规约条目。']
      : phase === 'spec' ? decisionTable(ctx.projectRoot, ctx.feature, knowledge, inputs)
        : obligationTable(ctx.projectRoot, ctx.feature, knowledge, inputs);

  const checkLine = allChecksFragment(checks);
  const task = reviewerKnowledgeData(ctx);
  const taskText = task.text;
  const taskOk = task.ok === true;
  const hasAcceptanceInTask = task.hasAcceptance === true;
  if (!knowledgeIds.length) {
    const fullPlain = [checkLine, '', taskText].join('\n');
    return { promptFragments: capInjectedFragment(ctx.projectRoot, ctx.feature, phase, checkIds, checks, source, fullPlain, '本阶段无 knowledge_* 扩展判据') };
  }

  const protocolPath = relDisplay(ctx.projectRoot, path.join(extensionRoot(ctx.projectRoot), 'devops', 'base', 'skills', 'story', 'reference', 'knowledge', 'protocol.md'));
  const body = [
    checkLine,
    '',
    taskText,
    '',
    '## 实例扩展知识判据',
    '',
    `本阶段被审的知识判断在 **\`${source.file}\`**：${source.what}。`,
    '**材料、原知识与仓内事实是审查依据，本阶段产物与这份判断是被审的对象**——下表把每条规约的原条目与当前判断并列，',
    '对着原文判，不拿判断自证。',
    '',
    ...(knowledge ? (taskOk ? [`知识的读写规则见 \`${protocolPath}\`；本阶段相关原件定位与摘要已随上方知识任务送入（按位置打开读取，不在此重复粘贴全文）。`]
      : knowledgeGuide(ctx.projectRoot, knowledge))
      : [`知识没能加载：${knowledgeGap}——依赖知识的检查写未验证，不当作没有知识。`]),
    '',
    ...(knowledge?.constraints?.length
      ? [taskOk
        ? '下表只有主表一行；规约的落法附注同样是要求（按上方知识任务定位打开原文核对）。'
        : '下表只有主表一行；规约的落法附注同样是要求，原文在：'
          + knowledge.constraints.map(c => '`' + relDisplay(ctx.projectRoot,
            path.join(extensionRoot(ctx.projectRoot), c.file)) + '`').join('、')]
      : []),
    '',
    ...table,
    ...acceptanceLayerSection(ctx.projectRoot, phase, inputs),
    '',
    ...(phase === 'plan' ? [
      '埋点原件与本次方案并列（按业务节点与适用结果逐项核实）：', '', ...statPointTable(ctx.projectRoot, ctx.feature, inputs), ''] : []),
    ...(phase === 'spec' ? [
      '埋点核对（对照上方统计点明细与上篇指标知识）：核本单位承担统计点的业务动作、适用结果、本端获知时点、已有覆盖与外部结算边界，是否已在验收与「宿主扩展治理项·埋点」写清。', ''] : []),
    ...(['spec', 'plan'].includes(phase) ? [
      ...(!hasAcceptanceInTask && inputs.acceptance ? (() => {
        const cases = formatAcceptanceEntries(inputs.acceptance);
        return ['验收条目（完整字段）：', ...(cases.length ? cases : ['- （没有验收条目）']), ''];
      })() : []),
      knowledge?.facts.length ? '要用到的已有能力、字段与取值规则，按上面列出的项目事实核。'
        : '激活清单里没有项目事实：取值不对照项目规则核，只核与知识无关的几件事。', ''] : []),
    '**项目知识核对重点**（登记齐不齐、编号在不在册由机械层核过；通用阶段质量与总 verdict 由原生规则裁定）：',
    '',
    '0. **先核本次签发对象和材料，再按可达业务分支打开原件、产物与验证记录**。逐项说明实际结果和出处。材料缺失或过期写清受影响的场景；确实不适用要给触发条件不成立的依据（不得仅凭作者适用摘要或定位摘要下结论；原生已装配的正文不在此重复粘贴）；',
    '1. **核知识判断落到了本阶段产物**，上表是追溯入口：适用的要求在本阶段产物里落地了吗，落点是不是真的做这件事的实体（借挂、夹带点名）；',
    '   判断本身有问题（不适用的依据回查不到事实、豁免缺理由或补偿）时，指出来交设计负责方，不在本阶段改判；',
    '   项目事实登记的能力复用了吗；选中模式的角色由真实的分支、步骤与实体承担吗。',
    '   通用措辞也可以准确，专门措辞也可能错，按内容判。',
    '',
    '**审查方式**：按原生 Verifier 合同逐条裁决并保留原文回查依据；有问题的指出具体条目、位置与依据，无问题的写明核对范围。',
  ].join('\n');

  const mustCnt = inputs.contracts ? obligationsFromContracts(inputs.contracts).filter(o => o.sourceRef).length : 0;
  const summaryHint = `对照表 ${table.length} 行，契约 must ${mustCnt} 条`;
  return { promptFragments: capInjectedFragment(ctx.projectRoot, ctx.feature, phase, checkIds, checks, source, body, summaryHint) };
}
