/**
 * S04 Story 独立审查收件与单图增强复核（纯 schema: 1 `state.json`，两级键 `textKey` / `contentKey`）。
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { atomicWriteJson, canonicalJson, resolveProjectPaths, reviewAnswersSubset, sha256Hex } from './next-driver.mjs';
import { GateError, inspectQuestioningReportReceivability, inspectQuestioningRound, isBlueprintWorkingDraftCurrentForRound, loadStateSafe, nowIso, posix, questioningReceiveCommand, readJsonStrict } from './gates.mjs';
import { canonicalStoryBytes, figureAssetInfo, formalFigures, switchView } from './figures.mjs';
import { chapterSpan, parseDocument, pendingChapters, ZONE_BEGIN, ZONE_END } from './story-doc.mjs';
import { figureReviewTaskV1, storyReviewTaskV1 } from '../../../../hooks/shared/reader-review-task.mjs';
import { loadNative, readBlueprint } from '../../../../hooks/shared/framework-access.mjs';
import { activeKnowledge } from '../../../../hooks/shared/knowledge.mjs';
import { resolveAdoptedMaterials } from './materials.mjs';
import { readJsonOrNull } from '../../../../hooks/shared/paths.mjs';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const BASE_ROOT = path.resolve(HERE, '..', '..', '..', '..');
const STATUS_ZONE = '审查状态';
const yamlCache = new Map();
const fileSha256 = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile() ? sha256Hex(fs.readFileSync(abs)) : null);
const hashLfFile = abs => (fs.existsSync(abs) && fs.statSync(abs).isFile()
  ? sha256Hex(Buffer.from(fs.readFileSync(abs, 'utf-8').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n'), 'utf8')) : null);

function parseYamlForProject(projectRoot, rawText) {
  const pkg = path.join(path.resolve(projectRoot || '.'), 'framework', 'harness', 'package.json');
  if (fs.existsSync(pkg)) {
    let mod = yamlCache.get(pkg);
    if (!mod) {
      mod = createRequire(pkg)('yaml');
      yamlCache.set(pkg, mod);
    }
    return mod.parse(rawText) ?? {};
  }
  return parseYaml(rawText) ?? {};
}

const isPlainObj = v => Boolean(v && typeof v === 'object' && !Array.isArray(v));

function isWhitelistedBlueprintDiff(pathStr, prevVal, currVal, prevBp, currBp) {
  if (pathStr === '$.revision') return Number.isInteger(currVal) && currVal >= 1;
  if (pathStr === '$.supersedes' || pathStr === '$.updated_at') return typeof currVal === 'string' && currVal.trim().length > 0;
  const supM = /^\$\.derived_results\[(\d+)\]\.superseded_by_revision$/.exec(pathStr);
  if (supM) {
    const idx = Number(supM[1]);
    return prevBp?.derived_results?.[idx]?.result_id === currBp?.derived_results?.[idx]?.result_id
      && Number.isInteger(currVal) && currVal >= 1 && currVal <= (currBp?.revision ?? 0);
  }
  const stM = /^\$\.derived_results\[(\d+)\]\.status$/.exec(pathStr);
  if (stM) {
    const idx = Number(stM[1]);
    const prevR = prevBp?.derived_results?.[idx], currR = currBp?.derived_results?.[idx];
    return prevR?.result_id === currR?.result_id && currVal === 'stale'
      && Number.isInteger(currR?.superseded_by_revision) && currR.superseded_by_revision === currBp?.revision;
  }
  return false;
}

function walkBlueprintDiffs(prevVal, currVal, pathStr, out, prevBp, currBp) {
  if (Object.is(prevVal, currVal) || canonicalJson(prevVal) === canonicalJson(currVal)) return;
  if (Array.isArray(prevVal) && Array.isArray(currVal)) {
    if (prevVal.length !== currVal.length) {
      out.push({ path: pathStr, allowed: false, reason: 'array_length_changed' });
      return;
    }
    for (let i = 0; i < prevVal.length; i += 1) {
      walkBlueprintDiffs(prevVal[i], currVal[i], `${pathStr}[${i}]`, out, prevBp, currBp);
    }
    return;
  }
  if (isPlainObj(prevVal) && isPlainObj(currVal)) {
    const keys = [...new Set([...Object.keys(prevVal), ...Object.keys(currVal)])].sort();
    for (const k of keys) {
      walkBlueprintDiffs(prevVal[k], currVal[k], `${pathStr}.${k}`, out, prevBp, currBp);
    }
    return;
  }
  const allowed = currVal !== undefined
    ? isWhitelistedBlueprintDiff(pathStr, prevVal, currVal, prevBp, currBp)
    : false;
  out.push({ path: pathStr, allowed });
}

function compareBlueprintBusinessEquivalence(prevBp, currBp) {
  if (!isPlainObj(prevBp) || !isPlainObj(currBp)) {
    return { equivalent: false, diff_paths: ['$'], reason: '蓝图原件缺失或非合法 YAML 对象' };
  }
  if (!prevBp.blueprint_id || prevBp.blueprint_id !== currBp.blueprint_id || prevBp.component_id !== currBp.component_id) {
    return { equivalent: false, diff_paths: ['$.blueprint_id', '$.component_id'], reason: '蓝图 blueprint_id 或 component_id 不一致' };
  }
  const diffs = [];
  walkBlueprintDiffs(prevBp, currBp, '$', diffs, prevBp, currBp);
  const bad = diffs.filter(d => !d.allowed).map(d => d.path);
  return {
    equivalent: bad.length === 0,
    diff_paths: bad,
    whitelisted_paths: diffs.filter(d => d.allowed).map(d => d.path),
  };
}

function stripReviewStatusZone(text) {
  const re = new RegExp(`(?:\\r?\\n)?<!-- story-build:begin ${STATUS_ZONE}[^\\r\\n]*-->[\\s\\S]*?<!-- story-build:end -->(?:\\r?\\n)?`, 'g');
  return `${String(text ?? '').replace(re, '\n').trimEnd()}\n`;
}

function writeReviewStatusZone(featureRoot, storyText, zoneLines) {
  const contract = readJsonStrict(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'story-chapters.json'), 'story-chapters.json');
  const title = (contract?.chapters ?? []).find(c => String(c.id).includes('delivery') || String(c.title).includes('交付'))?.title || '交付与上线';
  const span = chapterSpan(storyText, title);
  if (!span) return false;
  const block = zoneLines.length ? `${ZONE_BEGIN}${STATUS_ZONE} · 来自 state.json -->\n${zoneLines.join('\n')}\n${ZONE_END}` : '';
  const ch = storyText.slice(span.start, span.end);
  const re = new RegExp(`(?:\\r?\\n)?<!-- story-build:begin ${STATUS_ZONE}[^\\r\\n]*-->[\\s\\S]*?<!-- story-build:end -->(?:\\r?\\n)?`);
  const next = re.test(ch) ? ch.replace(re, block ? `\n${block}\n` : '\n') : (block ? `${ch.trimEnd()}\n\n${block}\n` : null);
  if (next === null) return false;
  fs.writeFileSync(path.join(featureRoot, 'AR', 'story.md'), `${storyText.slice(0, span.start)}${next}${storyText.slice(span.end)}`, 'utf-8');
  return true;
}

function hasNativeHarness(projectRoot) {
  return fs.existsSync(path.join(path.resolve(projectRoot || '.'), 'framework', 'harness', 'package.json'));
}

function loadDesignRead(paths, bpDoc = null) {
  if (!hasNativeHarness(paths.root) || !fs.existsSync(paths.blueprintPath)) return null;
  let parsed = bpDoc;
  if (!parsed) {
    try { parsed = parseYamlForProject(paths.root, fs.readFileSync(paths.blueprintPath, 'utf-8')); } catch { parsed = null; }
  }
  const bpId = String(parsed?.blueprint_id || paths.feature || '').trim();
  if (!bpId) return null;
  try {
    return readBlueprint(paths.root, bpId, 'draft', paths.feature);
  } catch (e) {
    return { status: 'error', issues: [{ code: 'read_blueprint_failed', message: e?.message ?? String(e) }], projection: { status: 'unavailable', issues: [] }, blueprint: parsed };
  }
}

function collectBlueprintGaps(bpDoc) {
  return (bpDoc?.decisions_and_gaps?.gaps ?? []).map((g) => {
    const gid = g?.gap_id || g?.id || g?.title;
    if (!gid) return null;
    return {
      gap_id: gid,
      label: g?.label || g?.title || g?.question || '',
      owner: g?.owner ?? '',
      unlock_condition: g?.unlock_condition ?? '',
      needed_by: g?.needed_by ?? '',
      status: g?.status ?? 'open',
    };
  }).filter(Boolean);
}

export function storyReceiveCommand(paths, taskRel, reportRel = 'reply.md') {
  const repName = path.posix.basename(String(reportRel || 'reply.md'));
  return `${paths.cliCommand} review --receive --feature ${paths.feature} --task ${taskRel} --completion '{"invocation":"<调用标识>","state":"completed"}' --receipt '{"status":"ok","report_path":"${repName}","sha256":"<64位小写hex>","blocker_count":<整数>}' --executor <独立读者或会话标识>`;
}

const CH1_PATH_GUIDANCE = '沿同一条主路径找到用户第一次能看见的变化，再找能确认目标已达到的依据。两者在同一步就写清这个结果。两者相隔时，把人还在等什么以及最后怎么确认放进第一章图和紧邻短句。';
const AUTHORING_FORMULA = '从读者要做的动作写起。用图画出交接和回流，条件及精确值进表，并列项用列表，短句交代理由。把每个长段和长单元格拆回相应的动作，保全例外、否定与权限。沿正式图走一遍，若读者会在交叉处跟错人、条件或去向，按同一关系重排为同 ID SVG。';
const RECEIVE_GUIDANCE = '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。先保留并接收真实结论。只因阅读过程失效且没有实质否决时，说明依据并重做独读。有实质否决先按原件处理。';

const trimStr = v => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim() : '');
const STORY_FAIL_ATTRIBUTION = '归责与修订去向：若属设计事实、业务边界、写操作四态或未决 gap 错漏，回 blueprint/component-blueprint.yaml 由设计负责方修订并重走质询准入；若属正文表达、章节组织、图表说明或遗漏呈现，直接在 AR/story.md 修订后运行 project 与 check。';
const FIGURE_FAIL_ATTRIBUTION = fid => `归责与修订去向：若属视觉布局、遮挡或标注问题，直接修订 AR/figures/${fid}.svg；若属业务关系或图义错误，回 AR/story.md 修订正式 Mermaid 并重新 project。`;

export function summarizeAuthoringInputs(paths, state, bpDoc = null, designRead = null) {
  let bp = designRead?.blueprint ?? bpDoc;
  if (!bp && fs.existsSync(paths.blueprintPath)) {
    try { bp = parseYamlForProject(paths.root, fs.readFileSync(paths.blueprintPath, 'utf-8')); } catch { bp = null; }
  }
  const resolvedRead = designRead ?? loadDesignRead(paths, bp);
  if (resolvedRead?.blueprint) bp = resolvedRead.blueprint;
  const storyText = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath, 'utf-8') : '';
  const canonicalText = storyText ? String(canonicalStoryBytes(paths.featureRoot).text ?? storyText) : '';
  const {
    adoptedMaterials, inventoryMaterials, adoptedPrototypes, availablePrototypes, adopted_gaps: adoptedGaps = [],
  } = resolveAdoptedMaterials(paths.root, paths.feature, { designRead: resolvedRead, storyText: canonicalText || storyText });
  const uxPrototypes = [...adoptedPrototypes, ...availablePrototypes];
  const figureSources = canonicalText
    ? formalFigures(canonicalText).filter(f => f.id).map(f => `${paths.featureRel}/AR/story-src/figures/${f.id}.mmd`)
      .filter(rel => fs.existsSync(path.join(paths.root, ...rel.split('/'))))
    : [];
  const blueprintGraphs = Array.isArray(bp?.generated_graphs)
    ? bp.generated_graphs.map(g => ({ graph_id: g?.graph_id, path: g?.path || g?.artifact_path || null })).filter(g => g.graph_id)
    : [];
  const graphIds = blueprintGraphs.map(g => g.graph_id);
  const answers = reviewAnswersSubset(state);
  const answersLocator = `${paths.featureRel}/AR/story-src/state.json#answers`;
  const gaps = collectBlueprintGaps(bp);
  const pendingCh = storyText ? pendingChapters(storyText) : [];
  const docRefreshLocator = `${paths.featureRel}/AR/story-src/doc-refresh.md`;
  const hasDocRefresh = fs.existsSync(path.join(paths.root, ...docRefreshLocator.split('/')));
  const blueprintLocator = `${paths.featureRel}/blueprint/component-blueprint.yaml`;
  const projectionLocator = `${paths.featureRel}/blueprint/component-blueprint.review.md`;
  const hasProjection = fs.existsSync(paths.reviewProjectionPath);
  const chaptersContractLocator = `${paths.extensionDir}/devops/base/skills/story/contracts/story-chapters.json`;
  const contractDoc = readJsonOrNull(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'story-chapters.json'));

  const dv = bp?.design_views;
  const views = Array.isArray(dv)
    ? dv.filter(isPlainObj).map((v, idx) => ({ view_id: trimStr(v.view_id) || String(idx), ...v }))
    : (isPlainObj(dv) ? Object.entries(dv).filter(([, v]) => isPlainObj(v)).map(([k, v]) => ({ view_id: trimStr(v.view_id) || k, ...v })) : []);
  const rtView = views.find(v => v.view_id === 'runtime');

  const opRefs = [];
  const ch7Locators = [];
  const pushOpLocators = (list, owner, locPath) => {
    if (!Array.isArray(list)) return;
    for (const [idx, op] of list.entries()) {
      if (!isPlainObj(op) || !op.operation_id) continue;
      const opId = String(op.operation_id);
      const opAnchor = `${blueprintLocator}#${locPath}[${idx}]`;
      opRefs.push(`${opId}@${owner}(${opAnchor})`);
      const auth = typeof op.authority_ref === 'string' && trimStr(op.authority_ref) ? `，authority_ref=${trimStr(op.authority_ref)}` : '';
      ch7Locators.push(`${opId}（owner=${owner}，位置=${opAnchor}${auth}）`);
    }
  };
  for (const [i, c] of (Array.isArray(bp?.contracts) ? bp.contracts : []).entries()) {
    if (c?.operation_outcomes !== undefined) pushOpLocators(c.operation_outcomes, `contract:${c?.contract_id || i}`, `contracts[${i}].operation_outcomes`);
  }
  for (const [i, f] of (Array.isArray(rtView?.runtime_data_flows) ? rtView.runtime_data_flows : []).entries()) {
    for (const [j, m] of (Array.isArray(f?.mutations) ? f.mutations : []).entries()) {
      if (m?.operation_outcomes !== undefined) {
        pushOpLocators(m.operation_outcomes, `view:runtime/flow:${f?.flow_id || i}#${m?.mutation_id || j}`, `design_views[runtime].runtime_data_flows[${i}].mutations[${j}].operation_outcomes`);
      }
    }
    if (isPlainObj(f?.failure_recovery) && Object.keys(f.failure_recovery).length) {
      ch7Locators.push(`流恢复（flow=${String(f?.flow_id || i)}，位置=${blueprintLocator}#design_views[runtime].runtime_data_flows[${i}].failure_recovery）`);
    }
  }
  for (const [i, d] of (Array.isArray(bp?.decisions_and_gaps?.decisions) ? bp.decisions_and_gaps.decisions : []).entries()) {
    if (d?.operation_outcomes !== undefined) pushOpLocators(d.operation_outcomes, `decision:${d?.decision_id || i}`, `decisions_and_gaps.decisions[${i}].operation_outcomes`);
  }

  const rs = isPlainObj(bp?.review_summary) ? bp.review_summary : {};
  const hasProblem = typeof rs.problem === 'string' ? Boolean(trimStr(rs.problem)) : Boolean(rs.problem);
  const hasGoals = Array.isArray(rs.goals) && rs.goals.length > 0;
  const hasGoalObjects = hasGoals && rs.goals.some(isPlainObj);
  const hasInScope = Array.isArray(rs.in_scope) ? rs.in_scope.length > 0 : Boolean(rs.in_scope);
  const ch1ViewLocs = [], ch1FlowLocs = [], ch1AcLocs = [];
  for (const v of views) {
    const vid = trimStr(v.view_id);
    for (const [ni, n] of (Array.isArray(v.nodes) ? v.nodes : []).entries()) {
      const nid = trimStr(n?.node_id);
      if (vid && nid && (vid === 'scenarios' || vid === 'runtime')) {
        ch1ViewLocs.push(`view:${vid}/node:${nid}(${blueprintLocator}#design_views[${vid}].nodes[${ni}])`);
      }
      for (const bucket of ['criteria', 'boundaries', 'performance']) {
        for (const [ai, item] of (Array.isArray(n?.acceptance?.[bucket]) ? n.acceptance[bucket] : []).entries()) {
          const aid = trimStr(item?.id);
          if (aid) ch1AcLocs.push(`${aid}(${blueprintLocator}#design_views[${vid}].nodes[${ni}].acceptance.${bucket}[${ai}])`);
        }
      }
    }
    for (const [fi, f] of (Array.isArray(v.runtime_data_flows) ? v.runtime_data_flows : []).entries()) {
      const fid = trimStr(f?.flow_id);
      if (fid) ch1FlowLocs.push(`view:${vid || 'runtime'}/flow:${fid}(${blueprintLocator}#design_views[${vid || 'runtime'}].runtime_data_flows[${fi}])`);
    }
  }
  const ch1Locators = [
    ...(hasProblem ? [`问题定位：${blueprintLocator}#review_summary.problem`] : []),
    ...(hasGoals ? [`目标定位：${blueprintLocator}#review_summary.goals${hasGoalObjects ? '[].statement' : ''}`] : []),
    ...(hasInScope ? [`本期范围定位：${blueprintLocator}#review_summary.in_scope`] : []),
    ...(ch1ViewLocs.length ? [`主路径视图定位：${[...new Set(ch1ViewLocs)].join('、')}`] : []),
    ...(ch1FlowLocs.length ? [`运行流定位：${[...new Set(ch1FlowLocs)].join('、')}`] : []),
    ...(opRefs.length ? [`写操作挂载定位（沿运行流与验收自行核对最早反馈与终态，不从结果数组顺序推断）：${opRefs.join('、')}`] : []),
    ...(ch1AcLocs.length ? [`验收编号定位：${[...new Set(ch1AcLocs)].join('、')}`] : []),
  ];

  const chapterGuidance = (contractDoc?.chapters ?? []).map((ch, idx) => {
    const relation = String(ch?.starter?.relation || ch?.guide || '').trim();
    const canonicalLocators = ch.id === '01-background' ? ch1Locators : (ch.id === '07-exceptions' ? ch7Locators : []);
    return {
      id: ch.id,
      title: ch.title,
      relation,
      questions: Array.isArray(ch?.questions) ? ch.questions : [],
      question_locator: `${chaptersContractLocator}#chapters[${idx}].questions`,
      ...(ch.id === '01-background' ? { guidance: CH1_PATH_GUIDANCE } : {}),
      canonical_locators: canonicalLocators,
    };
  });
  const projectionLine = hasProjection
    ? `设计真源与投影定位：${blueprintLocator}（同版评审投影：${projectionLocator}）`
    : `设计真源定位：${blueprintLocator}（评审投影尚未生成，直接查 canonical YAML）`;
  const chapterNavLines = chapterGuidance.map(ch => (ch.canonical_locators.length
    ? `分章导航（${ch.id} ${ch.title}）：${ch.relation}｜${ch.canonical_locators.join('；')}`
    : `分章导航（${ch.id} ${ch.title}）：${ch.relation}`));
  const cardLines = [
    `成文口诀：${AUTHORING_FORMULA}`,
    `首章路径指引：${CH1_PATH_GUIDANCE}`,
    `十章读者问题定位：${chaptersContractLocator}#chapters[].questions`,
    projectionLine,
    ...chapterNavLines,
    ...(adoptedGaps.length
      ? [`来源缺口（先回责任位置修复，不得视作无材料）：${adoptedGaps.map(g => `${g.reason}（责任=${g.return_to || 'story'}）`).join('；')}`]
      : [`采用材料：${adoptedMaterials.length ? adoptedMaterials.map(m => `${m.id}@v${m.version}（${m.draftPath || m.readingPath || m.sourcePath}）`).join('；') : '（本单明确无适用材料）'}`]),
    ...(hasDocRefresh ? [`已签会议与更新记录：${docRefreshLocator}`] : []),
    ...(inventoryMaterials.length ? [`未采用库存（按需回查）：${inventoryMaterials.map(m => `${m.id}@v${m.version}`).join('、')}`] : []),
    `已采用原型图（设计/正文已用）：${adoptedPrototypes.length ? adoptedPrototypes.map(u => `${u.path}${u.imageOnly ? '（仅取图，未采用文档正文）' : ''}${u.caption ? `（${u.caption}）` : ''}`).join('、') : '无'}`,
    ...(availablePrototypes.length ? [`可用原型库存（未采用，按需选用）：${availablePrototypes.map(u => `${u.path}${u.caption ? `（${u.caption}）` : ''}`).join('、')}`] : []),
    `蓝图关系图定位：${blueprintGraphs.length ? blueprintGraphs.map(g => `${g.graph_id}${g.path ? `（${g.path}）` : ''}`).join('、') : '无'}`,
    `当前稿已有正式图：${figureSources.length ? figureSources.join('、') : '无（尚未写入正式 Mermaid 并同步 .mmd）'}`,
    `有效人答定位：${answersLocator}（共 ${answers.length} 条${answers.length ? `：${answers.map(a => a.id).join('、')}` : ''}）`,
    `蓝图未决 gap（${blueprintLocator}#decisions_and_gaps.gaps）：${gaps.length ? gaps.map((g, i) => `${g.gap_id}[owner=${g.owner || '待定'}](${blueprintLocator}#decisions_and_gaps.gaps[${i}])`).join('；') : '无'}`,
    ...(pendingCh.length ? [`待写章节：${pendingCh.join('、')}`] : []),
  ];
  return {
    author_guidance: {
      ch1_first_feedback: CH1_PATH_GUIDANCE,
      authoring_formula: AUTHORING_FORMULA,
    },
    shared_locators: {
      blueprint: blueprintLocator,
      review_projection: hasProjection ? projectionLocator : null,
      chapters_contract: chaptersContractLocator,
      answers: answersLocator,
      doc_refresh: hasDocRefresh ? docRefreshLocator : null,
      graphs: blueprintGraphs,
      figure_sources: figureSources,
      adopted_materials: adoptedMaterials.map(m => ({ id: m.id, version: m.version, path: m.draftPath || m.readingPath || m.sourcePath })),
    },
    ...(adoptedGaps.length ? { adopted_gaps: adoptedGaps } : {}),
    adoptedMaterials, inventoryMaterials, adoptedPrototypes, availablePrototypes, uxPrototypes,
    blueprintGraphs, figureSources, graphIds, answersLocator, answerIds: answers.map(a => a.id),
    gaps, pendingChapters: pendingCh, chapterGuidance, cardLines,
  };
}

export function computeReviewIdentity(projectRoot, feature, { preloaded = null } = {}) {
  const paths = resolveProjectPaths(projectRoot, feature);
  if (!fs.existsSync(paths.storyPath)) throw new GateError(`找不到 ${paths.featureRel}/AR/story.md：请先运行 story-cli project 生成并写全正文`);
  const can = preloaded?.can ?? canonicalStoryBytes(paths.featureRoot);
  const canonicalText = String(can.text ?? fs.readFileSync(paths.storyPath, 'utf-8')).replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
  const storySha = preloaded?.curStorySha ?? sha256Hex(Buffer.from(canonicalText, 'utf8'));
  const st = preloaded?.state ?? loadStateSafe(projectRoot, feature, paths.featureRoot);
  if (!fs.existsSync(paths.blueprintPath) || !fs.existsSync(paths.reviewProjectionPath)) {
    throw new GateError(`找不到已准入蓝图或评审投影（${paths.featureRel}/blueprint/）：须先在 S3 准入蓝图`);
  }
  const bpBytes = preloaded?.bpBytes ?? fs.readFileSync(paths.blueprintPath);
  const bpSha = preloaded?.bpSha ?? `sha256:${sha256Hex(bpBytes)}`;
  const projSha = preloaded?.projSha ?? sha256Hex(fs.readFileSync(paths.reviewProjectionPath));
  let bpDoc = preloaded?.bpDoc ?? null;
  if (!bpDoc) {
    try { bpDoc = parseYamlForProject(paths.root, bpBytes.toString('utf8')); } catch {}
  }
  const admCheck = preloaded?.admission ?? isAdmittedBlueprintCurrentOrEquivalent(paths, st, bpSha, projSha, bpDoc, preloaded?.designRead ?? null);
  if (!admCheck.admitted) {
    throw new GateError(admCheck.reason || '蓝图尚未通过当前版准入（请先完成 S3 review --admit 并刷新投影）');
  }
  if (!bpDoc && admCheck.parsedBp) bpDoc = admCheck.parsedBp;
  const designRead = admCheck.designRead ?? loadDesignRead(paths, bpDoc);
  if (!bpDoc && designRead?.blueprint) bpDoc = designRead.blueprint;
  const rows = [], addRow = (role, rel, sha) => { if (rel && sha) rows.push([role, posix(rel), sha]); };
  addRow('story', `${paths.featureRel}/AR/story.md`, sha256Hex(Buffer.from(stripReviewStatusZone(canonicalText), 'utf8')));
  addRow('blueprint', `${paths.featureRel}/blueprint/component-blueprint.yaml`, sha256Hex(bpBytes));
  addRow('blueprint_review', `${paths.featureRel}/blueprint/component-blueprint.review.md`, hashLfFile(paths.reviewProjectionPath));
  addRow('contract', 'devops/base/skills/story/contracts/story-chapters.json', hashLfFile(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'story-chapters.json')));
  addRow('rules', 'devops/base/rules/story-reader-rules.yaml', hashLfFile(path.join(BASE_ROOT, 'rules', 'story-reader-rules.yaml')));

  // 只把已采用材料、已用原型图、冲突核源、工程/契约来源纳入身份键；纯库存新增与未采用换版不使审查失鲜
  const {
    adoptedMaterials, inventoryMaterials, adoptedPrototypes, availablePrototypes,
    conflictFiles, meetings, manifestDigest,
  } = resolveAdoptedMaterials(paths.root, paths.feature, { designRead, storyText: canonicalText });
  for (const m of adoptedMaterials) {
    addRow('material_source', m.sourcePath, m.sourceSha);
    if (m.readingPath) addRow('material_reading', m.readingPath, m.readingSha || fileSha256(path.join(paths.root, ...posix(m.readingPath).split('/'))));
    if (m.draftPath) addRow('material_draft', m.draftPath, hashLfFile(path.join(paths.root, ...posix(m.draftPath).split('/'))));
    if (m.kind === 'meeting' && m.evidencePath) {
      addRow('meeting_evidence', m.evidencePath, m.evidenceSha || fileSha256(path.join(paths.root, ...posix(m.evidencePath).split('/'))));
    }
  }
  let seenDocRefresh = false;
  for (const mt of meetings) {
    if (Array.isArray(mt.adoptedCorrections)) {
      addRow('meeting_corrections', `${mt.evidencePath || mt.rawPath || mt.originalPath}#adopted_corrections`, sha256Hex(canonicalJson(mt.adoptedCorrections)));
    }
    if (mt.refreshPath) {
      seenDocRefresh = true;
      addRow('meeting_refresh', mt.refreshPath, hashLfFile(path.join(paths.root, ...posix(mt.refreshPath).split('/'))));
    }
  }
  const docRefreshAbs = path.join(paths.featureRoot, 'AR', 'story-src', 'doc-refresh.md');
  if (!seenDocRefresh && fs.existsSync(docRefreshAbs)) {
    addRow('meeting_refresh', `${paths.featureRel}/AR/story-src/doc-refresh.md`, hashLfFile(docRefreshAbs));
  }
  for (const p of adoptedPrototypes) addRow('adopted_prototype', p.path, p.sha256);
  for (const cf of conflictFiles) {
    if (cf?.path && cf?.sha256) addRow('conflict_source', cf.path, String(cf.sha256).replace(/^sha256:/, ''));
  }
  for (const pf of designRead?.source_index?.projectFiles ?? []) {
    if (pf?.path && pf?.sha256) addRow(pf.role || 'project_file', pf.path, String(pf.sha256).replace(/^sha256:/, ''));
  }
  for (const af of designRead?.source_index?.authorityFiles ?? []) {
    if (af?.path && af?.sha256) addRow('authority_file', af.path, String(af.sha256).replace(/^sha256:/, ''));
  }
  const answers = reviewAnswersSubset(st);
  const answersSha = answers.length ? sha256Hex(canonicalJson(answers.map(a => ({ id: a.id, basis: a.basis, choice: a.choice, reply: a.reply })))) : null;
  if (answersSha) addRow('answers', `${paths.featureRel}/AR/story-src/state.json#answers`, answersSha);
  const bizManifest = path.join(paths.root, ...paths.extensionDir.split('/'), 'devops', 'knowledge', 'manifest.yaml');
  if (fs.existsSync(bizManifest)) {
    addRow('knowledge_manifest', 'devops/knowledge/manifest.yaml', hashLfFile(bizManifest));
    const k = activeKnowledge(paths.root);
    for (const e of [...k.facts, ...k.constraints, ...k.patterns]) {
      const rf = posix(e.file ?? ''), rel = rf.startsWith('devops/') ? rf : `devops/${rf}`;
      if (rf) addRow('knowledge', rel, hashLfFile(path.join(paths.root, ...paths.extensionDir.split('/'), ...rel.split('/'))));
    }
  }
  rows.sort((a, b) => (a[0] !== b[0] ? (a[0] < b[0] ? -1 : 1) : (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0)));
  const textKey = sha256Hex(canonicalJson(rows)), figs = formalFigures(canonicalText), figureAssets = {};
  const businessBasisKey = sha256Hex(canonicalJson(rows.filter(([role]) => role !== 'blueprint' && role !== 'blueprint_review')));
  for (const f of figs) {
    if (!f.id) continue;
    const info = figureAssetInfo(paths.featureRoot, f.id);
    figureAssets[f.id] = {
      ...info, line: f.line, diagramLines: f.source.split(/\r?\n/),
      single_key: sha256Hex(canonicalJson([textKey, f.id, info.tree_sha256 || 'missing'])),
      check: info.present ? { ok: info.ok, issues: info.problems } : { ok: false, issues: [`缺少必做图资产 AR/figures/${f.id}.svg`] },
    };
  }
  return {
    paths, state: st, canonicalText, storySha, blueprintDoc: bpDoc, designRead,
    blueprintRev: bpDoc?.revision ?? st.blueprint?.revision ?? 1, blueprintSha: bpSha, projectionSha: projSha,
    materialsDigest: manifestDigest, answersSha,
    textKey, contentKey: textKey, businessBasisKey, figs, figureAssets,
    materials: adoptedMaterials, inventoryMaterials, adoptedPrototypes, availablePrototypes, meetings,
    openDecisions: collectBlueprintGaps(bpDoc),
    answers: answers.map(a => ({ id: a.id, basis16: String(a.basis).slice(0, 16) })),
  };
}

function nextRoundPaths(projectRoot, baseDirRel) {
  const baseAbs = path.join(projectRoot, ...baseDirRel.split('/'));
  if (!fs.existsSync(path.join(baseAbs, 'task.md'))) {
    fs.mkdirSync(baseAbs, { recursive: true });
    return { roundId: 1, taskRel: `${baseDirRel}/task.md`, reportRel: `${baseDirRel}/reply.md` };
  }
  let idx = 2;
  while (fs.existsSync(path.join(baseAbs, `r${idx}`, 'task.md'))) idx += 1;
  fs.mkdirSync(path.join(baseAbs, `r${idx}`), { recursive: true });
  return { roundId: idx, taskRel: `${baseDirRel}/r${idx}/task.md`, reportRel: `${baseDirRel}/r${idx}/reply.md` };
}

const selectReviewGroup = (reviews, kind, figureId = null) => (Array.isArray(reviews) ? reviews : []).filter(
  r => (kind === 'figure_review' ? (r?.kind === 'figure_review' || r?.kind === 'figure') : r?.kind === kind)
    && (!figureId || r.figure_id === figureId)
    && r.disposition !== 'withdrawn',
);
const latestActivePending = group => [...group].reverse().find(r => !r.received && !r.superseded && !r.invalidated) ?? null;

function evaluateFigureReviewRound(
  projectRoot,
  reviews,
  { figureId, assetTreeSha = null, sourceSha = null, effectiveTextKey = null, singleKey = null } = {},
) {
  const group = selectReviewGroup(reviews, 'figure_review', figureId);
  const matchesKey = (r) => Boolean(
    assetTreeSha
    && (r.asset_sha256 ?? r.figure_sha256) === assetTreeSha
    && (!r.source_sha256 || !sourceSha || r.source_sha256 === sourceSha)
    && (!singleKey || r.contentKey === singleKey)
    && (!effectiveTextKey || r.textKey === effectiveTextKey),
  );
  const activePending = latestActivePending(group);
  if (activePending) {
    return { state: matchesKey(activePending) ? 'pending' : 'stale-pending', round: activePending, sameAsset: matchesKey(activePending) };
  }
  const matched = [...group].reverse().find(r => r.received && !r.invalidated && !r.superseded && matchesKey(r)) ?? null;
  if (matched) {
    const taskPath = matched.task ? path.join(projectRoot, ...String(matched.task).split('/')) : null;
    if (matched.task_sha256 && (!taskPath || !fs.existsSync(taskPath) || fileSha256(taskPath) !== matched.task_sha256)) {
      return { state: 'task-tampered', round: matched };
    }
    const repPath = matched.report ? path.join(projectRoot, ...String(matched.report).split('/')) : null;
    if (!repPath || !fs.existsSync(repPath) || fileSha256(repPath) !== matched.received.report_sha256) {
      return { state: 'report-tampered', round: matched };
    }
    if (matched.received.conclusion !== 'pass' || (matched.received.blocker_count ?? 0) > 0) {
      return { state: 'failed', round: matched };
    }
    if (!['rendered_view', 'source_only'].includes(matched.received.visual_verification)) {
      return { state: 'incomplete', round: matched };
    }
    return { state: 'ready', round: matched, visual_verification: matched.received.visual_verification };
  }
  if (group.length > 0) return { state: 'stale', round: group.at(-1) };
  return { state: 'no-request', round: null };
}

function extractReportFailureSummary(projectRoot, round) {
  const repRel = round?.report;
  const repAbs = repRel ? path.join(projectRoot, ...String(repRel).split('/')) : null;
  if (!repAbs || !fs.existsSync(repAbs) || !fs.statSync(repAbs).isFile()) {
    return { blockers: [], excerpt: '' };
  }
  const text = fs.readFileSync(repAbs, 'utf-8').replace(/^\uFEFF/, '');
  const lines = text.split(/\r?\n/);
  let bodyStart = 0;
  for (let i = 0; i < Math.min(30, lines.length); i += 1) {
    const t = lines[i].trim().replace(/^[-*]\s+/, '').replace(/\*\*/g, '');
    if (/^(?:content_key|figure_id|conclusion|enhance_figures|visual_verification|viewed_artifact)\s*:/.test(t)) {
      bodyStart = i + 1;
    }
  }
  const contentLines = lines.slice(bodyStart).map(l => l.trim()).filter(l => l && !/^```/.test(l));
  const bullets = contentLines.filter(l => /^[-*]\s+/.test(l) || /^\d+\.\s+/.test(l) || /blocker|major|阻断|缺|未|误|错|回|改/i.test(l));
  const picked = (bullets.length ? bullets : contentLines).filter(l => !/^#{1,6}\s+/.test(l));
  const blockers = (picked.length ? picked : contentLines).slice(0, 6).map(l => l.replace(/^[-*]\s+/, ''));
  const excerpt = contentLines.slice(0, 10).join(' | ').slice(0, 400);
  return { blockers, excerpt };
}

function buildFailedReviewSummary(projectRoot, round, { figureId = null, historical = false } = {}) {
  const info = extractReportFailureSummary(projectRoot, round);
  return {
    task: round.task,
    report: round.report,
    round_id: round.round_id,
    ...(historical ? { contentKey: round.contentKey } : {}),
    conclusion: round.received?.conclusion ?? 'fail',
    blocker_count: round.received?.blocker_count ?? 0,
    historical,
    blockers: info.blockers,
    report_excerpt: info.excerpt,
    attribution: figureId ? FIGURE_FAIL_ATTRIBUTION(figureId) : STORY_FAIL_ATTRIBUTION,
  };
}

const latestReceivedFigureFail = (reviews, id) => {
  const latestFigRec = [...selectReviewGroup(reviews, 'figure_review', id)].reverse().find(x => x.received && !x.invalidated && !x.superseded) ?? null;
  return latestFigRec && (latestFigRec.received.conclusion !== 'pass' || (latestFigRec.received.blocker_count ?? 0) > 0) ? latestFigRec : null;
};

const isNonWithdrawablePendingReport = (rep) => {
  const conc = rep?.exists && rep?.header?.conclusion ? rep.header.conclusion : null;
  return Boolean(
    rep?.status === 'invalid_viewed_artifact'
    || rep?.status === 'missing_signed_figure_ids'
    || conc === 'fail'
    || (conc === 'pass' && rep?.status !== 'task_tampered_with_report'),
  );
};

function formatFigureReviewEligibility(paths, id, ev, effTextKey, reviews = []) {
  const r = ev.round;
  if (ev.state === 'ready') {
    return {
      state: 'ready', reason: '', visual_verification: ev.visual_verification, reviewed: true,
      visual_benefit_pending: ev.visual_verification === 'source_only',
      ...(r?.received?.viewed_artifact ? { viewed_artifact: r.received.viewed_artifact } : {}),
      ...(r?.report ? { report: r.report } : {}),
    };
  }
  const priorFail = ev.state !== 'failed' ? latestReceivedFigureFail(reviews, id) : null;
  if (ev.state === 'pending' || ev.state === 'stale-pending') {
    const rep = inspectStoryReportReceivability(paths, r, { isFig: true });
    const isStale = ev.state === 'stale-pending';
    const pendingConclusion = rep.exists && rep.header?.conclusion ? rep.header.conclusion : null;
    if (rep.receivable) {
      const cmd = storyReceiveCommand(paths, r.task, r.report);
      return {
        state: isStale ? 'stale' : 'pending-receive', report_present: true, report_receivable: true, report_status: rep.status,
        ...(pendingConclusion ? { pending_conclusion: pendingConclusion } : {}),
        ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}),
        task: r.task, report: r.report, receive_command: cmd,
        reason: isStale
          ? `图 ${id} 存在已可收件的旧复核终稿 ${r.report}（conclusion=${rep.header.conclusion}），须先执行 \`${cmd}\` 收件后再核当前资产`
          : `图 ${id} 独立复核终稿 ${r.report} 已可收件（conclusion=${rep.header.conclusion}），请执行 \`${cmd}\``,
      };
    }
    const nonWithdrawable = isNonWithdrawablePendingReport(rep);
    return {
      state: isStale ? 'stale' : 'no-report', report_present: rep.exists, report_receivable: false, report_status: rep.status,
      ...(pendingConclusion ? { pending_conclusion: pendingConclusion } : {}),
      ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}),
      task: r.task, report: r.report,
      ...(rep.exists && rep.reason ? { report_note: rep.reason } : {}),
      reason: isStale
        ? (nonWithdrawable
          ? `图 ${id} 存在不可撤回的未收旧报告 ${r.report}（conclusion=${pendingConclusion ?? '未知'}，状态=${rep.status}：${rep.reason}），保原报告与原调用，不可用 --new 跳过或借新图签字`
          : `图 ${id} 存在未收旧复核任务 ${r.task}（报告状态=${rep.status}），须先核实原调用并处置（收件或 \`--new\` 有据替代）后再核当前资产`)
        : `图 ${id} 已派单 ${r.task}（报告状态=${rep.status}${rep.exists && rep.reason ? `：${rep.reason}` : ''}）${nonWithdrawable ? '，保原报告与缺证原因，不可借 --new 撤回' : '，待独立读者完成后 `story-cli review --receive`'}`,
    };
  }
  if (ev.state === 'task-tampered') return { state: 'invalid', ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}), reason: `图 ${id} 的独立复核任务原件 ${r?.task} 缺失或被修改（恢复原件或重跑 \`story-cli review --prepare --figure ${id} --creator <制作者>\`）` };
  if (ev.state === 'report-tampered') return { state: 'invalid', ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}), reason: `图 ${id} 的独立报告 ${r?.report} 缺失或被修改` };
  if (ev.state === 'failed') return { state: 'failed', report: r?.report ?? null, reason: `图 ${id} 独立审查判 ${r?.received?.conclusion}（见 ${r?.report}；${FIGURE_FAIL_ATTRIBUTION(id)}）` };
  if (ev.state === 'incomplete') return { state: 'incomplete', ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}), reason: `图 ${id} 报告缺少 visual_verification（rendered_view|source_only）` };
  if (ev.state === 'stale') {
    return {
      state: 'stale',
      ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}),
      reason: `图 ${id} 的正文、图源 .mmd、SVG 或本地引用已变化（当前 textKey=${String(effTextKey || '').slice(0, 12)}${priorFail ? `；存在未闭环旧否决报告 ${priorFail.report}` : ''}）：重跑 \`story-cli review --prepare --figure ${id} --creator <制作者或会话引用>\``,
    };
  }
  return { state: 'no-request', ...(priorFail ? { unresolved_failed_report: priorFail.report } : {}), reason: `图 ${id} 已有增强 SVG，尚未派单独立复核：请执行 \`story-cli review --prepare --figure ${id} --creator <制作者或会话引用>\`` };
}

export function inspectFigureViewEligibility(projectRoot, feature) {
  try {
    const id = computeReviewIdentity(projectRoot, feature);
    const qual = checkStoryReview(projectRoot, feature, id);
    const reviews = Array.isArray(id.state?.reviews) ? id.state.reviews : [];
    const figures = {};
    const allIds = new Set([...Object.keys(qual.figureAssets ?? {}), ...(qual.enhance_figures ?? [])]);
    for (const fid of allIds) {
      const idAsset = id.figureAssets?.[fid] ?? null;
      const qualAsset = qual.figureAssets?.[fid] ?? null;
      const ev = evaluateFigureReviewRound(id.paths.root, reviews, {
        figureId: fid,
        assetTreeSha: qualAsset?.present ? qualAsset.tree_sha256 : null,
        sourceSha: idAsset?.inputs?.source?.sha256 ?? null,
        effectiveTextKey: qual.textKey,
        singleKey: qualAsset?.present ? qualAsset.single_key : null,
      });
      figures[fid] = formatFigureReviewEligibility(id.paths, fid, ev, qual.textKey, reviews);
    }
    return {
      available: true,
      story_review_status: qual.status,
      deliverable: qual.deliverable,
      textKey: qual.textKey,
      enhance_figures: qual.enhance_figures ?? [],
      figures,
      problems: qual.problems ?? [],
    };
  } catch (e) {
    return {
      available: false,
      story_review_status: 'unconfirmed',
      deliverable: false,
      textKey: null,
      enhance_figures: [],
      figures: {},
      reason: String(e?.message ?? e),
    };
  }
}

function preserveFigureRoundSnapshot(paths, roundDirRel, figureId, asset, pngCandidateRel = null) {
  const snapRel = `${roundDirRel}/snapshot`;
  const snapAbs = path.join(paths.root, ...snapRel.split('/'));
  const copyRel = (srcAbs, relUnderFeature) => {
    const clean = posix(relUnderFeature).replace(/^\.\//, '');
    if (!clean || path.isAbsolute(clean) || clean.split('/').includes('..')) {
      throw new GateError(`单图快照保存失败：非法相对路径 ${relUnderFeature}`);
    }
    if (!fs.existsSync(srcAbs) || !fs.statSync(srcAbs).isFile()) {
      throw new GateError(`单图快照保存失败：缺少源文件 ${clean}`);
    }
    const dstAbs = path.join(snapAbs, ...clean.split('/'));
    fs.mkdirSync(path.dirname(dstAbs), { recursive: true });
    fs.copyFileSync(srcAbs, dstAbs);
    return `${snapRel}/${clean}`;
  };
  const svgSnap = copyRel(path.join(paths.featureRoot, 'AR', 'figures', `${figureId}.svg`), `AR/figures/${figureId}.svg`);
  const sourceSnap = asset.inputs?.source?.path
    ? copyRel(path.join(paths.featureRoot, ...posix(asset.inputs.source.path).split('/')), asset.inputs.source.path)
    : null;
  const depSnaps = (asset.deps ?? []).map(d => ({
    path: copyRel(path.join(paths.featureRoot, ...posix(d.path).split('/')), d.path),
    orig_path: posix(d.path),
    sha256: d.sha256,
  }));
  let pngFields = {};
  if (pngCandidateRel) {
    const pngAbs = path.join(paths.root, ...posix(pngCandidateRel).split('/'));
    const relFromFeat = posix(path.relative(paths.featureRoot, pngAbs));
    const pngTargetRel = !relFromFeat.startsWith('..') && !path.isAbsolute(relFromFeat)
      ? relFromFeat
      : `AR/figures/${path.posix.basename(pngCandidateRel)}`;
    const pngSnap = copyRel(pngAbs, pngTargetRel);
    const metaAbs = path.join(paths.srcDir, 'figures', `${figureId}.render.json`);
    const metaSnap = fs.existsSync(metaAbs) ? copyRel(metaAbs, `AR/story-src/figures/${figureId}.render.json`) : null;
    pngFields = {
      png: pngSnap,
      png_sha256: fileSha256(pngAbs),
      ...(metaSnap ? { render_meta: metaSnap } : {}),
    };
  }
  return {
    dir: snapRel,
    svg: svgSnap,
    svg_sha256: asset.svg_sha256,
    ...(sourceSnap ? { source: sourceSnap, source_sha256: asset.inputs?.source?.sha256 ?? null } : {}),
    deps: depSnaps,
    ...pngFields,
  };
}

export function prepareStoryReview(projectRoot, feature, {
  reader = 'task', figureId = null, forceNew = false, mode = null, creator = null, taskPath = null, completion = null, reason = '',
} = {}) {
  const id = computeReviewIdentity(projectRoot, feature), st = id.state;
  st.reviews = Array.isArray(st.reviews) ? st.reviews : [];

  if (reader === 'unavailable') {
    if (figureId) throw new GateError('--reader unavailable 不能替代已点名增强图的独立复核，须等待真实独立读者');
    const trimmed = String(reason ?? '').trim();
    if (!trimmed) throw new GateError('--reader unavailable 必须附 --reason 说明当前宿主缺独立读者能力的真实事实');
    const prior = selectReviewGroup(st.reviews, 'story_review');
    const pendingRound = latestActivePending(prior);
    const invalidatedLatest = Boolean(prior.at(-1)?.invalidated);
    const priorFail = prior.some(r => !r.invalidated && r.received?.conclusion === 'fail');
    const stalePrior = prior.some(r => r.received && !r.invalidated && r.textKey !== id.textKey);
    const pendingFigs = prior.filter(r => r.textKey === id.textKey && !r.invalidated && r.received?.conclusion === 'pass').flatMap(r => r.received.enhance_figures ?? []);
    if (priorFail || stalePrior || pendingFigs.length || pendingRound || invalidatedLatest) {
      const why = pendingRound ? `尚有待收件 Story 审查任务（${pendingRound.task}），不可回落未审`
        : invalidatedLatest ? '最新 Story 审查已失效，尚未完成替代复核'
          : priorFail ? '前版独立审查存在未关闭 fail 阻断'
            : pendingFigs.length ? `尚有必做增强图未复核（${pendingFigs.join('、')}）`
              : '稿件/依据在已有审查后已修改（textKey 已变更）';
      const zoneWhy = pendingRound ? `尚有待收件 Story 审查任务（第 ${pendingRound.round_id ?? '?'} 轮），不可回落未审` : why;
      writeReviewStatusZone(id.paths.featureRoot, id.canonicalText, ['- 审查结论：`rereview_pending`（阻断登记与交付）', `- 原因：${zoneWhy}；宿主暂缺独立读者（${trimmed}）。`]);
      return { ok: true, status: 'blocked', result: 'rereview_pending', contentKey: id.textKey, reason: `${why}；${trimmed}` };
    }
    st.reviews = [...st.reviews.filter(r => r.kind !== 'story_unreviewed'), {
      kind: 'story_unreviewed', contentKey: id.textKey, textKey: id.textKey, story_sha256: id.storySha,
      blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha, materials_digest: id.materialsDigest, answers_sha256: id.answersSha,
      reason: trimmed, disclosed_at: nowIso(),
    }];
    atomicWriteJson(id.paths.statePath, st);
    writeReviewStatusZone(id.paths.featureRoot, id.canonicalText, ['- 审查结论：`unreviewed`（首次成文按规则披露未独立审查）', `- 宿主说明：${trimmed}`, `- 待核对象：\`${id.textKey}\``]);
    return { ok: true, status: 'disclosed', result: 'unreviewed', contentKey: id.textKey, textKey: id.textKey, reason: trimmed };
  }

  if (reader !== 'task') throw new GateError(`不支持的 --reader 参数：${reader}（应为 task 或 unavailable）`);
  switchView(id.paths.featureRoot, 'mermaid');

  const isFig = Boolean(figureId);
  const qual = isFig ? checkStoryReview(projectRoot, feature, id) : null;
  const effTextKey = isFig ? qual.textKey : id.textKey;
  const asset = isFig && id.figureAssets[figureId] ? { ...id.figureAssets[figureId], ...(qual.figureAssets[figureId] ?? {}) } : null;
  if (isFig && !asset) throw new GateError(`AR/story.md 中找不到正式图 ${figureId}`);
  if (isFig && asset.present && !asset.check?.ok && !forceNew) throw new GateError(`单图 ${figureId} 的增强 SVG 未通过检查：\n- ${(asset.check?.issues ?? ['未知问题']).join('\n- ')}`);
  const targetKey = isFig ? (asset.present ? asset.single_key : null) : effTextKey;
  const groupKind = isFig ? 'figure_review' : 'story_review';
  const reusedPayload = (r, extra = {}) => ({
    ok: true, reused: true, kind: r.kind, ...(isFig ? { figure_id: figureId } : {}),
    round_id: r.round_id, task: r.task, report: r.report, task_sha256: r.task_sha256, contentKey: r.contentKey,
    ...(r.previous_report ? { previous_report: r.previous_report } : {}), receive_guidance: RECEIVE_GUIDANCE, ...extra,
  });

  const activePending = latestActivePending(selectReviewGroup(st.reviews, groupKind, isFig ? figureId : null));
  if (activePending) {
    const sameTarget = Boolean(targetKey) && activePending.contentKey === targetKey && activePending.textKey === effTextKey;
    const rep = inspectStoryReportReceivability(id.paths, activePending, { isFig, fallbackFigureIds: sameTarget ? (id.figs ?? []).map(f => f.id).filter(Boolean) : null });
    const trimmedReason = String(reason ?? '').trim();
    const hasWithdrawalArgs = Boolean(taskPath || completion || trimmedReason);
    if (hasWithdrawalArgs && !forceNew) throw new GateError('显式替代待收轮次失败：传入 --task / --completion / --reason 时必须同时提供 --new（禁止在未传 --new 时忽略撤回参数）');

    if (rep.receivable) {
      if (forceNew) {
        throw new GateError(`存在可收件的待收任务 ${activePending.task}（报告 ${activePending.report} 已存在且结论为 ${rep.header.conclusion}${sameTarget ? '' : '；原轮对应历史稿，仍须先收件再开新轮'}），禁止用 --new 跳过收件；请先执行 ${storyReceiveCommand(id.paths, activePending.task, activePending.report)}`);
      }
      return reusedPayload(activePending, {
        ...(sameTarget ? {} : { historical_target: true }), report_present: true, report_status: rep.status, report_receivable: true,
        pending_conclusion: rep.header.conclusion, receive_command: storyReceiveCommand(id.paths, activePending.task, activePending.report),
        invocation_check_guidance: sameTarget
          ? '完整终稿报告已就绪：若缺短回执请向原派发调用取回真实终止状态与短回执后执行 receive_command（含实质 fail 亦须先收件）。'
          : '原轮已有完整可收终稿（正文或图已变更）：先执行 receive_command 正式收件保存原结论（不会授予当前稿通过资格），随后再对当前稿 --prepare。',
      });
    }

    const pendingConclusion = rep.exists && rep.header?.conclusion ? rep.header.conclusion : null;
    if (isNonWithdrawablePendingReport(rep)) {
      if (forceNew) {
        const why = rep.status === 'invalid_viewed_artifact'
          ? `实看证据未核过（${rep.reason}），不能借 --new 撤回或跳过完整报告；请先恢复/补齐同版可核原件或渲染证明后执行 receive，若确未看图须由原独立读者按实改签 source_only`
          : pendingConclusion === 'fail'
            ? `原报告包含实质否决（conclusion=fail），严禁借 --new 撤回或抹除；请先按原报告与缺口处置后完成收件（${rep.reason}）`
            : `原报告已写出终稿结论但未通过核验（状态=${rep.status}：${rep.reason}），禁止借 --new 跳过或覆盖，请先按原件补核后 receive`;
        throw new GateError(`待收任务 ${activePending.task} 存在已写出终稿的报告 ${activePending.report}：${why}`);
      }
      if (!sameTarget) {
        throw new GateError(`存在不可撤回的待处置旧轮次（round=${activePending.round_id ?? '?'}，task=${activePending.task}，report=${activePending.report}，conclusion=${pendingConclusion ?? '未知'}，状态=${rep.status}：${rep.reason}），而${isFig ? `单图 ${figureId}` : '正文或依据'}已变更；原报告、原调用与缺口均保留，禁止借新稿/新图替旧轮签字或用 --new 撤回。`);
      }
      return reusedPayload(activePending, {
        contentKey: targetKey, report_present: true, report_status: rep.status, report_receivable: false,
        ...(pendingConclusion ? { pending_conclusion: pendingConclusion } : {}),
        report_note: rep.reason,
        invocation_check_guidance: `原报告 ${activePending.report} 已写出终稿（状态=${rep.status}，conclusion=${pendingConclusion ?? '未知'}），但存在核验缺口（${rep.reason}）：保留原报告与原调用，不可用 --new 撤回，请先补齐同版可核原件或按原件规程处置后再执行 receive_command。`,
      });
    }

    const withdrawCmd = `${id.paths.cliCommand} review --feature ${id.paths.feature} --prepare --target story${isFig ? ` --figure ${figureId} --creator ${String(creator || '').trim() || '<制作者或会话标识>'}` : ''} --new --task ${activePending.task} --completion '{"invocation":"<原调用标识>","state":"<completed|cancelled|failed|aborted>"}' --reason "<已核实终止原因>"`;
    if (!forceNew) {
      if (!sameTarget) {
        throw new GateError(`存在待处置旧轮次（round=${activePending.round_id ?? '?'}，task=${activePending.task}，report=${activePending.report}，当前报告状态=${rep.status}），而${isFig ? `单图 ${figureId}` : '正文或依据'}已变更，禁止静默覆盖或直接新开轮次。${rep.status === 'first_answer_only' ? '原报告已有首答：请先核实原调用是否仍在续写（只读既有首答并追加缺项）；' : '请先向原派发会话核实该任务的调用是否仍在运行或已终止；'}确认原调用已真实终止且无可收终稿时，再执行：${withdrawCmd}`);
      }
      if (rep.task_intact === false) {
        throw new GateError(`待收任务 ${activePending.task} 文件已被修改或缺失，拒绝静默覆盖；先恢复原字节后再接收，或向原派发会话核实该调用已终止后再执行：${withdrawCmd}`);
      }
      return reusedPayload(activePending, {
        contentKey: targetKey, report_present: rep.exists, report_status: rep.status, report_receivable: false,
        ...(rep.exists ? { report_note: rep.reason } : {}),
        invocation_check_guidance: rep.status === 'first_answer_only'
          ? `原报告 ${activePending.report} 仅有首答尚无终稿（report_status=first_answer_only）：原调用应继续只读自己的既有答案并追加缺项（禁止覆盖首答或无据重派）；只有核实原调用已真实终止且无可收终稿时才可执行 ${withdrawCmd}（将保留首答原件），没有原终止凭据不得替代并只能报未证。`
          : `尚未取得可收终稿（报告状态=${rep.status}）：请原派发者先核实原调用是否从未派过、仍在运行或已终止；确认未派过时按原任务发一次，已运行中先等待，确认已终止且无可收终稿时再执行：${withdrawCmd}（缺少原调用终止凭据不得替代）`,
      });
    }

    if (!hasWithdrawalArgs) throw new GateError(`存在待收任务 ${activePending.task}（报告状态=${rep.status}${sameTarget ? '' : '；且对象已变更'}），没有原调用终止凭据只能报未证，禁止无依据 --new 覆盖；请先核实原调用状态，确认已终止且无完整终稿可收时执行：${withdrawCmd}`);
    const taskRelArg = taskPath ? posix(path.isAbsolute(taskPath) ? path.relative(id.paths.root, taskPath) : taskPath) : '';
    if (!taskRelArg || taskRelArg !== activePending.task) throw new GateError(`显式替代待收轮次失败：必须传入当前待收任务路径 ${activePending.task}（实际收到：${taskRelArg || '缺失'}）`);
    let compObj = null;
    try { compObj = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { compObj = null; }
    const inv = String(compObj?.invocation ?? '').trim();
    if (!compObj || !inv || !['completed', 'cancelled', 'failed', 'aborted'].includes(String(compObj?.state ?? ''))) {
      throw new GateError('显式替代待收轮次失败：缺少真实有效的宿主调用终止信号 --completion（需含 invocation 与 completed/cancelled/failed/aborted 状态），没有原终止凭据不能替代');
    }
    if (st.reviews.some(r => r.received?.invocation === inv || r.withdrawn?.completion?.invocation === inv)) throw new GateError(`显式替代失败：调用信号 ${inv} 已被既有轮次占用，禁止跨轮复用`);
    if (!trimmedReason) throw new GateError('显式替代待收轮次失败：必须传入 --reason <撤回/失效原因>');
    activePending.superseded = true;
    activePending.disposition = 'withdrawn';
    activePending.withdrawn = {
      reason: trimmedReason, completion: compObj, report_status: rep.status, target_changed: !sameTarget,
      ...(rep.status === 'first_answer_only' ? { preserved_first_answer_report: activePending.report } : {}),
      withdrawn_at: nowIso(),
    };
    if (isFig && !asset.present && !new Set(qual?.mandatory_enhance_figures ?? []).has(figureId)) {
      atomicWriteJson(id.paths.statePath, st);
      return { ok: true, withdrawn_only: true, kind: 'figure_review', figure_id: figureId, round_id: activePending.round_id, task: activePending.task, report: activePending.report, message: `已显式撤回自选图 ${figureId} 的旧轮次（该图当前无必做增强义务，无需恢复 SVG 或另开新轮）` };
    }
  }

  if (isFig && !String(creator ?? '').trim()) throw new GateError('单图独立审查派单须传 --creator <制作者或制作会话引用>，用于隔离校验');
  if (isFig && !asset.present) throw new GateError(`缺少必做增强资产 ${id.paths.featureRel}/AR/figures/${figureId}.svg`);
  if (isFig && !asset.check?.ok) throw new GateError(`增强图 ${figureId} 静态检查未通过：\n- ${(asset.check?.issues ?? []).join('\n- ')}`);

  const remaining = selectReviewGroup(st.reviews, groupKind, isFig ? figureId : null);
  const reuseCand = isFig ? ([...remaining].reverse().find(r => r.contentKey === targetKey && r.textKey === effTextKey) ?? null) : (remaining.at(-1) ?? null);
  if (!forceNew && reuseCand?.received && !reuseCand.invalidated && !reuseCand.superseded
    && reuseCand.contentKey === targetKey && reuseCand.textKey === effTextKey
    && fileSha256(path.join(id.paths.root, ...reuseCand.task.split('/'))) === reuseCand.task_sha256
    && fileSha256(path.join(id.paths.root, ...reuseCand.report.split('/'))) === reuseCand.received.report_sha256) {
    return reusedPayload(reuseCand, { contentKey: targetKey, received: reuseCand.received });
  }

  const prevReceived = [...remaining].reverse().find(r => r.received && !r.invalidated);
  const chosenMode = isFig ? null : (mode || (prevReceived ? 'continue' : 'initial'));
  const dirRel = isFig ? `${id.paths.featureRel}/AR/story-src/reviews/figures/${figureId}-${targetKey.slice(0, 12)}` : `${id.paths.featureRel}/AR/story-src/reviews/text/${targetKey.slice(0, 12)}`;
  const slot = nextRoundPaths(id.paths.root, dirRel);
  const roundDirRel = path.posix.dirname(slot.taskRel);
  const pngRel = `${id.paths.featureRel}/AR/figures/${figureId}.png`;
  const pngProv = isFig ? findVerifiedRenderProvenance(id.paths, figureId, asset.tree_sha256, pngRel) : null;
  const pngCandidateRel = pngProv?.ok ? pngRel : null;
  const snapshotMeta = isFig ? preserveFigureRoundSnapshot(id.paths, roundDirRel, figureId, asset, pngCandidateRel) : null;
  let taskBody;
  if (isFig) {
    const lines = id.canonicalText.split(/\r?\n/), bIdx = Math.max(0, asset.line - 1);
    let secStart = 0, secEnd = lines.length;
    for (let i = bIdx; i >= 0; i -= 1) if (/^#{2,3}\s+/.test(lines[i])) { secStart = i; break; }
    for (let i = bIdx + 1; i < lines.length; i += 1) if (/^#{2,3}\s+/.test(lines[i])) { secEnd = i; break; }
    const relEnd = lines.slice(bIdx).findIndex(l => l.trim() === `<!-- story-figure:${figureId}:end -->`);
    const eIdx = relEnd >= 0 ? bIdx + relEnd : bIdx;
    const fmt = (from, to) => lines.slice(from, to).map((l, i) => `L${from + i + 1}: ${l}`);
    taskBody = figureReviewTaskV1({
      feature: id.paths.feature, featRel: id.paths.featureRel, figureId, textKey: effTextKey,
      assetSha256: asset.tree_sha256, contentKey: targetKey, reportRel: slot.reportRel,
      deps: asset.deps, assetProblems: asset.check?.issues ?? [], previousReportRel: prevReceived?.report ?? null,
      pngCandidateRel, sectionRange: `L${secStart + 1}–L${secEnd}`, diagramLines: asset.diagramLines,
      neighborLines: [...fmt(Math.max(0, bIdx - 6), bIdx), `...（正式图 ${figureId}：L${bIdx + 1}–L${eIdx + 1}）...`, ...fmt(eIdx + 1, eIdx + 7)],
    });
  } else {
    taskBody = storyReviewTaskV1({
      projectRoot: id.paths.root, feature: id.paths.feature, featRel: id.paths.featureRel, textKey: id.textKey,
      contentKey: targetKey, reportRel: slot.reportRel, mode: chosenMode, previousReportRel: prevReceived?.report ?? null,
      storyBytes: id.canonicalText, blueprintRev: id.blueprintRev, blueprintSha: id.blueprintSha,
    });
  }
  const taskAbs = path.join(id.paths.root, ...slot.taskRel.split('/'));
  fs.writeFileSync(taskAbs, taskBody, 'utf-8');
  const taskSha = sha256Hex(fs.readFileSync(taskAbs));
  if (!isFig) st.reviews = st.reviews.filter(r => r.kind !== 'story_unreviewed');
  const rec = {
    kind: groupKind, round_id: slot.roundId,
    ...(isFig
      ? {
        figure_id: figureId, asset_sha256: asset.tree_sha256, source_sha256: asset.inputs?.source?.sha256 ?? null,
        svg_sha256: asset.svg_sha256, asset_deps: asset.deps,
        ...(snapshotMeta ? { snapshot: snapshotMeta } : {}),
      }
      : { mode: chosenMode, figure_ids: (id.figs ?? []).map(f => f.id).filter(Boolean), business_basis_key: id.businessBasisKey }),
    ...(creator ? { creator: String(creator).trim() } : {}),
    task: slot.taskRel, report: slot.reportRel, task_sha256: taskSha, contentKey: targetKey, textKey: effTextKey,
    story_sha256: id.storySha, blueprint_sha256: id.blueprintSha,
    ...(isFig && qual?.blueprint_reused ? { effective_blueprint_sha256: qual.effective_blueprint_sha256 } : {}),
    projection_sha256: id.projectionSha, materials_digest: id.materialsDigest, answers_sha256: id.answersSha,
    ...(prevReceived ? { previous_report: prevReceived.report } : {}), prepared_at: nowIso(),
  };
  st.reviews.push(rec);
  atomicWriteJson(id.paths.statePath, st);
  return { ok: true, reused: false, ...rec, receive_command: storyReceiveCommand(id.paths, slot.taskRel, slot.reportRel), receive_guidance: RECEIVE_GUIDANCE };
}

function parseReportHeader(text, keys) {
  const out = {};
  let lastKeyLine = -1;
  const lines = String(text ?? '').replace(/^\uFEFF/, '').split(/\r?\n/);
  for (let i = 0; i < Math.min(30, lines.length); i++) {
    const raw = lines[i];
    const m = /^([a-zA-Z0-9_]+)\s*:\s*(.+)$/.exec(raw.trim().replace(/^[-*]\s+/, '').replace(/\*\*/g, ''));
    if (m && keys.includes(m[1]) && !(m[1] in out)) {
      out[m[1]] = m[2].replace(/\s+#.*$/, '').trim().replace(/^`([^`]+)`$/, '$1').trim();
      lastKeyLine = i;
    }
  }
  const body = lines.slice(lastKeyLine + 1).filter(l => !/^```/.test(l.trim()) && l.trim() !== '' && !/^#{1,6}\s+/.test(l.trim())).join('\n').trim();
  out._body = body;
  return out;
}

function findVerifiedRenderProvenance(paths, figureId, svgTreeSha256, candidateRel, round = null) {
  if (!svgTreeSha256) return { ok: false, mismatchSha: null };
  const clean = posix(candidateRel).replace(/^\.\//, '');
  const metaAbsList = [];
  const figSrcDir = path.join(paths.srcDir, 'figures');
  const mainMeta = path.join(figSrcDir, `${figureId}.render.json`);
  if (fs.existsSync(mainMeta)) metaAbsList.push(mainMeta);
  if (fs.existsSync(figSrcDir)) {
    for (const f of fs.readdirSync(figSrcDir)) {
      if (f.startsWith(`${figureId}.`) && f.endsWith('.render.json') && f !== `${figureId}.render.json`) {
        metaAbsList.push(path.join(figSrcDir, f));
      }
    }
  }
  if (round?.task) {
    const roundDirAbs = path.join(paths.root, ...posix(path.posix.dirname(round.task)).split('/'));
    if (fs.existsSync(roundDirAbs)) {
      for (const f of fs.readdirSync(roundDirAbs)) {
        if (f.endsWith('.render.json')) metaAbsList.push(path.join(roundDirAbs, f));
      }
    }
  }
  if (round?.snapshot?.render_meta) {
    const snapMetaAbs = path.join(paths.root, ...posix(round.snapshot.render_meta).split('/'));
    if (fs.existsSync(snapMetaAbs)) metaAbsList.push(snapMetaAbs);
  }
  let mismatchSha = null;
  const seen = new Set();
  for (const metaAbs of metaAbsList) {
    if (seen.has(metaAbs)) continue;
    seen.add(metaAbs);
    try {
      const meta = JSON.parse(fs.readFileSync(metaAbs, 'utf8'));
      if (meta?.figure_id !== figureId) continue;
      if (meta?.svg_tree_sha256 !== svgTreeSha256) {
        if (meta?.svg_tree_sha256) mismatchSha = meta.svg_tree_sha256;
        continue;
      }
      const expectedRel = posix(meta?.artifact_path ?? '').replace(/^\.\//, '');
      const expectedClean = expectedRel.startsWith('AR/') ? `${paths.featureRel}/${expectedRel}` : expectedRel;
      if (!expectedClean || !/^[0-9a-f]{64}$/.test(String(meta?.artifact_sha256 ?? ''))) continue;
      if (expectedClean === clean) {
        const abs = path.join(paths.root, ...clean.split('/'));
        if (fileSha256(abs) === meta.artifact_sha256) return { ok: true, path: clean, verified_via: 'render_provenance' };
      }
      if (round?.snapshot?.png && round?.snapshot?.png_sha256 === meta.artifact_sha256
        && (clean === posix(round.snapshot.png) || clean === `${paths.featureRel}/AR/figures/${figureId}.png`)) {
        const snapPngAbs = path.join(paths.root, ...posix(round.snapshot.png).split('/'));
        if (fileSha256(snapPngAbs) === meta.artifact_sha256) {
          return { ok: true, path: posix(round.snapshot.png), verified_via: 'round_snapshot_png' };
        }
      }
    } catch {}
  }
  return { ok: false, mismatchSha };
}

function allDepsMatchSha(baseRootAbs, depsList) {
  for (const d of Array.isArray(depsList) ? depsList : []) {
    if (!d?.path || !d?.sha256) return false;
    const abs = path.join(baseRootAbs, ...posix(d.path).split('/'));
    if (fileSha256(abs) !== d.sha256) return false;
  }
  return true;
}

function resolveViewedArtifact(paths, round, headerVal) {
  const figureId = round?.figure_id;
  const svgTreeSha256 = round?.asset_sha256 ?? round?.figure_sha256 ?? null;
  const expectedSvgSha = round?.svg_sha256 ?? null;
  const expectedDeps = Array.isArray(round?.asset_deps) ? round.asset_deps : [];
  const clean = headerVal && !/^none$/i.test(headerVal) ? posix(headerVal).replace(/^\.\//, '') : '';
  if (!clean) return { path: null, rejected: '缺少显式 viewed_artifact 路径' };
  const rel = clean.startsWith('AR/') ? `${paths.featureRel}/${clean}` : clean;
  if (path.isAbsolute(rel) || rel.split('/').includes('..')) return { path: null, rejected: `${rel}（非法路径）` };

  if (rel.toLowerCase().endsWith('.svg')) {
    const liveRel = `${paths.featureRel}/AR/figures/${figureId}.svg`;
    const snapSvgRel = round?.snapshot?.svg ? posix(round.snapshot.svg) : null;
    if (rel !== liveRel && (!snapSvgRel || rel !== snapSvgRel)) {
      return { path: null, rejected: `${rel}（非本轮签发图 ${figureId}.svg 或其轮次快照原件）` };
    }
    const verifySnapshot = () => {
      if (!snapSvgRel) return false;
      const snapAbs = path.join(paths.root, ...snapSvgRel.split('/'));
      const snapSha = round.snapshot.svg_sha256 || expectedSvgSha;
      if (!fs.existsSync(snapAbs) || !fs.statSync(snapAbs).isFile()) return false;
      if (snapSha && fileSha256(snapAbs) !== snapSha) return false;
      return allDepsMatchSha(paths.root, round.snapshot.deps ?? []);
    };
    if (rel === snapSvgRel) {
      return verifySnapshot()
        ? { path: snapSvgRel, verified_via: 'round_snapshot', rejected: null }
        : { path: null, rejected: `${rel}（轮次快照 SVG 或依赖字节与签发摘要不符，无法证明该轮实看原图）` };
    }
    const liveAbs = path.join(paths.root, ...liveRel.split('/'));
    if (fs.existsSync(liveAbs) && fs.statSync(liveAbs).isFile()
      && (!expectedSvgSha || fileSha256(liveAbs) === expectedSvgSha)
      && allDepsMatchSha(paths.featureRoot, expectedDeps)) {
      return { path: liveRel, verified_via: 'live_svg', rejected: null };
    }
    if (verifySnapshot()) {
      return { path: snapSvgRel, original_path: liveRel, verified_via: 'round_snapshot', rejected: null };
    }
    return { path: null, rejected: `${rel}（原版 SVG 或依赖已变更/缺失，且无同版可核快照，无法证明该轮实看原图；绝不借今日图代证）` };
  }

  const prov = findVerifiedRenderProvenance(paths, figureId, svgTreeSha256, rel, round);
  if (prov.ok) return { path: prov.path, verified_via: prov.verified_via, rejected: null };
  return {
    path: null,
    rejected: prov.mismatchSha
      ? `${rel}（渲染证明绑定的 svg_tree_sha256=${String(prov.mismatchSha).slice(0, 12)} 与本轮签发 ${String(svgTreeSha256 || '').slice(0, 12)} 不符，严禁借新图或它版渲染替旧轮签字）`
      : `${rel}（缺少绑定签发时 svg_tree_sha256 的 AR/story-src/figures/${figureId}.render.json 或轮次快照同源证明）`,
  };
}

function inspectStoryReportReceivability(paths, round, { isFig = round?.kind === 'figure_review', fallbackFigureIds = null } = {}) {
  const taskRel = round?.task, reportRel = round?.report;
  const taskFull = taskRel ? path.join(paths.root, ...taskRel.split('/')) : null;
  const reportFull = reportRel ? path.join(paths.root, ...reportRel.split('/')) : null;
  const taskIntact = !round?.task_sha256 || Boolean(taskFull && fileSha256(taskFull) === round.task_sha256);
  if (!reportRel || !reportFull || !fs.existsSync(reportFull) || !fs.statSync(reportFull).isFile()) {
    return {
      exists: false, receivable: false, task_intact: taskIntact, status: taskIntact ? 'missing' : 'task_tampered', reportSha: null, header: null, extra: {},
      reason: taskIntact ? `找不到审查报告原件：${reportRel || '缺失'}` : `任务原件 ${taskRel || '缺失'} 已被改动或缺失（先恢复原字节或显式 --new 替代）`,
    };
  }
  const reportBytes = fs.readFileSync(reportFull), reportSha = sha256Hex(reportBytes), reportText = reportBytes.toString('utf-8');
  const h = parseReportHeader(reportText, ['content_key', 'figure_id', 'conclusion', 'enhance_figures', 'visual_verification', 'viewed_artifact']);
  const failRec = (status, reason, extra = {}) => ({ exists: true, receivable: false, task_intact: taskIntact, status, reportSha, header: h, extra: {}, reason, ...extra });
  if (!taskIntact) return failRec('task_tampered_with_report', `任务原件 ${taskRel || '缺失'} 已被改动或缺失，无法直接接收报告 ${reportRel}；请先恢复任务原字节后再执行 --receive，或核实原调用已终止后用 --prepare --new 显式替代`, { reportText });
  if (!h._body) return failRec('empty_body', `审查报告 ${reportRel} 仅有头部键行、缺少实际审读正文，拒绝收件`);
  if (!('conclusion' in h) || !String(h.conclusion || '').trim()) return failRec('first_answer_only', `审查报告 ${reportRel} 尚未给出最终 conclusion（仅首答或草稿，尚不可收件）`);
  if (h.conclusion !== 'pass' && h.conclusion !== 'fail') return failRec('invalid_conclusion', `报告 conclusion 必须为 pass 或 fail（实得 ${h.conclusion || '缺失'}）`);
  if (h.content_key !== round.contentKey) return failRec('content_key_mismatch', `报告 content_key（${h.content_key || '缺失'}）与派单 ${round.contentKey} 不一致`);

  const extra = {};
  if (!isFig) {
    if (!('enhance_figures' in h)) return failRec('invalid_enhance_figures', '报告头缺少 enhance_figures 字段（填 none 或正式图 ID 列表）');
    const rawEnh = String(h.enhance_figures).trim();
    const enh = /^none$/i.test(rawEnh) ? [] : rawEnh.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
    if (!/^none$/i.test(rawEnh) && !enh.length) return failRec('invalid_enhance_figures', 'enhance_figures 无有效值');
    const signedIds = Array.isArray(round?.figure_ids) ? round.figure_ids : (Array.isArray(fallbackFigureIds) ? fallbackFigureIds : null);
    if (enh.length) {
      if (!signedIds) return failRec('missing_signed_figure_ids', '旧轮未保存签发时正文图集合，不能用今日图集倒证 enhance_figures；报告原件保留并标缺证');
      const badIds = enh.filter(fid => !signedIds.includes(fid));
      if (badIds.length) return failRec('invalid_enhance_figures', `enhance_figures 包含签发时不存在的正式图 ID：${badIds.join('、')}`);
    }
    extra.enhance_figures = enh;
  } else {
    if (h.figure_id !== round.figure_id) return failRec('invalid_figure_header', `单图报告 figure_id（${h.figure_id || '缺失'}）与派单 ${round.figure_id} 不一致`);
    if (h.visual_verification !== 'rendered_view' && h.visual_verification !== 'source_only') return failRec('invalid_figure_header', `visual_verification 必须为 rendered_view 或 source_only（实得 ${h.visual_verification || '缺失'}）`);
    if (h.visual_verification === 'rendered_view') {
      const viewed = resolveViewedArtifact(paths, round, h.viewed_artifact);
      if (!viewed.path) return failRec('invalid_viewed_artifact', `rendered_view 未能核实签发时同源实看图像${viewed.rejected ? `（${viewed.rejected}）` : ''}——须实看同版 ${paths.featureRel}/AR/figures/${round.figure_id}.svg、轮次快照或带 .render.json 同源证明的同版渲染图；仅核源码时填 source_only`);
      extra.viewed_artifact = viewed.path;
    }
    Object.assign(extra, { figure_id: round.figure_id, visual_verification: h.visual_verification });
  }
  return { exists: true, receivable: true, task_intact: true, status: 'receivable', reportSha, reportText, header: h, extra, reason: '' };
}

export function receiveStoryReview(projectRoot, feature, { taskPath, completion, receipt, providerId = null, executor = null, reason = '' } = {}) {
  let comp, rec;
  try { comp = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { throw new GateError('receive 拒绝：completion 不是合法 JSON'); }
  if (!comp?.invocation || comp.state !== 'completed') throw new GateError('receive 拒绝：调用未处于 completed 状态或缺少 invocation 标识');
  try { rec = JSON.parse(typeof receipt === 'string' ? receipt : JSON.stringify(receipt)); } catch { throw new GateError('receive 拒绝：receipt 不是合法 JSON'); }

  const paths = resolveProjectPaths(projectRoot, feature), taskRel = posix(path.isAbsolute(taskPath) ? path.relative(paths.root, taskPath) : taskPath);
  const st = loadStateSafe(projectRoot, feature, paths.featureRoot), reviews = Array.isArray(st.reviews) ? st.reviews : [];
  const pending = [...reviews].reverse().find(r => (r.kind === 'story_review' || r.kind === 'figure_review') && r.task === taskRel);
  if (!pending) throw new GateError(`state.json 中找不到任务 ${taskRel}`);
  if (pending.invalidated) throw new GateError(`审查任务 ${taskRel} 已因首读失效撤销通过资格（${pending.invalidation_reason || '读序失效'}），重复接收不能恢复资格；请重新执行 review --prepare`);
  if (pending.disposition === 'withdrawn') throw new GateError(`审查任务 ${taskRel} 已显式撤回作废（${pending.withdrawn?.reason || 'withdrawn'}），禁止再接收该旧轮次`);
  const latestInGroup = selectReviewGroup(reviews, pending.kind, pending.figure_id ?? null).at(-1) ?? null;
  if (pending.superseded || (latestInGroup && pending !== latestInGroup && !pending.received)) throw new GateError(`审查任务 ${taskRel} 已被新派单取代，拒绝接收过期任务`);
  if (reviews.some(r => r !== pending && (r.received?.invocation === comp.invocation || r.withdrawn?.completion?.invocation === comp.invocation))) throw new GateError(`调用信号 ${comp.invocation} 已被既有轮次受理或撤回占用，禁止跨轮重放`);
  if (fileSha256(path.join(paths.root, ...taskRel.split('/'))) !== pending.task_sha256) throw new GateError(`任务文件 ${taskRel} 已被修改或缺失`);
  if (rec.status !== 'ok' || rec.report_path !== path.posix.basename(pending.report) || !/^[0-9a-f]{64}$/.test(String(rec.sha256 ?? '')) || !Number.isInteger(rec.blocker_count) || rec.blocker_count < 0) {
    throw new GateError('receive 拒绝：短回执缺少 status:"ok"、匹配 report_path、64 位 sha256 或非负整数 blocker_count');
  }
  const execId = String(executor || providerId || comp.executor || '').trim(), invalidReason = String(reason ?? '').trim();
  const roleLabel = pending.kind === 'figure_review' ? '单图复核' : 'Story 全文审查';
  if (!execId) throw new GateError(`receive 拒绝：${roleLabel}必须明确独立执行者标识（--executor / --provider / completion.executor）`);
  if (pending.creator && execId.toLowerCase() === String(pending.creator).trim().toLowerCase()) throw new GateError(`receive 拒绝：${roleLabel}创建者（${pending.creator}）与执行者须独立隔离，不能同一身份`);
  if (pending.kind === 'figure_review' && invalidReason) throw new GateError('receive 拒绝：--reason 首读失效作废仅适用于 Story 全文审查（story_review）');

  const markInvalidated = (conclusion, blockers) => {
    if (!invalidReason) return;
    if (conclusion !== 'pass' && !(conclusion === 'fail' && (blockers ?? 0) === 0)) {
      throw new GateError('receive 拒绝：存在实质否决（conclusion=fail 且 blocker_count > 0）时禁止用 --reason 作废；先保留并接收真实结论，仅过程失效且无实质阻断时才可说明依据并重做独读');
    }
    Object.assign(pending, { superseded: true, invalidated: true, invalidation_reason: invalidReason, invalidated_at: nowIso() });
  };
  const reportFull = path.join(paths.root, ...pending.report.split('/'));
  if (pending.received) {
    if (pending.received.invocation !== comp.invocation || pending.received.report_sha256 !== rec.sha256) throw new GateError(`该派单 ${taskRel} 已接收过报告，拒绝覆写已有收件记录`);
    if (!fs.existsSync(reportFull) || fileSha256(reportFull) !== pending.received.report_sha256) throw new GateError(`审查报告原件 ${pending.report} 缺失或与已收摘要不符，拒绝幂等放行`);
    if (execId && pending.received.executor && execId !== pending.received.executor) throw new GateError(`执行者（${execId}）与首次收件记录（${pending.received.executor}）不符`);
    if (invalidReason) {
      markInvalidated(pending.received.conclusion, pending.received.blocker_count);
      atomicWriteJson(paths.statePath, st);
      return { ok: true, idempotent: false, invalidated: true, superseded: true, invalidation_reason: invalidReason, kind: pending.kind, ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey };
    }
    return { ok: true, idempotent: true, kind: pending.kind, ...(pending.figure_id ? { figure_id: pending.figure_id } : {}), ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey };
  }

  let idNow = null, currentIdentityError = null;
  try { idNow = computeReviewIdentity(projectRoot, feature); } catch (e) { currentIdentityError = String(e?.message ?? e); }
  const sameTextAsSigned = Boolean(idNow && idNow.textKey === pending.textKey);
  const rep = inspectStoryReportReceivability(paths, pending, { isFig: pending.kind === 'figure_review', fallbackFigureIds: sameTextAsSigned ? (idNow.figs ?? []).map(f => f.id).filter(Boolean) : null });
  if (!rep.exists) throw new GateError(rep.reason);
  if (rep.reportSha !== rec.sha256) throw new GateError(`报告 ${pending.report} 实际字节 SHA 与回执不一致`);
  if (!rep.receivable) throw new GateError(`receive 拒绝：${rep.reason}`);
  const h = rep.header;
  if (rec.blocker_count > 0 && h.conclusion === 'pass') throw new GateError('报告 conclusion 为 pass，但回执 blocker_count > 0');
  markInvalidated(h.conclusion, rec.blocker_count);

  let appliesToCurrent = false;
  if (idNow) {
    if (pending.kind === 'figure_review') {
      try { const qNow = checkStoryReview(projectRoot, feature, idNow); appliesToCurrent = Boolean(qNow.textKey === pending.textKey && qNow.figureAssets[pending.figure_id]?.single_key === pending.contentKey); }
      catch (e) { currentIdentityError = String(e?.message ?? e); }
    } else appliesToCurrent = sameTextAsSigned;
  }
  pending.received = { invocation: comp.invocation, ...(execId ? { executor: execId } : {}), report_sha256: rep.reportSha, conclusion: h.conclusion, blocker_count: rec.blocker_count, ...rep.extra, received_at: nowIso() };
  if (appliesToCurrent && pending.kind === 'story_review') st.reviews = st.reviews.filter(r => r.kind !== 'story_unreviewed');
  atomicWriteJson(paths.statePath, st);
  if (appliesToCurrent && pending.kind === 'story_review' && h.conclusion === 'pass' && !invalidReason) writeReviewStatusZone(idNow.paths.featureRoot, idNow.canonicalText, []);
  return {
    ok: true, idempotent: false, applies_to_current: appliesToCurrent,
    ...(!appliesToCurrent ? { historical_round: true, current_qualification: currentIdentityError ? 'unverified' : 'stale', ...(currentIdentityError ? { current_identity_error: currentIdentityError } : {}) } : {}),
    ...(invalidReason ? { invalidated: true, superseded: true, invalidation_reason: invalidReason } : {}),
    kind: pending.kind, ...(pending.figure_id ? { figure_id: pending.figure_id } : {}),
    ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey,
  };
}

function loadVerifiedBaselineBlueprint(paths, state, targetBpSha, { storySha = null } = {}) {
  if (!targetBpSha) return { ok: false, reason: '前次审查缺少关联 blueprint_sha256，无法证明两版蓝图仅改纯工程绑定' };
  const candidates = [state?.story?.baseline, ...(Array.isArray(state?.story_baselines) ? [...state.story_baselines].reverse() : [])]
    .filter(b => b?.path);
  const seen = new Set();
  for (const b of candidates) {
    const rel = posix(String(b.path));
    if (seen.has(rel)) continue;
    seen.add(rel);
    const baseDir = path.join(paths.root, ...rel.split('/'));
    const manifestAbs = path.join(baseDir, 'manifest.json'), bpAbs = path.join(baseDir, 'blueprint.yaml');
    if (!fs.existsSync(manifestAbs) || !fs.existsSync(bpAbs)) continue;
    let mf = null;
    try { mf = JSON.parse(fs.readFileSync(manifestAbs, 'utf-8').replace(/^\uFEFF/, '')); } catch { mf = null; }
    if (!mf || mf.blueprint_sha256 !== targetBpSha || (storySha && mf.story_sha256 !== storySha)) continue;
    const bytes = fs.readFileSync(bpAbs), actualSha = `sha256:${sha256Hex(bytes)}`;
    if (actualSha !== targetBpSha) {
      return { ok: false, reason: `已登记基准 ${rel}/blueprint.yaml 摘要已变化（疑似被篡改，不予复用原业务审查）` };
    }
    try {
      return { ok: true, blueprint: parseYamlForProject(paths.root, bytes.toString('utf8')), baselineRel: rel };
    } catch (e) {
      return { ok: false, reason: `已登记基准 ${rel}/blueprint.yaml 解析失败（${e?.message ?? e}）` };
    }
  }
  return { ok: false, reason: `找不到匹配 ${targetBpSha.slice(0, 20)}… 的已登记受保护基准 blueprint.yaml，无法复用原业务审查` };
}

function inspectProjectionCurrent(projectRoot, bpId, bpDoc = null) {
  const id = String(bpId || bpDoc?.blueprint_id || '').trim();
  const pkg = path.join(path.resolve(projectRoot || '.'), 'framework', 'harness', 'package.json');
  if (!id || !fs.existsSync(pkg)) {
    return { ok: false, status: 'unavailable', reason: '无法加载原生投影校验器（缺 framework/harness 或 blueprint_id）', rebuildCommand: '' };
  }
  try {
    const insp = loadNative(projectRoot).module('scripts/utils/blueprint-review-materialization.ts').inspectBlueprintReview(projectRoot, id);
    if (insp?.status !== 'current' || insp?.hasSourceErrors) {
      const details = [
        ...(insp?.reasons ?? []).map(r => r?.message).filter(Boolean),
        ...(insp?.sourceGaps ?? []),
        ...(insp?.reason ? [insp.reason] : []),
      ];
      return {
        ok: false,
        status: insp?.status ?? 'stale',
        reason: `蓝图评审投影未处于 current 状态（status=${insp?.status ?? 'unknown'}${details.length ? `：${details.join('；')}` : ''}）`,
        rebuildCommand: insp?.rebuildCommand || `npm run check:component-blueprint -- --project-root <host-root> --blueprint ${id} --write-review`,
      };
    }
    return { ok: true, status: 'current', rebuildCommand: insp?.rebuildCommand || '' };
  } catch (e) {
    return {
      ok: false,
      status: 'unavailable',
      reason: `原生投影校验失败：${e?.message ?? e}`,
      rebuildCommand: `npm run check:component-blueprint -- --project-root <host-root> --blueprint ${id} --write-review`,
    };
  }
}

/** 单一蓝图质询状态判定（供 prepare/receive/显式替代/status/next/admit 共享）。 */
export function resolveBlueprintQuestioningState(paths, state, bpSha = null) {
  void bpSha;
  const latestBpQ = [...(Array.isArray(state?.reviews) ? state.reviews : [])].reverse().find(r => r.kind === 'blueprint_questioning' && !r.superseded) ?? null;
  const providerLabel = latestBpQ?.provider_label ?? null;
  const reportAbs = latestBpQ?.report ? path.join(paths.root, ...posix(latestBpQ.report).split('/')) : null;
  const reportPresent = Boolean(reportAbs && fs.existsSync(reportAbs));
  const mkQ = (status, next_action, extra = {}) => ({
    status, next_action, latestBpQ, integrity_ok: true, integrity_problems: [],
    questioning_blocked: false, pending_admit: false, report_present: reportPresent, report_receivable: false,
    receive_command: null, replace_command: null, provider_label: providerLabel, reason: null, ...extra,
  });
  if (!latestBpQ) return mkQ('none', 'prepare', { report_present: false });

  if (!latestBpQ.received) {
    const insp = inspectQuestioningRound(paths.root, latestBpQ, { requireReceived: false });
    const prevAbs = latestBpQ.previous_merged_path ? path.join(paths.root, ...posix(latestBpQ.previous_merged_path).split('/')) : null;
    const prevBoundOk = !latestBpQ.previous_merged_path || (Boolean(prevAbs && fs.existsSync(prevAbs)) && fileSha256(prevAbs) === latestBpQ.previous_merged_sha256);
    const integrityProblems = [...insp.problems, ...(!prevBoundOk ? [`前置累计质询真源 ${latestBpQ.previous_merged_path} 缺失或摘要不一致`] : [])];
    const replaceCommand = `${paths.cliCommand} review --feature ${paths.feature} --target blueprint --prepare --new --task ${latestBpQ.task} --completion '<HOST_COMPLETION_JSON>' --reason '<撤回/损坏说明>'`;
    if (!insp.ok || !prevBoundOk) {
      return mkQ('pending_corrupt', 'recover_or_replace', {
        integrity_ok: false, integrity_problems: integrityProblems, replace_command: replaceCommand,
        reason: `当前待收质询轮次（r${latestBpQ.round_id}，任务 ${latestBpQ.task}）原件已损坏（${integrityProblems.join('；')}）：先恢复原字节后再接收，或确已终止且无法恢复时使用 --prepare --new 显式替代`,
      });
    }
    if (!reportPresent) {
      return mkQ('pending_dispatch', 'wait_or_dispatch', {
        replace_command: replaceCommand,
        invocation_check_guidance: `原质询任务 ${latestBpQ.task} 尚未产生终稿 ${latestBpQ.report}：由原派发者先核实原调用——确定从未派发才派一次；运行中等同一次调用；状态未知沿同一次调用核实；确已终止且无终稿时再执行 \`${replaceCommand}\` 显式替代。`,
        reason: `存在待执行或尚未落盘终稿的蓝图独立质询任务（r${latestBpQ.round_id}，任务 ${latestBpQ.task}，报告 ${latestBpQ.report} 缺失），请先核实原调用状态`,
      });
    }
    const repCheck = inspectQuestioningReportReceivability(paths.root, latestBpQ);
    if (!repCheck.ok) {
      return mkQ('pending_invalid_report', 'recover_or_replace', {
        integrity_problems: repCheck.problems, replace_command: replaceCommand,
        reason: `质询报告 ${latestBpQ.report}（r${latestBpQ.round_id}）未满足原生报告合同（${repCheck.problems.join('；')}）：请先修复同件报告原件，或确认原调用已终止且无法恢复时执行 --prepare --new 显式替代`,
      });
    }
    return mkQ('pending_receive', 'receive', {
      report_receivable: true, receive_command: questioningReceiveCommand(paths.cliCommand, paths.feature, latestBpQ, providerLabel), replace_command: replaceCommand,
      reason: `存在完整可收件的蓝图独立质询终稿（r${latestBpQ.round_id}，任务 ${latestBpQ.task}，报告 ${latestBpQ.report}），请凭真实终止与短回执执行 review --receive`,
    });
  }

  const canonicalRel = posix(path.relative(paths.root, paths.blueprintPath));
  const draftUnchanged = isBlueprintWorkingDraftCurrentForRound(paths.root, latestBpQ.work_draft_path || canonicalRel, latestBpQ).current;
  if ((latestBpQ.received?.blocker_count ?? 0) > 0) {
    return draftUnchanged
      ? mkQ('blocked_same_draft', 'revise', { questioning_blocked: true, reason: `最新蓝图质询轮次（r${latestBpQ.round_id}）存在 ${latestBpQ.received.blocker_count} 个阻断项，请按 ${latestBpQ.report} / ${latestBpQ.received?.merged_path ?? ''} 退回蓝图设计修改后再执行 review --prepare` })
      : mkQ('blocked_draft_changed', 'prepare', { reason: `工作稿相对 r${latestBpQ.round_id}（有 ${latestBpQ.received.blocker_count} 项 blocker）已修订，请执行 review --prepare 发起增量复审` });
  }
  const bpAdmittedMatch = Boolean(
    state?.blueprint?.admission?.status === 'pass'
    && (state.blueprint?.admitted_task_sha256 ? state.blueprint.admitted_task_sha256 === latestBpQ.task_sha256 : state.blueprint?.task_sha256 === latestBpQ.task_sha256)
    && (!state.blueprint?.admitted_round_id || state.blueprint.admitted_round_id === latestBpQ.round_id)
    && (!state.blueprint?.candidate_sha256 || state.blueprint.candidate_sha256 === latestBpQ.candidate_sha256),
  );
  if (!bpAdmittedMatch) {
    return draftUnchanged
      ? mkQ('pending_admit', 'admit', { pending_admit: true, reason: `最新蓝图质询轮次（r${latestBpQ.round_id}）已通过且工作稿未改，请执行 review --admit 刷新正式蓝图与投影` })
      : mkQ('pass_draft_changed', 'prepare', { reason: `工作稿 ${latestBpQ.work_draft_path || canonicalRel} 在 r${latestBpQ.round_id} 质询通过后已有新修改，须执行 review --prepare 重新定界质询（不进入旧轮 --admit）` });
  }
  return mkQ('admitted', null);
}

export function isAdmittedBlueprintCurrentOrEquivalent(paths, state, bpSha, projSha, bpDoc = null, preloadedRead = null) {
  const qState = resolveBlueprintQuestioningState(paths, state, bpSha);
  const { latestBpQ } = qState;
  if (qState.next_action === 'receive' || qState.next_action === 'recover_or_replace' || qState.next_action === 'wait_or_dispatch') {
    return { admitted: false, exact: false, latestBpQ, qState, reason: qState.reason };
  }
  if (qState.questioning_blocked) return { admitted: false, exact: false, latestBpQ, questioning_blocked: true, qState, reason: qState.reason };
  if (qState.pending_admit) return { admitted: false, exact: false, latestBpQ, pending_admit: true, qState, reason: qState.reason };
  if (qState.status === 'pass_draft_changed' || qState.status === 'blocked_draft_changed') {
    return { admitted: false, exact: false, latestBpQ, qState, reason: qState.reason };
  }
  if (state?.blueprint?.admission?.status !== 'pass' || !bpSha || !projSha) {
    return { admitted: false, exact: false, latestBpQ, qState };
  }
  let currBp = bpDoc;
  if (!currBp && fs.existsSync(paths.blueprintPath)) {
    try { currBp = parseYamlForProject(paths.root, fs.readFileSync(paths.blueprintPath, 'utf-8')); } catch { currBp = null; }
  }
  // 即使 YAML 与投影摘要恰好相等，只要原生 Harness 可用，每次也单遍调用原生 readBlueprint('draft') 核当前投影与 CU/来源依赖，不跳过原生校验
  const designRead = preloadedRead ?? loadDesignRead(paths, currBp);
  if (designRead) {
    if (designRead.blueprint) currBp = designRead.blueprint;
    if (designRead.status !== 'ok' || !designRead.admitted) {
      const msg = (designRead.issues ?? []).map(i => i?.message).filter(Boolean).slice(0, 3).join('；') || designRead.status;
      return {
        admitted: false, exact: false, latestBpQ, designRead, parsedBp: currBp,
        reason: `原生 readBlueprint 核验未通过（status=${designRead.status}：${msg}）`,
      };
    }
    if (designRead.projection?.status !== 'valid') {
      const projCheck = inspectProjectionCurrent(paths.root, currBp?.blueprint_id || paths.feature, currBp);
      return {
        admitted: false, exact: false, latestBpQ, designRead, parsedBp: currBp,
        projection_status: projCheck.status || designRead.projection?.status || 'stale',
        rebuild_command: projCheck.rebuildCommand,
        reason: `${projCheck.reason}${projCheck.rebuildCommand ? `；重建命令：${projCheck.rebuildCommand}` : ''}`,
      };
    }
  }
  if (state.blueprint.artifact_sha256 === bpSha && state.blueprint.projection_sha256 === projSha) {
    return { admitted: true, exact: true, latestBpQ, designRead, parsedBp: currBp };
  }
  const admSha = state.blueprint.artifact_sha256;
  if (!admSha || !fs.existsSync(paths.blueprintPath)) return { admitted: false, exact: false, latestBpQ, designRead, parsedBp: currBp };
  if (!designRead) {
    const projCheck = inspectProjectionCurrent(paths.root, currBp?.blueprint_id || paths.feature, currBp);
    if (!projCheck.ok) {
      return {
        admitted: false, exact: false, latestBpQ,
        projection_status: projCheck.status,
        rebuild_command: projCheck.rebuildCommand,
        reason: `${projCheck.reason}${projCheck.rebuildCommand ? `；重建命令：${projCheck.rebuildCommand}` : ''}`,
        parsedBp: currBp,
      };
    }
  }
  if (!currBp || currBp?.review_summary?.admission?.status !== 'pass') return { admitted: false, exact: false, latestBpQ, designRead, parsedBp: currBp };
  if (admSha === bpSha) return { admitted: true, exact: false, projection_refreshed: true, latestBpQ, designRead, parsedBp: currBp };
  const baseRes = loadVerifiedBaselineBlueprint(paths, state, admSha);
  if (!baseRes.ok) return { admitted: false, exact: false, reason: baseRes.reason, latestBpQ, designRead, parsedBp: currBp };
  const eq = compareBlueprintBusinessEquivalence(baseRes.blueprint, currBp);
  return eq.equivalent
    ? { admitted: true, exact: false, equivalent_to_sha256: admSha, latestBpQ, designRead, parsedBp: currBp }
    : { admitted: false, exact: false, diff_paths: eq.diff_paths, reason: `蓝图改动超出纯工程元数据范围（${(eq.diff_paths ?? []).slice(0, 5).join('、') || eq.reason}）`, latestBpQ, designRead, parsedBp: currBp };
}

function findBaselineBlueprintBySha(id, targetBpSha) {
  return loadVerifiedBaselineBlueprint(id.paths, id.state, targetBpSha, { storySha: id.storySha });
}

function storyMatchesBusinessBasis(rec, id) {
  return Boolean(rec?.business_basis_key && rec.business_basis_key === id.businessBasisKey);
}

export function checkStoryReview(projectRoot, feature, identity = null) {
  const id = identity || computeReviewIdentity(projectRoot, feature), reviews = Array.isArray(id.state.reviews) ? id.state.reviews : [], problems = [];
  const storyReviews = selectReviewGroup(reviews, 'story_review'), latestSr = storyReviews.at(-1) ?? null;
  let effectiveTextKey = id.textKey, acceptedOnCurrent = [], curStory = null;
  let pendingStoryReview = null, stalePendingStoryReview = null, failedStoryReview = null, unresolvedFailedStoryReview = null;
  let blueprintReused = false, effectiveBlueprintSha = id.blueprintSha, effFigureAssets = id.figureAssets, reuseBlockReason = null;
  const missingArtifacts = [];
  const packPending = (r, rep, stale = false, figId = null) => {
    const failInfo = rep.exists && rep.header?.conclusion === 'fail' ? extractReportFailureSummary(id.paths.root, r) : null;
    return {
      task: r.task, report: r.report, round_id: r.round_id, report_present: rep.exists, report_status: rep.status, report_receivable: rep.receivable,
      ...(rep.exists && rep.header?.conclusion ? { pending_conclusion: rep.header.conclusion } : {}),
      ...(failInfo ? { blockers: failInfo.blockers, report_excerpt: failInfo.excerpt, attribution: figId ? FIGURE_FAIL_ATTRIBUTION(figId) : STORY_FAIL_ATTRIBUTION } : {}),
      ...(stale ? { contentKey: r.contentKey, textKey: r.textKey } : (rep.exists && !rep.receivable ? { report_note: rep.reason } : {})),
    };
  };

  const invalidatedLatest = Boolean(latestSr?.invalidated);
  if (latestSr) {
    if (latestSr.invalidated) {
      reuseBlockReason = `最新 Story 审查件（${latestSr.task}）已因首读失效撤销通过资格（${latestSr.invalidation_reason || '读序失效'}），尚未完成新独立复核；须执行 review --prepare --reader task --new`;
      missingArtifacts.push(`story_review（替代已失效任务 ${latestSr.task} 的新轮审查）`);
    } else if (!latestSr.received) {
      const sameTarget = latestSr.contentKey === id.textKey && latestSr.textKey === id.textKey;
      const rep = inspectStoryReportReceivability(id.paths, latestSr, { isFig: false, fallbackFigureIds: sameTarget ? (id.figs ?? []).map(f => f.id).filter(Boolean) : null });
      if (sameTarget) {
        pendingStoryReview = packPending(latestSr, rep, false);
        missingArtifacts.push(rep.exists ? `${latestSr.report}（${rep.receivable ? '报告已就绪待执行 --receive' : rep.reason}；pending task=${latestSr.task}, round=${latestSr.round_id ?? '?'}）` : `${latestSr.report}（pending task=${latestSr.task}, round=${latestSr.round_id ?? '?'}）`);
        reuseBlockReason = rep.receivable
          ? `存在可收件的最新 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}，report=${latestSr.report}），须先完成 review --receive，不得沿用旧通过结论`
          : `存在待处置的最新 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}，report=${latestSr.report}，当前报告状态=${rep.status}），请先核实原调用状态，不得沿用旧通过结论`;
      } else {
        stalePendingStoryReview = packPending(latestSr, rep, true);
        missingArtifacts.push(rep.receivable ? `旧待收任务 ${latestSr.task}（round=${latestSr.round_id ?? '?'}，历史报告已可收件，须先 review --receive 保存原结论，再审当前稿）` : `旧待收任务 ${latestSr.task}（round=${latestSr.round_id ?? '?'}，需核实原调用并 --new 撤回替代，再完成当前稿独立审查）`);
        reuseBlockReason = rep.receivable
          ? `原待收 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}）已有完整可收终稿，当前稿已变更；请先执行 review --receive 保存原结论，再对当前稿 --prepare`
          : `原待收 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}）对应旧稿/旧依据，当前正文或依据已变更（旧任务原件保留）；请核实原调用后使用 review --prepare --target story --new 替代并完成当前稿审查`;
      }
    } else {
      const latestRepSha = latestSr.report ? fileSha256(path.join(id.paths.root, ...latestSr.report.split('/'))) : null;
      const latestTaskSha = latestSr.task ? fileSha256(path.join(id.paths.root, ...latestSr.task.split('/'))) : null;
      if (latestSr.contentKey === id.textKey) {
        curStory = latestSr;
        acceptedOnCurrent = storyReviews.filter(r => r.contentKey === effectiveTextKey && r.received && !r.invalidated);
      } else if (!latestTaskSha || latestTaskSha !== latestSr.task_sha256) {
        reuseBlockReason = `最新 Story 审查任务 ${latestSr.task ?? '缺失'} 不存在或已被篡改，无法复用`;
        missingArtifacts.push(`${latestSr.task || 'story_review task'}（任务原件缺失或被篡改）`);
      } else if (!latestRepSha || latestRepSha !== latestSr.received.report_sha256) {
        reuseBlockReason = `最新 Story 审查报告 ${latestSr.report ?? '缺失'} 不存在或已被篡改，无法复用`;
        missingArtifacts.push(`${latestSr.report || 'story_review report'}（报告原件缺失或被篡改）`);
      } else if (latestSr.received.conclusion !== 'pass' || (latestSr.received.blocker_count ?? 0) > 0) {
        unresolvedFailedStoryReview = buildFailedReviewSummary(id.paths.root, latestSr, { historical: true });
        reuseBlockReason = `最新 Story 审查未通过（r${latestSr.round_id}，report=${latestSr.report}，conclusion=${latestSr.received.conclusion}, blocker_count=${latestSr.received.blocker_count ?? 0}${unresolvedFailedStoryReview.blockers.length ? `；阻断摘要：${unresolvedFailedStoryReview.blockers.join(' / ')}` : ''}），不得跨越重用更早通过结论；${STORY_FAIL_ATTRIBUTION}`;
      } else if (!storyMatchesBusinessBasis(latestSr, id)) {
        reuseBlockReason = '稿件、材料、人答、规则或知识在已有审查后已变动（business_basis_key 不一致），请重新完成 Story 独立审查';
      } else {
        const baseRes = findBaselineBlueprintBySha(id, latestSr.blueprint_sha256);
        const eq = baseRes.ok ? compareBlueprintBusinessEquivalence(baseRes.blueprint, id.blueprintDoc) : null;
        if (!baseRes.ok) reuseBlockReason = baseRes.reason;
        else if (eq.equivalent) {
          blueprintReused = true;
          effectiveTextKey = latestSr.textKey;
          effectiveBlueprintSha = latestSr.blueprint_sha256;
          acceptedOnCurrent = storyReviews.filter(r => r.contentKey === effectiveTextKey && r.received && !r.invalidated);
          curStory = latestSr;
          effFigureAssets = Object.fromEntries(Object.entries(id.figureAssets).map(([fid, a]) => [fid, { ...a, single_key: sha256Hex(canonicalJson([effectiveTextKey, fid, a.tree_sha256 || 'missing'])) }]));
        } else {
          reuseBlockReason = `蓝图改动超出纯工程元数据范围（${eq.diff_paths.slice(0, 5).join('、') || eq.reason}），须重新执行 Story 独立审查`;
        }
      }
    }
  }

  const unreviewed = [...reviews].reverse().find(r => r.kind === 'story_unreviewed' && r.contentKey === effectiveTextKey);
  const priorFail = storyReviews.some(r => !r.invalidated && r.received?.conclusion === 'fail');
  const stalePrior = !blueprintReused && storyReviews.some(r => r.received && !r.invalidated && r.textKey !== id.textKey);
  const reqSet = new Set(Object.entries(effFigureAssets).filter(([, a]) => a.present).map(([fid]) => fid));
  const mandatorySet = new Set();
  for (const r of acceptedOnCurrent) for (const fid of r.received.enhance_figures ?? []) { mandatorySet.add(fid); reqSet.add(fid); }
  for (const r of reviews) if (r.kind === 'figure_review' && r.figure_id && r.disposition !== 'withdrawn' && !r.received && !r.superseded && !r.invalidated) reqSet.add(r.figure_id);
  const mandatoryEnhanceFigures = [...mandatorySet].sort(), enhanceFigures = [...reqSet].sort();

  let status = 'blocked', enhancementFulfilled = true;
  const visualSummary = {}, pendingFigures = [], pendingFigureReviews = {}, stalePendingFigureReviews = {}, failedFigureReviews = {}, unresolvedFailedFigureReviews = {};
  const failFig = (fid, problem, artifact = null) => { enhancementFulfilled = false; pendingFigures.push(fid); if (artifact) missingArtifacts.push(artifact); problems.push(problem); };

  if (curStory) {
    const storyTaskSha = curStory.task ? fileSha256(path.join(id.paths.root, ...curStory.task.split('/'))) : null;
    const storyRepSha = curStory.report ? fileSha256(path.join(id.paths.root, ...curStory.report.split('/'))) : null;
    if (curStory.task_sha256 && (!storyTaskSha || storyTaskSha !== curStory.task_sha256)) {
      missingArtifacts.push(`${curStory.task ?? 'story_review task'}（任务原件缺失或被篡改）`);
      problems.push(`当前版 Story 审查任务原件 ${curStory.task ?? '缺失'} 不存在或已被篡改（请恢复原件或执行 review --prepare --target story --new）`);
    } else if (!storyRepSha || storyRepSha !== curStory.received.report_sha256) {
      missingArtifacts.push(`${curStory.report ?? 'story_review report'}（报告原件缺失或被篡改）`);
      problems.push(`当前版 Story 审查报告原件 ${curStory.report ?? '缺失'} 不存在或已被篡改（磁盘 SHA 与收件记录不符）`);
    } else if (curStory.received.conclusion !== 'pass' || curStory.received.blocker_count > 0) {
      failedStoryReview = buildFailedReviewSummary(id.paths.root, curStory, { historical: false });
      problems.push(`当前版 Story 审查未通过（r${curStory.round_id}，report=${curStory.report}，conclusion=${curStory.received.conclusion}, blocker_count=${curStory.received.blocker_count}${failedStoryReview.blockers.length ? `；阻断摘要：${failedStoryReview.blockers.join(' / ')}` : ''}）；${STORY_FAIL_ATTRIBUTION}`);
    } else {
      status = 'pass';
      for (const fid of enhanceFigures) {
        const asset = effFigureAssets[fid];
        const ev = evaluateFigureReviewRound(id.paths.root, reviews, {
          figureId: fid, assetTreeSha: asset?.present ? asset.tree_sha256 : null,
          sourceSha: asset?.inputs?.source?.sha256 ?? null, effectiveTextKey, singleKey: asset?.present ? asset.single_key : null,
        });
        const priorFigFail = ev.state !== 'ready' && ev.state !== 'failed' ? latestReceivedFigureFail(reviews, fid) : null;
        if (priorFigFail) {
          unresolvedFailedFigureReviews[fid] = buildFailedReviewSummary(id.paths.root, priorFigFail, { figureId: fid, historical: true });
        }
        if (ev.state === 'pending' || ev.state === 'stale-pending') {
          const r = ev.round, rep = inspectStoryReportReceivability(id.paths, r, { isFig: true }), isStale = ev.state === 'stale-pending';
          const packed = packPending(r, rep, isStale, fid);
          if (isStale) stalePendingFigureReviews[fid] = packed;
          else pendingFigureReviews[fid] = packed;
          const failTxt = packed.pending_conclusion === 'fail'
            ? `（含实质否决，report=${r.report}${packed.blockers?.length ? `；阻断：${packed.blockers.join(' / ')}` : ''}；${FIGURE_FAIL_ATTRIBUTION(fid)}）`
            : '';
          const art = isStale
            ? (rep.receivable ? `旧待收单图任务 ${r.task}（figure=${fid}, round=${r.round_id ?? '?'}，历史报告 ${r.report} 已可收件，须先 review --receive 保存原结论）` : `旧待收单图任务 ${r.task}（figure=${fid}, round=${r.round_id ?? '?'}，report=${r.report}，状态=${rep.status}）`)
            : (rep.exists ? `${r.report}（${rep.receivable ? '报告已就绪待执行 --receive' : rep.reason}；pending figure task=${r.task}, round=${r.round_id ?? '?'}）` : `${r.report}（pending figure task=${r.task}, round=${r.round_id ?? '?'}）`);
          const prob = isStale
            ? (rep.receivable ? `增强图 ${fid} 存在已可收件的旧复核任务（${r.task}，round=${r.round_id ?? '?'}，report=${r.report}），请先执行 review --receive 保存原结论后再核当前资产${failTxt}` : `增强图 ${fid} 存在未收复核任务（${r.task}，round=${r.round_id ?? '?'}，report=${r.report}，状态=${rep.status}：${rep.reason}）${failTxt}，须保留原报告与缺口并按规程处置后才能核验、撤销或复用当前资产`)
            : (rep.receivable ? `必做增强图 ${fid} 存在可收件的独立复核任务（${r.task}），须先执行 review --receive${failTxt}` : `必做增强图 ${fid} 存在待处置独立复核任务（${r.task}，报告状态=${rep.status}：${rep.reason}）${failTxt}`);
          failFig(fid, prob, art);
        } else if (!asset) failFig(fid, `必做增强图 ${fid} 不再存在于正文正式图`, `formal figure ${fid} in AR/story.md`);
        else if (!asset.present) failFig(fid, `必做增强图 ${fid} 缺少 SVG 资产 AR/figures/${fid}.svg`, `${id.paths.featureRel}/AR/figures/${fid}.svg`);
        else if (!asset.check?.ok) failFig(fid, `必做增强图 ${fid} 未通过 SVG 安全检查：${(asset.check?.issues ?? []).join('；')}`);
        else if (ev.state === 'task-tampered') failFig(fid, `必做增强图 ${fid} 复核任务原件 ${ev.round.task ?? '缺失'} 不存在或已被篡改（请恢复原件或重派单图复核）`, `${ev.round.task ?? `figure_review:${fid} task`}（任务原件缺失或被篡改）`);
        else if (ev.state === 'report-tampered') failFig(fid, `必做增强图 ${fid} 复核报告原件 ${ev.round.report ?? '缺失'} 不存在或已被篡改`, `${ev.round.report ?? `figure_review:${fid} report`}（复核报告缺失或被篡改）`);
        else if (ev.state === 'failed') {
          failedFigureReviews[fid] = buildFailedReviewSummary(id.paths.root, ev.round, { figureId: fid, historical: false });
          failFig(fid, `必做增强图 ${fid} 复核未通过（r${ev.round.round_id}，report=${ev.round.report}，conclusion=${ev.round.received.conclusion}${failedFigureReviews[fid].blockers.length ? `；阻断摘要：${failedFigureReviews[fid].blockers.join(' / ')}` : ''}）；${FIGURE_FAIL_ATTRIBUTION(fid)}`);
        } else if (ev.state !== 'ready') {
          const priorFailNote = priorFigFail ? `；存在未闭环原否决报告 ${priorFigFail.report}${unresolvedFailedFigureReviews[fid]?.blockers?.length ? `（阻断：${unresolvedFailedFigureReviews[fid].blockers.join(' / ')}）` : ''}，${FIGURE_FAIL_ATTRIBUTION(fid)}` : '';
          failFig(fid, `必做增强图 ${fid} 缺少当前资产的独立复核（single_key=${asset.single_key.slice(0, 12)}${priorFailNote}）`, `figure_review:${fid}（缺少单图独立复核，single_key=${asset.single_key.slice(0, 12)}）`);
        } else visualSummary[fid] = { visual_verification: ev.round.received.visual_verification, ...(ev.round.received.viewed_artifact ? { viewed_artifact: ev.round.received.viewed_artifact } : {}), report: ev.round.report, report_sha256: ev.round.received.report_sha256 };
      }
      if (!enhancementFulfilled) status = 'blocked';
    }
  } else if (unreviewed && !invalidatedLatest && !pendingStoryReview && !storyReviews.some(r => !r.received) && !storyReviews.some(r => r.invalidated) && !priorFail && !stalePrior && enhanceFigures.length === 0) {
    const svgBad = Object.entries(effFigureAssets).filter(([, a]) => a.present && !a.check?.ok).map(([fid, a]) => `图 ${fid} 安检未过：${(a.check?.issues ?? []).join('；')}`);
    if (svgBad.length) problems.push(...svgBad); else status = 'unreviewed';
  } else {
    const latestReceivedSr = [...storyReviews].reverse().find(r => r.received && !r.invalidated && !r.superseded) ?? null;
    const latestReceivedFailSr = latestReceivedSr && latestReceivedSr !== curStory && (latestReceivedSr.received.conclusion !== 'pass' || (latestReceivedSr.received.blocker_count ?? 0) > 0)
      ? latestReceivedSr : null;
    if (!unresolvedFailedStoryReview && latestReceivedFailSr) {
      unresolvedFailedStoryReview = buildFailedReviewSummary(id.paths.root, latestReceivedFailSr, { historical: true });
    }
    if (reuseBlockReason) {
      problems.push(reuseBlockReason);
      if (unresolvedFailedStoryReview && !reuseBlockReason.includes(unresolvedFailedStoryReview.report)) {
        problems.push(`尚未处理的原审查否决报告 ${unresolvedFailedStoryReview.report}（r${unresolvedFailedStoryReview.round_id}，blocker_count=${unresolvedFailedStoryReview.blocker_count}${unresolvedFailedStoryReview.blockers.length ? `；阻断摘要：${unresolvedFailedStoryReview.blockers.join(' / ')}` : ''}）；${STORY_FAIL_ATTRIBUTION}`);
      }
    } else if (enhanceFigures.length > 0) {
      missingArtifacts.push(`story_review（含增强图 ${enhanceFigures.join('、')} 的当前版全文审查）`);
      problems.push(`已有增强 SVG（${enhanceFigures.join('、')}），须完成当前版全文及单图独立复核`);
      if (unresolvedFailedStoryReview) {
        problems.push(`尚未处理的原审查否决报告 ${unresolvedFailedStoryReview.report}（r${unresolvedFailedStoryReview.round_id}，blocker_count=${unresolvedFailedStoryReview.blocker_count}${unresolvedFailedStoryReview.blockers.length ? `；阻断摘要：${unresolvedFailedStoryReview.blockers.join(' / ')}` : ''}）；${STORY_FAIL_ATTRIBUTION}`);
      }
    } else {
      missingArtifacts.push(`story_review（当前版全文审查，textKey=${effectiveTextKey.slice(0, 12)}）`);
      if (unresolvedFailedStoryReview) {
        problems.push(`尚未处理的原审查否决报告 ${unresolvedFailedStoryReview.report}（r${unresolvedFailedStoryReview.round_id}，blocker_count=${unresolvedFailedStoryReview.blocker_count}${unresolvedFailedStoryReview.blockers.length ? `；阻断摘要：${unresolvedFailedStoryReview.blockers.join(' / ')}` : ''}）；${STORY_FAIL_ATTRIBUTION}`);
      } else {
        problems.push(stalePrior ? '稿件或材料在已有审查后已变动（textKey 已变更），请重新完成 Story 独立审查' : priorFail ? '前版 Story 审查有未关闭阻断（fail），不得跳过复核' : '缺少当前版 Story 独立审查（可运行 review --prepare 或确无独立读者时 --reader unavailable）');
      }
    }
  }
  for (const [fid, a] of Object.entries(effFigureAssets)) {
    if (a.present && !a.check?.ok && !enhanceFigures.includes(fid)) problems.push(`AR/figures/${fid}.svg 安检未过：${(a.check?.issues ?? []).join('；')}`);
  }
  return {
    ok: true, deliverable: problems.length === 0 && (status === 'pass' || status === 'unreviewed') && enhancementFulfilled,
    status, textKey: effectiveTextKey, contentKey: effectiveTextKey,
    blueprint_reused: blueprintReused, effective_blueprint_sha256: effectiveBlueprintSha,
    enhancement_fulfilled: enhancementFulfilled, enhance_figures: enhanceFigures, mandatory_enhance_figures: mandatoryEnhanceFigures, pending_figures: pendingFigures,
    ...(Object.keys(pendingFigureReviews).length ? { pending_figure_reviews: pendingFigureReviews } : {}),
    ...(Object.keys(stalePendingFigureReviews).length ? { stale_pending_figure_reviews: stalePendingFigureReviews } : {}),
    ...(Object.keys(failedFigureReviews).length ? { failed_figure_reviews: failedFigureReviews } : {}),
    ...(Object.keys(unresolvedFailedFigureReviews).length ? { unresolved_failed_figure_reviews: unresolvedFailedFigureReviews } : {}),
    ...(pendingStoryReview ? { pending_story_review: pendingStoryReview } : {}),
    ...(stalePendingStoryReview ? { stale_pending_story_review: stalePendingStoryReview } : {}),
    ...(failedStoryReview ? { failed_story_review: failedStoryReview } : {}),
    ...(unresolvedFailedStoryReview ? { unresolved_failed_story_review: unresolvedFailedStoryReview } : {}),
    ...(missingArtifacts.length ? { missing_artifacts: [...new Set(missingArtifacts)] } : {}),
    visual_verification: visualSummary,
    ...(Object.values(visualSummary).some(v => v.visual_verification === 'source_only') ? { visual_benefit_pending: true } : {}),
    story_review: curStory ? { task: curStory.task, report: curStory.report, ...curStory.received } : (unreviewed || null),
    figureAssets: Object.fromEntries(Object.entries(effFigureAssets).map(([k, v]) => [k, { present: v.present, svg_sha256: v.svg_sha256, tree_sha256: v.tree_sha256, single_key: v.single_key, ...(v.deps?.length ? { deps: v.deps } : {}) }])),
    problems,
  };
}

export function registrationSignature(id, rev) {
  return sha256Hex(canonicalJson({
    story_sha256: id.storySha,
    blueprint_revision: id.blueprintRev,
    blueprint_sha256: id.blueprintSha,
    projection_sha256: id.projectionSha,
    textKey: rev.textKey,
    figureAssets: rev.figureAssets,
    review_status: rev.status,
    story_report: rev.story_review?.report ?? null,
    story_report_sha256: rev.story_review?.report_sha256 ?? null,
    enhance_figures: rev.enhance_figures ?? [],
    visual_verification: rev.visual_verification ?? {},
  }));
}

export function isRegistrationCurrent(paths, st, id, rev) {
  if (!rev?.deliverable || !st?.story?.registered_at) return false;
  const matchesCurrentBp = st.story.blueprint_revision === id.blueprintRev
    && st.story.blueprint_sha256 === id.blueprintSha
    && (!st.story.projection_sha256 || st.story.projection_sha256 === id.projectionSha);
  let matchesReusedBp = false;
  if (!matchesCurrentBp && rev.blueprint_reused) {
    if (st.story.blueprint_sha256 === rev.effective_blueprint_sha256) {
      matchesReusedBp = true;
    } else if (st.story.review?.blueprint_sha256 === rev.effective_blueprint_sha256 && st.story.blueprint_sha256) {
      const baseReg = loadVerifiedBaselineBlueprint(paths, st, st.story.blueprint_sha256, { storySha: id.storySha });
      if (baseReg.ok && compareBlueprintBusinessEquivalence(baseReg.blueprint, id.blueprintDoc).equivalent) {
        matchesReusedBp = true;
      }
    }
  }
  if (!matchesCurrentBp && !matchesReusedBp) return false;
  const sigInput = matchesCurrentBp
    ? id
    : { ...id, blueprintRev: st.story.blueprint_revision, blueprintSha: st.story.blueprint_sha256, projectionSha: st.story.projection_sha256 };
  const regSig = registrationSignature(sigInput, rev);
  if (st.story.registration_sha256 && st.story.registration_sha256 !== regSig) return false;
  const sameFields = st.story.story_sha256 === id.storySha
    && st.story.textKey === rev.textKey
    && canonicalJson(st.story.figureAssets ?? {}) === canonicalJson(rev.figureAssets)
    && (st.story.review?.status ?? null) === rev.status
    && (st.story.review?.report ?? null) === (rev.story_review?.report ?? null)
    && (st.story.review?.report_sha256 ?? null) === (rev.story_review?.report_sha256 ?? null)
    && canonicalJson(st.story.review?.visual_verification ?? {}) === canonicalJson(rev.visual_verification ?? {});
  const baseManifest = st.story.baseline?.path ? path.join(paths.root, ...String(st.story.baseline.path).split('/'), 'manifest.json') : null;
  if (!sameFields || !baseManifest || !fs.existsSync(baseManifest)) return false;
  let mf = null;
  try { mf = JSON.parse(fs.readFileSync(baseManifest, 'utf-8').replace(/^\uFEFF/, '')); } catch { return false; }
  return Boolean(mf && mf.story_sha256 === st.story.story_sha256 && mf.blueprint_sha256 === st.story.blueprint_sha256);
}

export function inspectStoryQualificationReadOnly(paths, state, preloaded = null) {
  const bpSha = preloaded?.bpSha ?? (fs.existsSync(paths.blueprintPath) ? `sha256:${sha256Hex(fs.readFileSync(paths.blueprintPath))}` : null);
  const projSha = preloaded?.projSha ?? (fs.existsSync(paths.reviewProjectionPath) ? sha256Hex(fs.readFileSync(paths.reviewProjectionPath)) : null);
  let curStorySha = null, can = null;
  if (fs.existsSync(paths.storyPath)) {
    can = canonicalStoryBytes(paths.featureRoot);
    const canonicalText = String(can?.text ?? fs.readFileSync(paths.storyPath, 'utf-8')).replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
    curStorySha = sha256Hex(Buffer.from(canonicalText, 'utf8'));
  }
  let identity = null, rev = null, regCurrent = false;
  try {
    if (curStorySha) {
      identity = computeReviewIdentity(paths.root, paths.feature, {
        preloaded: {
          state, can, curStorySha, bpSha, projSha,
          ...(preloaded?.bpDoc ? { bpDoc: preloaded.bpDoc } : {}),
          ...(preloaded?.admission ? { admission: preloaded.admission } : {}),
        },
      });
      rev = checkStoryReview(paths.root, paths.feature, identity);
      regCurrent = isRegistrationCurrent(paths, state, identity, rev);
    }
  } catch (e) {
    if (!(e instanceof GateError)) throw e;
  }
  const adoptedCheck = resolveAdoptedMaterials(paths.root, paths.feature, {
    designRead: preloaded?.admission?.designRead ?? null,
    storyText: can?.text ?? null,
  });
  return { bpSha, projSha, curStorySha, identity, rev, regCurrent, adoptedGaps: adoptedCheck.adopted_gaps ?? [] };
}
