/**
 * S04 Story 独立审查收件与单图增强复核（纯 schema: 1 `state.json`，两级键 `textKey` / `contentKey`）。
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { atomicWriteJson, canonicalJson, resolveProjectPaths, reviewAnswersSubset, sha256Hex } from './next-driver.mjs';
import { GateError, isBlueprintWorkingDraftCurrentForRound, loadStateSafe, nowIso, posix, readJsonStrict } from './gates.mjs';
import { canonicalStoryBytes, figureAssetInfo, formalFigures, switchView } from './figures.mjs';
import { chapterSpan, pendingChapters, ZONE_BEGIN, ZONE_END } from './story-doc.mjs';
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

const CH1_PATH_GUIDANCE = '沿同一条主路径找到用户第一次能看到的变化，再找到能确认目标达成的依据。两者不同就写清中间还要等什么。若实际一次完成，写出这一次结果。';
const AUTHORING_FORMULA = '从读者要做的动作写起。用图画出交接和回流，条件及精确值进表，并列项用列表，短句交代理由。把每个长段和长单元格拆回相应的动作，保全例外、否定与权限。沿正式图走一遍，若读者会在交叉处跟错人、条件或去向，按同一关系重排为同 ID SVG。';
const OUTCOME_KINDS = ['success', 'rejected', 'partial_side_effect', 'unknown_timeout'];

function cleanScalar(val, maxLen = 0) {
  if (val === null || val === undefined || typeof val === 'boolean' || typeof val === 'object') return '';
  const s = String(val).replace(/\s+/g, ' ').trim();
  return maxLen > 0 && s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
}

function firstText(val, keys = ['prose', 'statement', 'summary', 'description', 'title', 'label', 'name', 'text', 'expected_result', 'expected_behavior', 'visible_result', 'rationale', 'reason', 'meaning']) {
  const s = cleanScalar(val);
  if (s) return s;
  if (!isPlainObj(val)) return '';
  for (const k of keys) {
    const picked = cleanScalar(val[k]);
    if (picked) return picked;
  }
  return '';
}

function joinUnique(items, sep = '；') {
  return [...new Set((items ?? []).map(x => cleanScalar(x)).filter(Boolean))].join(sep);
}

function listText(val, itemBuilder = item => firstText(item)) {
  if (val === null || val === undefined) return [];
  const arr = Array.isArray(val) ? val : [val];
  return [...new Set(arr.map(itemBuilder).map(x => cleanScalar(x)).filter(Boolean))];
}

function normalizeDesignViews(bp) {
  const dv = bp?.design_views;
  if (Array.isArray(dv)) return dv.filter(isPlainObj);
  if (isPlainObj(dv)) {
    return Object.entries(dv)
      .filter(([, v]) => isPlainObj(v))
      .map(([k, v]) => ({ view_id: v.view_id || k, ...v }));
  }
  return [];
}

function findDesignView(bp, viewId) {
  const dv = bp?.design_views;
  if (Array.isArray(dv)) return dv.find(v => v?.view_id === viewId) ?? null;
  if (isPlainObj(dv)) {
    if (isPlainObj(dv[viewId])) return { view_id: viewId, ...dv[viewId] };
    for (const [k, v] of Object.entries(dv)) {
      if (isPlainObj(v) && (v.view_id || k) === viewId) return { view_id: v.view_id || k, ...v };
    }
  }
  return null;
}

function canonicalOutcomeKind(raw) {
  const k = cleanScalar(raw).toLowerCase();
  if (k === 'success' || k === 'succeeded') return 'success';
  if (k === 'rejected' || k === 'failed' || k === 'fail') return 'rejected';
  if (k === 'partial_side_effect' || k === 'partial_effect' || k === 'partial') return 'partial_side_effect';
  if (k === 'unknown_timeout' || k === 'unknown') return 'unknown_timeout';
  return cleanScalar(raw) || 'unknown_kind';
}

function formatOutcomeBranch(o) {
  const kind = o.kind;
  if (o.scalarText) return `${kind}: ${o.scalarText}`;
  const head = o.applicability ? `${kind}(${o.applicability})` : kind;
  const parts = [];
  if (o.visible_result) parts.push(o.visible_result);
  else if (o.inapplicable_reason) parts.push(`不适用=${o.inapplicable_reason}`);
  if (o.allowed_actions?.length) parts.push(`允许=${o.allowed_actions.join(' / ')}`);
  if (o.forbidden_actions?.length) parts.push(`禁止=${o.forbidden_actions.join(' / ')}`);
  if (o.recovery_owner) parts.push(`恢复方=${o.recovery_owner}`);
  if (o.recovery_action) parts.push(`恢复动作=${o.recovery_action}`);
  if (o.authority_source) parts.push(`权威=${o.authority_source}`);
  return parts.length ? `${head}: ${parts.join('；')}` : head;
}

function normalizeOutcomeItem(rawKind, val) {
  const kind = canonicalOutcomeKind(rawKind);
  const scalarText = cleanScalar(val);
  if (scalarText) return { kind, scalarText };
  if (!isPlainObj(val)) return { kind };
  return {
    kind,
    applicability: cleanScalar(val.applicability),
    visible_result: firstText(val, ['visible_result', 'expected_result', 'user_action', 'summary', 'description']),
    inapplicable_reason: cleanScalar(val.inapplicable_reason),
    allowed_actions: listText(val.allowed_actions),
    forbidden_actions: listText(val.forbidden_actions ?? val.prohibited_actions),
    recovery_owner: firstText(val, ['recovery_owner', 'known_by', 'owner']),
    recovery_action: cleanScalar(val.recovery_action),
    authority_source: cleanScalar(val.authority_source),
  };
}

function extractCanonicalOutcomeGroups(bp) {
  const groups = new Map();
  const addOutcome = (owner, loc, opId, flowRef, authorityRef, item) => {
    const key = `${owner}\0${opId}`;
    if (!groups.has(key)) {
      groups.set(key, { owner, loc, operation_id: opId, flow_ref: flowRef || '', authority_ref: authorityRef || '', outcomes: [] });
    }
    groups.get(key).outcomes.push(item);
  };
  const ingestMount = (owner, loc, fallbackOpId, flowRef, oo) => {
    if (!oo) return;
    if (Array.isArray(oo)) {
      oo.forEach((opEntry, idx) => {
        if (!isPlainObj(opEntry)) return;
        if (Array.isArray(opEntry.outcomes)) {
          const opId = cleanScalar(opEntry.operation_id || opEntry.operation || fallbackOpId || `op#${idx + 1}`);
          const auth = cleanScalar(opEntry.authority_ref);
          opEntry.outcomes.forEach((sub, sIdx) => {
            if (isPlainObj(sub)) addOutcome(owner, loc, opId, flowRef, auth, normalizeOutcomeItem(sub.kind || sub.state || sub.status || `state#${sIdx + 1}`, sub));
          });
        } else {
          const opId = cleanScalar(opEntry.operation_id || opEntry.operation || fallbackOpId || `op#${idx + 1}`);
          addOutcome(owner, loc, opId, flowRef, cleanScalar(opEntry.authority_ref), normalizeOutcomeItem(opEntry.kind || opEntry.state || opEntry.status || opEntry.outcome || `state#${idx + 1}`, opEntry));
        }
      });
    } else if (isPlainObj(oo)) {
      const opId = cleanScalar(fallbackOpId || owner);
      for (const [rawKind, val] of Object.entries(oo)) {
        addOutcome(owner, loc, opId, flowRef, '', normalizeOutcomeItem(rawKind, val));
      }
    }
  };

  for (const [i, c] of (bp?.contracts ?? []).entries()) {
    if (!isPlainObj(c) || c.operation_outcomes === undefined) continue;
    const owner = c.contract_id ? `contract:${c.contract_id}` : `contracts[${i}]`;
    const fallbackOp = cleanScalar(c.operation?.operation_id ?? c.operation);
    ingestMount(owner, `contracts[${i}]`, fallbackOp, '', c.operation_outcomes);
  }
  const rtView = findDesignView(bp, 'runtime');
  for (const [i, f] of (rtView?.runtime_data_flows ?? []).entries()) {
    const flowId = cleanScalar(f?.flow_id || i);
    for (const [j, m] of (f?.mutations ?? []).entries()) {
      if (!isPlainObj(m) || m.operation_outcomes === undefined) continue;
      const mutId = cleanScalar(m.mutation_id || j);
      const owner = `view:runtime/flow:${flowId}#${mutId}`;
      ingestMount(owner, `view:runtime/flow:${flowId}`, mutId, `view:runtime/flow:${flowId}`, m.operation_outcomes);
    }
  }
  for (const [i, d] of (bp?.decisions_and_gaps?.decisions ?? []).entries()) {
    if (!isPlainObj(d) || d.operation_outcomes === undefined) continue;
    const owner = d.decision_id ? `decision:${d.decision_id}` : `decisions[${i}]`;
    ingestMount(owner, owner, d.decision_id || owner, cleanScalar(d.target_ref), d.operation_outcomes);
  }

  const orderIndex = kind => {
    const idx = OUTCOME_KINDS.indexOf(kind);
    return idx >= 0 ? idx : OUTCOME_KINDS.length;
  };
  return [...groups.values()]
    .sort((a, b) => a.owner.localeCompare(b.owner) || a.operation_id.localeCompare(b.operation_id))
    .map(g => ({
      ...g,
      outcomes: [...g.outcomes].sort((a, b) => orderIndex(a.kind) - orderIndex(b.kind)),
    }));
}

function collectAcceptanceItems(bp) {
  const criteria = [], boundaries = [], performance = [];
  const ingestSection = (acc, loc) => {
    if (!isPlainObj(acc)) return;
    const formatItem = (it, kind) => {
      const scalar = cleanScalar(it);
      if (scalar) return `${loc ? `[${loc}] ` : ''}${scalar}`;
      if (!isPlainObj(it)) return '';
      const id = cleanScalar(it.id || it.ac_id || it.bd_id || it.pf_id);
      const body = joinUnique([
        firstText(it, ['description', 'title', 'summary', 'statement', 'condition']),
        firstText(it, ['expected_result', 'expected_behavior', 'expected', 'criterion', 'pass_condition']),
      ], ' -> ');
      const prefix = id || kind;
      return `${prefix}: ${body || cleanScalar(it.ut_focus) || cleanScalar(it.device_focus)}${loc ? ` (${loc})` : ''}`.trim();
    };
    for (const it of (Array.isArray(acc.criteria) ? acc.criteria : (acc.criteria ? [acc.criteria] : []))) {
      const s = formatItem(it, 'AC');
      if (s) criteria.push(s);
    }
    for (const it of (Array.isArray(acc.boundaries) ? acc.boundaries : (acc.boundaries ? [acc.boundaries] : []))) {
      const s = formatItem(it, 'BD');
      if (s) boundaries.push(s);
    }
    for (const it of (Array.isArray(acc.performance) ? acc.performance : (acc.performance ? [acc.performance] : []))) {
      const s = formatItem(it, 'PF');
      if (s) performance.push(s);
    }
  };
  for (const v of normalizeDesignViews(bp)) {
    const vid = cleanScalar(v.view_id);
    if (v.acceptance) ingestSection(v.acceptance, vid ? `view:${vid}` : '');
    for (const n of (v.nodes ?? [])) {
      if (n?.acceptance) ingestSection(n.acceptance, vid && n.node_id ? `view:${vid}/node:${n.node_id}` : '');
    }
    for (const f of (v.runtime_data_flows ?? [])) {
      if (f?.acceptance) ingestSection(f.acceptance, vid && f.flow_id ? `view:${vid}/flow:${f.flow_id}` : '');
    }
  }
  if (Array.isArray(bp?.acceptance)) {
    for (const it of bp.acceptance) ingestSection({ criteria: [it] }, 'blueprint');
  } else if (isPlainObj(bp?.acceptance)) {
    ingestSection(bp.acceptance, 'blueprint');
  }
  return { criteria: [...new Set(criteria)], boundaries: [...new Set(boundaries)], performance: [...new Set(performance)] };
}

function formatFailureRecoveryItem(fr, loc) {
  const s = cleanScalar(fr);
  if (s) return loc ? `[${loc}] ${s}` : s;
  if (!isPlainObj(fr)) return '';
  const body = joinUnique([
    fr.condition && `条件=${cleanScalar(fr.condition)}`,
    firstText(fr, ['owner', 'recovery_owner']) && `责任方=${firstText(fr, ['owner', 'recovery_owner'])}`,
    firstText(fr, ['action', 'handling', 'recovery_action', 'summary', 'description']),
    fr.retry && `重试=${firstText(fr.retry)}`,
    fr.fallback && `降级=${firstText(fr.fallback)}`,
    fr.compensation && `补偿=${firstText(fr.compensation)}`,
  ]);
  return body ? (loc ? `[${loc}] ${body}` : body) : '';
}

function extractBlueprintChapterLeads(bp, contractChapters, ctx) {
  const rs = isPlainObj(bp?.review_summary) ? bp.review_summary : {};
  const views = normalizeDesignViews(bp);
  const logicalView = findDesignView(bp, 'logical');
  const scenariosView = findDesignView(bp, 'scenarios');
  const runtimeView = findDesignView(bp, 'runtime');
  const devView = findDesignView(bp, 'development');
  const deployView = findDesignView(bp, 'deployment');

  const runtimeFlows = Array.isArray(runtimeView?.runtime_data_flows) ? runtimeView.runtime_data_flows : [];
  const contracts = Array.isArray(bp?.contracts) ? bp.contracts : [];
  const relations = Array.isArray(bp?.relations) ? bp.relations : [];
  const providers = Array.isArray(bp?.providers) ? bp.providers : [];
  const decisions = Array.isArray(bp?.decisions_and_gaps?.decisions) ? bp.decisions_and_gaps.decisions : [];
  const dataDomains = Array.isArray(bp?.data_domains) ? bp.data_domains : [];
  const storyDetails = Array.isArray(bp?.story_details) ? bp.story_details : [];
  const qualityAttrs = Array.isArray(bp?.quality_attributes) ? bp.quality_attributes : [];
  const scopeItems = Array.isArray(bp?.discovery?.inputs?.current_scope_items) ? bp.discovery.inputs.current_scope_items : [];
  const reqTrace = Array.isArray(bp?.discovery?.requirement_traceability)
    ? bp.discovery.requirement_traceability
    : (Array.isArray(bp?.requirement_traceability) ? bp.requirement_traceability : []);

  const acc = collectAcceptanceItems(bp);
  const outcomeGroups = extractCanonicalOutcomeGroups(bp);
  const appLens = isPlainObj(bp?.app_lens) ? bp.app_lens : {};

  const adoptedLocators = ctx.adoptedMaterials.map(m => `${m.id}@v${m.version}(${m.readingPath || m.draftPath || m.sourcePath})`);
  const reqTraceLines = reqTrace.map((t) => {
    if (!isPlainObj(t)) return cleanScalar(t);
    const id = cleanScalar(t.item_id || t.req_id || t.id);
    const src = cleanScalar(t.source_ref);
    const refs = listText(t.blueprint_refs).join(' / ');
    const sum = firstText(t, ['summary', 'description', 'title']);
    return [id, sum, src && `src=${src}`, refs && `refs=${refs}`].filter(Boolean).join(': ');
  }).filter(Boolean);

  const flowLocators = runtimeFlows
    .map(f => (f?.flow_id ? `view:runtime/flow:${f.flow_id}${firstText(f, ['title', 'name']) ? `(${firstText(f, ['title', 'name'])})` : ''}` : ''))
    .filter(Boolean);
  const scenarioLocators = (scenariosView?.nodes ?? [])
    .map(n => (n?.node_id ? `view:scenarios/node:${n.node_id}${firstText(n, ['label', 'title']) ? `(${firstText(n, ['label', 'title'])})` : ''}` : ''))
    .filter(Boolean);

  const buildCh1 = () => {
    const leads = [];
    const bgText = joinUnique([cleanScalar(rs.background), cleanScalar(rs.positioning), firstText(rs.summary)]);
    if (bgText) leads.push(`背景与定位：${bgText}`);
    const probText = firstText(rs.problem);
    if (probText) leads.push(`问题：${probText}`);
    const goalTexts = listText(rs.goals, (g) => {
      if (!isPlainObj(g)) return cleanScalar(g);
      const gid = cleanScalar(g.goal_id || g.id);
      const stmt = firstText(g, ['statement', 'summary', 'description', 'title']);
      const measures = listText(g.success_measures).join(' / ');
      return [gid && `${gid}:`, stmt, measures && `[${measures}]`].filter(Boolean).join(' ');
    });
    if (goalTexts.length) leads.push(`目标：${goalTexts.join('；')}`);
    const inScopeTexts = [...listText(rs.in_scope), ...listText(scopeItems, s => firstText(s, ['summary', 'title', 'item_id']))];
    if (inScopeTexts.length) leads.push(`变更范围：${joinUnique(inScopeTexts)}`);
    if (adoptedLocators.length || reqTraceLines.length) {
      leads.push(`采用原件与追溯定位：${joinUnique([...adoptedLocators, ...reqTraceLines])}`);
    }
    const successHits = [];
    for (const g of outcomeGroups) {
      const succ = g.outcomes.find(o => o.kind === 'success' && o.applicability !== 'not_applicable');
      if (succ) {
        const flowTag = g.flow_ref || g.owner;
        successHits.push(`${g.operation_id}[${flowTag}]: ${formatOutcomeBranch(succ)}`);
      }
    }
    if (successHits.length) {
      const flowRefs = flowLocators.length ? `（主路径定位：${flowLocators.join(' / ')}）` : '';
      leads.push(`最早可见反馈（success）${flowRefs}：${successHits.join('；')}`);
    } else if (flowLocators.length || scenarioLocators.length || adoptedLocators.length) {
      const grouped = joinUnique([...scenarioLocators, ...flowLocators, ...adoptedLocators, ctx.answers.length ? ctx.answersLocator : '']);
      leads.push(`主路径同版分组（未指定唯一 success 分支，按同一使用者与意图核对）：${grouped}`);
    }
    const completionItems = [...acc.boundaries, ...acc.criteria];
    if (completionItems.length) leads.push(`完成边界：${joinUnique(completionItems)}`);
    return leads;
  };

  const buildCh2 = () => {
    const leads = [];
    const domainLines = dataDomains.map((d) => {
      if (!isPlainObj(d)) return cleanScalar(d);
      const id = cleanScalar(d.data_domain_id || d.id);
      const label = cleanScalar(d.label || d.title);
      const details = joinUnique([
        d.usage && `用途=${cleanScalar(d.usage)}`,
        d.retention && `寿命=${cleanScalar(d.retention)}`,
        d.isolation && `隔离=${cleanScalar(d.isolation)}`,
        d.cleanup && `清理=${cleanScalar(d.cleanup)}`,
      ]);
      return `${id}${label ? `(${label})` : ''}${details ? `: ${details}` : ''}`;
    }).filter(Boolean);
    if (domainLines.length) leads.push(`数据域与寿命/口径：${domainLines.join('；')}`);

    const contractTerms = contracts.map((c) => {
      if (!isPlainObj(c)) return '';
      const cid = cleanScalar(c.contract_id);
      const opId = cleanScalar(c.operation?.operation_id ?? c.operation);
      const respFields = (c.response_dto?.fields ?? [])
        .map(f => (f?.field_id ? `${f.field_id}${f.type ? `(${f.type})` : ''}` : ''))
        .filter(Boolean);
      const idem = firstText(c.idempotency, ['key', 'rule', 'summary', 'scope', 'notes']);
      return joinUnique([
        cid && `contract:${cid}${opId ? `/${opId}` : ''}`,
        respFields.length && `状态/字段=${respFields.join(', ')}`,
        idem && `幂等/时钟=${idem}`,
      ], ' ');
    }).filter(Boolean);
    if (contractTerms.length) leads.push(`契约状态与时点/计数词条：${contractTerms.join('；')}`);

    const decLines = decisions.map((d) => {
      const did = cleanScalar(d?.decision_id || d?.id);
      const body = firstText(d, ['rationale', 'decision', 'summary', 'description']);
      return did && body ? `${did}: ${body}` : (body || did);
    }).filter(Boolean);
    if (decLines.length) leads.push(`相关裁决定义：${decLines.join('；')}`);
    if (appLens.state_owners) {
      const so = listText(appLens.state_owners, x => (isPlainObj(x) ? `${cleanScalar(x.state || x.entity || x.id)}: ${firstText(x, ['owner', 'summary', 'source_of_truth'])}` : cleanScalar(x)));
      if (so.length) leads.push(`状态权威：${so.join('；')}`);
    }
    return leads;
  };

  const buildCh3 = () => {
    const leads = [];
    const inScope = [...listText(rs.in_scope), ...listText(scopeItems, s => firstText(s, ['summary', 'title', 'item_id']))];
    if (inScope.length) leads.push(`纳入范围：${joinUnique(inScope)}`);
    const nonGoals = listText(rs.non_goals);
    if (nonGoals.length) leads.push(`明确排除：${nonGoals.join('；')}`);
    const relLines = relations.map((r) => {
      if (!isPlainObj(r)) return cleanScalar(r);
      const rid = cleanScalar(r.relation_id || r.id);
      const edge = [cleanScalar(r.from), cleanScalar(r.to)].filter(Boolean).join(' -> ');
      const kind = cleanScalar(r.relation_type || r.kind);
      return [rid && `${rid}:`, edge, kind && `[${kind}]`].filter(Boolean).join(' ');
    }).filter(Boolean);
    if (relLines.length) leads.push(`跨方依赖关系：${relLines.join('；')}`);
    const coordLines = (deployView?.coordination ?? []).map((c) => {
      if (!isPlainObj(c)) return cleanScalar(c);
      return [cleanScalar(c.counterpart), cleanScalar(c.relation)].filter(Boolean).join('：');
    }).filter(Boolean);
    if (coordLines.length) leads.push(`外部协同边界：${coordLines.join('；')}`);
    if (ctx.gaps.length) {
      leads.push(`未决 gap 与解锁条件：${ctx.gaps.map(g => `${g.gap_id}[owner=${g.owner || '待定'}; unlock=${g.unlock_condition || '待明确'}]`).join('；')}`);
    }
    return leads;
  };

  const buildCh4 = () => {
    const leads = [];
    const relLines = relations.map((r) => {
      if (!isPlainObj(r)) return cleanScalar(r);
      return `${cleanScalar(r.relation_id || r.id || 'rel')}: ${cleanScalar(r.from)} -> ${cleanScalar(r.to)}${r.relation_type ? ` (${cleanScalar(r.relation_type)})` : ''}${r.owner ? ` [owner=${cleanScalar(r.owner)}]` : ''}`;
    }).filter(Boolean);
    const provLines = providers.map(p => (isPlainObj(p) ? `${cleanScalar(p.provider_id || p.id)}: ${firstText(p, ['role', 'definition', 'summary'])}` : cleanScalar(p))).filter(Boolean);
    if (relLines.length || provLines.length) leads.push(`跨方关系与提供方：${joinUnique([...relLines, ...provLines])}`);
    if (logicalView) {
      const lvSummary = joinUnique([
        logicalView.purpose && `目标=${cleanScalar(logicalView.purpose)}`,
        logicalView.current_state && `现状=${cleanScalar(logicalView.current_state)}`,
        logicalView.target_state && `终态=${cleanScalar(logicalView.target_state)}`,
        logicalView.delta && `变化=${cleanScalar(logicalView.delta)}`,
      ]);
      const lvNodes = (logicalView.nodes ?? []).map(n => (n?.node_id ? `view:logical/node:${n.node_id}` : '')).filter(Boolean);
      if (lvSummary || lvNodes.length) leads.push(`逻辑视图：${[lvSummary, lvNodes.length ? `节点=${lvNodes.join(', ')}` : ''].filter(Boolean).join('；')}`);
    }
    const decLines = decisions.map((d) => {
      if (!isPlainObj(d)) return cleanScalar(d);
      const did = cleanScalar(d.decision_id || d.id);
      const owner = cleanScalar(d.owner);
      const ref = cleanScalar(d.target_ref);
      const why = firstText(d, ['rationale', 'decision', 'summary', 'description']);
      return `${did}${owner || ref ? `[${[owner, ref].filter(Boolean).join(' / ')}]` : ''}: ${why}`;
    }).filter(Boolean);
    if (decLines.length) leads.push(`关键取舍与裁决：${decLines.join('；')}`);
    const sotLines = runtimeFlows.map((f) => {
      if (!isPlainObj(f)) return '';
      const sot = joinUnique(listText(f.source_of_truth).concat(cleanScalar(f.state_owner) ? [`state_owner=${cleanScalar(f.state_owner)}`] : []));
      return sot ? `view:runtime/flow:${cleanScalar(f.flow_id)}: ${sot}` : '';
    }).filter(Boolean);
    if (sotLines.length) leads.push(`结果权威（source_of_truth）：${sotLines.join('；')}`);
    return leads;
  };

  const buildCh5 = () => {
    const leads = [];
    const scenLines = (scenariosView?.nodes ?? []).map((n) => {
      if (!isPlainObj(n)) return '';
      const steps = listText(n.journey_steps ?? n.path_variants, s => firstText(s, ['step', 'action', 'title', 'summary']));
      const refs = listText(n.runtime_refs);
      return `view:scenarios/node:${cleanScalar(n.node_id)}${firstText(n, ['label', 'title']) ? `(${firstText(n, ['label', 'title'])})` : ''}${steps.length ? `: ${steps.join(' -> ')}` : ''}${refs.length ? ` [runtime=${refs.join(', ')}]` : ''}`;
    }).filter(Boolean);
    if (scenLines.length) leads.push(`用户旅程与场景节点：${scenLines.join('；')}`);

    const flowLines = runtimeFlows.map((f) => {
      if (!isPlainObj(f)) return '';
      const fid = cleanScalar(f.flow_id);
      const trigs = listText(f.triggers ?? f.trigger, t => firstText(t, ['event', 'trigger', 'summary', 'title']));
      const muts = (f.mutations ?? []).map(m => cleanScalar(m?.mutation_id || m?.kind)).filter(Boolean);
      const verRefs = listText(f.verification_refs);
      return `view:runtime/flow:${fid}${firstText(f, ['title', 'name']) ? `(${firstText(f, ['title', 'name'])})` : ''}${trigs.length ? `: triggers=${trigs.join(', ')}` : ''}${muts.length ? `; mutations=${muts.join(', ')}` : ''}${verRefs.length ? `; refs=${verRefs.join(', ')}` : ''}`;
    }).filter(Boolean);
    if (flowLines.length) leads.push(`运行时数据流：${flowLines.join('；')}`);

    const graphRefs = ctx.blueprintGraphs.map(g => `${g.graph_id}${g.path ? `(${g.path})` : ''}`);
    if (graphRefs.length || ctx.figureSources.length) {
      leads.push(`同版关系图引用：${joinUnique([...graphRefs, ...ctx.figureSources])}`);
    }
    if (ctx.adoptedPrototypes.length || ctx.availablePrototypes.length) {
      const adopted = ctx.adoptedPrototypes.map(u => `${u.path}${u.caption ? `(${u.caption})` : ''}`);
      const avail = ctx.availablePrototypes.map(u => `${u.path}[未采用]`);
      leads.push(`UX 原型引用：${joinUnique([...adopted, ...avail])}`);
    }
    return leads;
  };

  const buildCh6 = () => {
    const leads = [];
    const nodeLines = [];
    for (const [vid, v] of [['logical', logicalView], ['development', devView]]) {
      for (const n of (v?.nodes ?? [])) {
        if (!isPlainObj(n)) continue;
        const nid = cleanScalar(n.node_id);
        const label = firstText(n, ['label', 'title', 'kind', 'module']);
        const mustIds = listText(n.must, m => (isPlainObj(m) ? cleanScalar(m.constraint_id || m.id || m.rule_id) : cleanScalar(m)));
        const verRefs = listText(n.verification_refs);
        nodeLines.push(`view:${vid}/node:${nid}${label ? `(${label})` : ''}${n.target_state ? `: ${cleanScalar(n.target_state)}` : ''}${mustIds.length ? ` [must=${mustIds.join(', ')}]` : ''}${verRefs.length ? ` [ver=${verRefs.join(', ')}]` : ''}`);
      }
    }
    if (nodeLines.length) leads.push(`能力与节点职责：${nodeLines.join('；')}`);

    const contractRefs = contracts.map((c) => {
      if (!isPlainObj(c)) return '';
      const cid = cleanScalar(c.contract_id);
      const opId = cleanScalar(c.operation?.operation_id ?? c.operation);
      return `contract:${cid}${opId ? `/${opId}` : ''}${c.owner ? `(${cleanScalar(c.owner)})` : ''}`;
    }).filter(Boolean);
    if (contractRefs.length) leads.push(`接口契约引用：${contractRefs.join('；')}`);

    const ruleBits = [];
    if (appLens.feature_flags) {
      const ff = firstText(appLens.feature_flags, ['summary', 'description']) || listText(appLens.feature_flags).join('；');
      if (ff) ruleBits.push(`特性开关=${ff}`);
    }
    for (const d of storyDetails) {
      if (isPlainObj(d)) ruleBits.push(`${cleanScalar(d.id || d.detail_id || d.kind)}: ${firstText(d, ['title', 'summary', 'description'])}`);
    }
    if (ruleBits.length) leads.push(`规则、开关与业务细则：${joinUnique(ruleBits)}`);
    return leads;
  };

  const buildCh7 = () => {
    const leads = [];
    for (const g of outcomeGroups) {
      leads.push(`操作四态[${g.owner} / ${g.operation_id}]：${g.outcomes.map(formatOutcomeBranch).join(' | ')}`);
    }
    const recoveryLines = [];
    const pushRecovery = (fr, loc) => {
      const list = Array.isArray(fr) ? fr : (fr ? [fr] : []);
      for (const item of list) {
        const line = formatFailureRecoveryItem(item, loc);
        if (line) recoveryLines.push(line);
      }
    };
    pushRecovery(bp?.failure_recovery, 'blueprint');
    for (const v of views) {
      const vid = cleanScalar(v.view_id);
      pushRecovery(v.failure_recovery, vid ? `view:${vid}` : 'view');
      for (const n of (v.nodes ?? [])) pushRecovery(n?.failure_recovery, vid && n.node_id ? `view:${vid}/node:${n.node_id}` : 'node');
      for (const f of (v.runtime_data_flows ?? [])) {
        const fid = cleanScalar(f?.flow_id);
        pushRecovery(f?.failure_recovery, fid ? `view:runtime/flow:${fid}` : 'flow');
        for (const m of (f?.mutations ?? [])) pushRecovery(m?.failure_recovery, fid && m.mutation_id ? `view:runtime/flow:${fid}#${m.mutation_id}` : 'mutation');
      }
    }
    for (const c of contracts) pushRecovery(c?.failure_recovery, c?.contract_id ? `contract:${c.contract_id}` : 'contract');
    if (recoveryLines.length) leads.push(`失败恢复与补偿：${joinUnique(recoveryLines)}`);

    const errorLines = contracts.flatMap((c) => {
      if (!isPlainObj(c)) return [];
      const cid = cleanScalar(c.contract_id || c.operation?.operation_id || 'contract');
      const errs = listText(c.errors, e => firstText(e, ['code_source', 'code', 'message', 'summary', 'notes']));
      const idem = firstText(c.idempotency, ['key', 'rule', 'summary', 'notes']);
      const src = cleanScalar(c.operation?.source_ref);
      const out = [];
      if (errs.length) out.push(`${cid} errors: ${errs.join(' / ')}`);
      if (idem) out.push(`${cid} idempotency: ${idem}`);
      if (src) out.push(`${cid} ref=${src}`);
      return out;
    });
    if (errorLines.length) leads.push(`契约错误与幂等边界：${joinUnique(errorLines)}`);
    return leads;
  };

  const buildCh8 = () => {
    const leads = [];
    if (acc.criteria.length) leads.push(`验收标准（criteria）：${acc.criteria.join('；')}`);
    if (acc.boundaries.length) leads.push(`完成边界（boundaries）：${acc.boundaries.join('；')}`);
    const perfAndNfr = [
      ...acc.performance,
      ...contracts.map(c => (c?.nfr ? `${cleanScalar(c.contract_id || 'contract')}: ${firstText(c.nfr, ['notes', 'baseline', 'target', 'summary'])}` : '')).filter(Boolean),
      ...listText(qualityAttrs, q => (isPlainObj(q) ? `${cleanScalar(q.id || q.name || q.attribute)}: ${firstText(q)}` : cleanScalar(q))),
    ];
    if (perfAndNfr.length) leads.push(`性能与质量门槛：${joinUnique(perfAndNfr)}`);
    return leads;
  };

  const buildCh9 = () => {
    const leads = [];
    const rolloutLines = (deployView?.rollout ?? []).map((r) => {
      if (!isPlainObj(r)) return cleanScalar(r);
      const deps = listText(r.depends_on);
      return `${r.order !== undefined ? `#${r.order} ` : ''}${cleanScalar(r.unit || r.name || r.title)}${deps.length ? ` (depends_on=${deps.join(', ')})` : ''}${r.note ? `: ${cleanScalar(r.note)}` : ''}`;
    }).filter(Boolean);
    if (rolloutLines.length) leads.push(`交付与启用顺序（rollout）：${rolloutLines.join('；')}`);

    const coordLines = (deployView?.coordination ?? []).map((c) => (isPlainObj(c) ? `${cleanScalar(c.counterpart)}: ${cleanScalar(c.relation)}` : cleanScalar(c))).filter(Boolean);
    if (coordLines.length) leads.push(`协同方与联调前提（coordination）：${coordLines.join('；')}`);

    const switchAndRollback = [];
    if (appLens.feature_flags) {
      const ff = firstText(appLens.feature_flags, ['summary', 'description']) || listText(appLens.feature_flags).join('；');
      if (ff) switchAndRollback.push(`特性开关=${ff}`);
    }
    if (appLens.process_recovery) {
      const pr = firstText(appLens.process_recovery, ['summary', 'description']) || listText(appLens.process_recovery).join('；');
      if (pr) switchAndRollback.push(`过程/在途恢复=${pr}`);
    }
    for (const d of decisions) {
      const textBlob = `${cleanScalar(d?.kind)} ${cleanScalar(d?.decision_id)} ${firstText(d, ['summary', 'rationale'])}`.toLowerCase();
      if (/rollout|rollback|fallback|switch|flag|in_flight|inflight|degrade|compat|开关|回退|存量|在途|降级/.test(textBlob)) {
        switchAndRollback.push(`${cleanScalar(d?.decision_id || 'decision')}: ${firstText(d, ['rationale', 'summary'])}`);
      }
    }
    for (const n of (deployView?.nodes ?? [])) {
      if (!isPlainObj(n)) continue;
      if (n.failure_impact) switchAndRollback.push(`view:deployment/node:${cleanScalar(n.node_id)} 失效影响=${cleanScalar(n.failure_impact)}`);
    }
    if (switchAndRollback.length) leads.push(`开关、在途与回退裁决：${joinUnique(switchAndRollback)}`);

    const moduleFiles = (devView?.nodes ?? [])
      .map(n => (n?.node_id && (n.module || n.owner) ? `view:development/node:${n.node_id}(${cleanScalar(n.module || n.owner)})` : ''))
      .filter(Boolean);
    if (moduleFiles.length) leads.push(`开发模块定位：${joinUnique(moduleFiles)}`);
    return leads;
  };

  const buildCh10 = () => {
    const leads = [];
    const zoneNames = [];
    for (const [sec, def] of Object.entries(ctx.appendixSections ?? {})) {
      if (def?.reader) zoneNames.push(`${sec}[机投:${def.reader}]`);
      else if (Array.isArray(def?.h4)) {
        for (const h of def.h4) zoneNames.push(`${sec}·${h.title}${h.reader ? `[机投:${h.reader}]` : '[作者填]'}`);
      } else {
        zoneNames.push(`${sec}[作者填]`);
      }
    }
    if (zoneNames.length) leads.push(`附录区定位（appendixZones）：${zoneNames.join('；')}`);

    const contractRefs = contracts.map(c => (c?.contract_id ? `contract:${c.contract_id}${c.operation?.source_ref ? `(${c.operation.source_ref})` : ''}` : '')).filter(Boolean);
    const domainIds = dataDomains.map(d => (d?.data_domain_id ? `domain:${d.data_domain_id}` : '')).filter(Boolean);
    const detailIds = storyDetails.map(d => (d?.id || d?.detail_id ? `${d.id || d.detail_id}(${cleanScalar(d.kind || 'detail')})` : '')).filter(Boolean);
    if (contractRefs.length || domainIds.length || detailIds.length) {
      leads.push(`技术契约与细则索引：${joinUnique([...contractRefs, ...domainIds, ...detailIds])}`);
    }

    const sourceLocators = [
      ctx.blueprintLocator,
      ctx.projectionLocator,
      ...adoptedLocators,
      ...ctx.adoptedPrototypes.map(u => `prototype:${u.path}`),
      ...reqTraceLines,
      ...(ctx.answers.length ? [`${ctx.answersLocator}(${ctx.answers.length})`] : []),
      ...(ctx.hasDocRefresh ? [ctx.docRefreshLocator] : []),
    ].filter(Boolean);
    if (sourceLocators.length) leads.push(`采用原件与追溯定位：${joinUnique(sourceLocators)}`);
    return leads;
  };

  const builders = {
    '01-background': buildCh1,
    '02-terms': buildCh2,
    '03-scope': buildCh3,
    '04-solution': buildCh4,
    '05-flow': buildCh5,
    '06-features': buildCh6,
    '07-exceptions': buildCh7,
    '08-acceptance': buildCh8,
    '09-rollout': buildCh9,
    '10-appendix': buildCh10,
  };

  return contractChapters.map((ch) => {
    const leads = (builders[ch.id] ? builders[ch.id]() : []).filter(Boolean);
    const isCh1 = ch.id === '01-background';
    return {
      id: ch.id,
      title: ch.title,
      relation: ch.starter?.relation || ch.guide,
      leads,
      ...(isCh1 ? { guidance: CH1_PATH_GUIDANCE, ...(leads.length ? { ch1_leads: leads } : {}) } : {}),
    };
  });
}

export function summarizeAuthoringInputs(paths, state, bpDoc = null, designRead = null, options = null) {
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
  const contractDoc = readJsonOrNull(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'story-chapters.json'));
  const contractChapters = Array.isArray(options?.contractChapters) ? options.contractChapters : (contractDoc?.chapters ?? []);
  const appendixSections = (contractChapters.find(c => c.id === '10-appendix') ?? contractDoc?.chapters?.find(c => c.appendix))?.projection?.sections ?? {};
  const chapterGuidance = extractBlueprintChapterLeads(bp, contractChapters, {
    adoptedMaterials, adoptedPrototypes, availablePrototypes, blueprintGraphs, figureSources,
    answers, answersLocator, gaps, hasDocRefresh, docRefreshLocator, blueprintLocator, projectionLocator, appendixSections,
  });
  const ch1Entry = chapterGuidance.find(ch => ch.id === '01-background') ?? null;
  const ch1Leads = ch1Entry?.ch1_leads ?? ch1Entry?.leads ?? [];
  const downstreamLeadLines = chapterGuidance
    .filter(ch => ch.id !== '01-background' && ch.leads.length)
    .map(ch => `分章依据起点（${ch.title}）：${ch.leads.join('；')}`);
  const cardLines = [
    `成文口诀：${AUTHORING_FORMULA}`,
    `首章路径指引：${CH1_PATH_GUIDANCE}`,
    `蓝图正文与评审投影：${blueprintLocator}、${projectionLocator}`,
    ...(ch1Leads.length ? [`首章旧困境/改动与目标依据起点：${ch1Leads.join('；')}`] : []),
    ...downstreamLeadLines,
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
    `蓝图未决 gap：${gaps.length ? gaps.map(g => `${g.gap_id}[owner=${g.owner || '待定'}${g.unlock_condition ? `; unlock=${g.unlock_condition}` : ''}]`).join('；') : '无'}`,
    ...(pendingCh.length ? [`待写章节：${pendingCh.join('、')}`] : []),
  ];
  return {
    author_guidance: {
      ch1_first_feedback: CH1_PATH_GUIDANCE,
      authoring_formula: AUTHORING_FORMULA,
    },
    shared_locators: {
      blueprint: blueprintLocator,
      review_projection: projectionLocator,
      answers: answersLocator,
      doc_refresh: hasDocRefresh ? docRefreshLocator : null,
      graphs: blueprintGraphs,
      figure_sources: figureSources,
    },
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

export function prepareStoryReview(projectRoot, feature, {
  reader = 'task', figureId = null, forceNew = false, mode = null, creator = null, taskPath = null, completion = null, reason = '',
} = {}) {
  const id = computeReviewIdentity(projectRoot, feature), st = id.state;
  st.reviews = Array.isArray(st.reviews) ? st.reviews : [];

  if (reader === 'unavailable') {
    if (figureId) throw new GateError('--reader unavailable 不能替代已点名增强图的独立复核，须等待真实独立读者');
    if (!String(reason ?? '').trim()) throw new GateError('--reader unavailable 必须附 --reason 说明当前宿主缺独立读者能力的真实事实');
    const prior = st.reviews.filter(r => r.kind === 'story_review' && r.disposition !== 'withdrawn');
    const latestSr = prior.at(-1) ?? null;
    const pendingActive = prior.some(r => !r.received && !r.superseded && !r.invalidated);
    const invalidatedLatest = Boolean(latestSr?.invalidated);
    const priorFail = prior.some(r => r.received?.conclusion === 'fail');
    const stalePrior = prior.some(r => r.received && !r.invalidated && r.textKey !== id.textKey);
    const pendingFigs = prior.filter(r => r.textKey === id.textKey && !r.invalidated && r.received?.conclusion === 'pass').flatMap(r => r.received.enhance_figures ?? []);
    if (priorFail || stalePrior || pendingFigs.length || pendingActive || invalidatedLatest) {
      const why = pendingActive
        ? `尚有待收件 Story 审查任务（${prior.find(r => !r.received && !r.superseded && !r.invalidated)?.task}），不可回落未审`
        : invalidatedLatest
          ? '最新 Story 审查已失效，尚未完成替代复核'
          : priorFail ? '前版独立审查存在未关闭 fail 阻断' : pendingFigs.length ? `尚有必做增强图未复核（${pendingFigs.join('、')}）` : '稿件/依据在已有审查后已修改（textKey 已变更）';
      writeReviewStatusZone(id.paths.featureRoot, id.canonicalText, ['- 审查结论：`rereview_pending`（阻断登记与交付）', `- 原因：${why}；宿主暂缺独立读者（${reason.trim()}）。`]);
      return { ok: true, status: 'blocked', result: 'rereview_pending', contentKey: id.textKey, reason: `${why}；${reason.trim()}` };
    }
    const entry = {
      kind: 'story_unreviewed', contentKey: id.textKey, textKey: id.textKey,
      story_sha256: id.storySha, blueprint_sha256: id.blueprintSha, projection_sha256: id.projectionSha,
      materials_digest: id.materialsDigest, answers_sha256: id.answersSha,
      reason: reason.trim(), disclosed_at: nowIso(),
    };
    st.reviews = [...st.reviews.filter(r => r.kind !== 'story_unreviewed'), entry];
    atomicWriteJson(id.paths.statePath, st);
    writeReviewStatusZone(id.paths.featureRoot, id.canonicalText, ['- 审查结论：`unreviewed`（首次成文按规则披露未独立审查）', `- 宿主说明：${reason.trim()}`, `- 待核对象：\`${id.textKey}\``]);
    return { ok: true, status: 'disclosed', result: 'unreviewed', contentKey: id.textKey, textKey: id.textKey, reason: reason.trim() };
  }

  if (reader !== 'task') throw new GateError(`不支持的 --reader 参数：${reader}（应为 task 或 unavailable）`);
  switchView(id.paths.featureRoot, 'mermaid');

  const isFig = Boolean(figureId);
  const qual = isFig ? checkStoryReview(projectRoot, feature, id) : null;
  const effTextKey = isFig ? qual.textKey : id.textKey;
  const idAsset = isFig ? id.figureAssets[figureId] : null;
  const asset = isFig && idAsset ? { ...idAsset, ...(qual.figureAssets[figureId] ?? {}) } : null;
  if (isFig && !asset) throw new GateError(`AR/story.md 中找不到正式图 ${figureId}`);
  if (isFig && !String(creator ?? '').trim()) throw new GateError('单图独立审查派单须传 --creator <制作者或制作会话引用>，用于隔离校验');
  if (isFig && !asset.present) throw new GateError(`缺少必做增强资产 ${id.paths.featureRel}/AR/figures/${figureId}.svg`);
  if (isFig && !asset.check?.ok) throw new GateError(`增强图 ${figureId} 静态检查未通过：\n- ${(asset.check?.issues ?? []).join('\n- ')}`);
  const targetKey = isFig ? asset.single_key : effTextKey;

  const group = st.reviews.filter(r => r.kind === (isFig ? 'figure_review' : 'story_review') && (!isFig || r.figure_id === figureId));
  const nonWithdrawn = group.filter(r => r.disposition !== 'withdrawn');
  const activePending = [...nonWithdrawn].reverse().find(r => !r.received && !r.superseded && !r.invalidated) ?? null;

  if (activePending) {
    const sameTarget = activePending.contentKey === targetKey && activePending.textKey === effTextKey;
    const repInsp = inspectStoryReportReceivability(id.paths, activePending, id, {
      isFig,
      figureAssets: isFig ? { [figureId]: asset } : id.figureAssets,
    });
    const taskAbs = path.join(id.paths.root, ...activePending.task.split('/'));
    const taskIntact = fileSha256(taskAbs) === activePending.task_sha256;
    const trimmedReason = String(reason ?? '').trim();
    const hasWithdrawalArgs = Boolean(taskPath || completion || trimmedReason);

    if (hasWithdrawalArgs && !forceNew) {
      throw new GateError('显式替代待收轮次失败：传入 --task / --completion / --reason 时必须同时提供 --new（禁止在未传 --new 时忽略撤回参数）');
    }

    if (sameTarget && repInsp.receivable) {
      if (forceNew) {
        throw new GateError(`存在可收件的待收任务 ${activePending.task}（报告 ${activePending.report} 已存在且结论为 ${repInsp.header.conclusion}），禁止用 --new 跳过收件；请先执行 ${storyReceiveCommand(id.paths, activePending.task, activePending.report)}`);
      }
      if (!taskIntact) {
        throw new GateError(`待收任务 ${activePending.task} 文件已被修改或缺失，但完整报告 ${activePending.report} 已存在，禁止静默覆盖`);
      }
      return {
        ok: true, reused: true, kind: activePending.kind, ...(isFig ? { figure_id: figureId } : {}),
        round_id: activePending.round_id, task: activePending.task, report: activePending.report, task_sha256: activePending.task_sha256,
        contentKey: targetKey,
        report_present: true, report_status: repInsp.status, report_receivable: true, pending_conclusion: repInsp.header.conclusion,
        ...(activePending.previous_report ? { previous_report: activePending.previous_report } : {}),
        receive_command: storyReceiveCommand(id.paths, activePending.task, activePending.report),
        invocation_check_guidance: '完整终稿报告已就绪：若缺短回执请向原派发调用取回真实终止状态与短回执后执行 receive_command（含实质 fail 亦须先收件）。',
        receive_guidance: '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。',
      };
    }

    if (!forceNew) {
      if (sameTarget) {
        if (!taskIntact) {
          throw new GateError(`待收任务 ${activePending.task} 文件已被修改或缺失，拒绝静默覆盖；请先向原派发会话核实该调用是否已结束，再用 --new --task ${activePending.task} --completion '{"invocation":"<原调用标识>","state":"cancelled"}' --reason <原因> 替代`);
        }
        return {
          ok: true, reused: true, kind: activePending.kind, ...(isFig ? { figure_id: figureId } : {}),
          round_id: activePending.round_id, task: activePending.task, report: activePending.report, task_sha256: activePending.task_sha256,
          contentKey: targetKey,
          report_present: repInsp.exists, report_status: repInsp.status, report_receivable: false,
          ...(repInsp.exists ? { report_note: repInsp.reason } : {}),
          ...(activePending.previous_report ? { previous_report: activePending.previous_report } : {}),
          receive_command: storyReceiveCommand(id.paths, activePending.task, activePending.report),
          invocation_check_guidance: '尚未取得可收终稿（含仅有首答尚缺 conclusion）：请原派发者先核实原调用是否从未派过、仍在运行或已终止；确认未派过时按原任务发一次，已运行中先等待，确认已终止且无终稿时再用 --new --task ... --completion ... --reason ... 显式替代。',
          receive_guidance: '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。',
        };
      }
      const targetFlag = isFig ? `--target story --figure ${figureId}` : '--target story';
      throw new GateError(
        `存在待处置旧轮次（round=${activePending.round_id ?? '?'}，task=${activePending.task}，report=${activePending.report}，当前报告状态=${repInsp.status}），而${isFig ? `单图 ${figureId}` : '正文或依据'}已变更，禁止静默覆盖或直接新开轮次。`
        + `请先向原派发会话核实该任务的调用是否仍在运行或已终止；若已终止且确认无需收件，再执行：`
        + `${id.paths.cliCommand} review --prepare ${targetFlag} --new --task ${activePending.task} --completion '{"invocation":"<原调用标识>","state":"cancelled"}' --reason <已核实终止与变更原因>`,
      );
    }

    // forceNew === true and !(sameTarget && repInsp.receivable): Row 3 explicit verified withdrawal
    if (!hasWithdrawalArgs) {
      const targetFlag = isFig ? `--target story --figure ${figureId}` : '--target story';
      throw new GateError(
        `存在待收任务 ${activePending.task}（报告状态=${repInsp.status}${sameTarget ? '' : '；且对象已变更'}），禁止无依据 --new 覆盖；`
        + `请先执行 ${storyReceiveCommand(id.paths, activePending.task, activePending.report)}，`
        + `或确认原调用已终止且无完整终稿可收时传入：--prepare ${targetFlag} --new --task ${activePending.task} --completion '{"invocation":"<调用标识>","state":"cancelled"}' --reason <撤回原因>`,
      );
    }
    const taskRelArg = taskPath ? posix(path.isAbsolute(taskPath) ? path.relative(id.paths.root, taskPath) : taskPath) : '';
    if (!taskRelArg || taskRelArg !== activePending.task) {
      throw new GateError(`显式替代待收轮次失败：必须传入当前待收任务路径 ${activePending.task}（实际收到：${taskRelArg || '缺失'}）`);
    }
    let compObj = null;
    try { compObj = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { compObj = null; }
    const allowedStates = new Set(['completed', 'cancelled', 'failed', 'aborted']);
    const inv = String(compObj?.invocation ?? '').trim();
    if (!compObj || !inv || !allowedStates.has(String(compObj?.state ?? ''))) {
      throw new GateError('显式替代待收轮次失败：缺少真实有效的宿主调用终止信号 --completion（需含 invocation 与 completed/cancelled/failed/aborted 状态），禁止无依据覆盖待收轮次');
    }
    if (st.reviews.some(r => r.received?.invocation === inv || r.withdrawn?.completion?.invocation === inv)) {
      throw new GateError(`显式替代失败：调用信号 ${inv} 已被既有轮次占用，禁止跨轮复用`);
    }
    if (!trimmedReason) {
      throw new GateError('显式替代待收轮次失败：必须传入 --reason <撤回/失效原因>');
    }
    activePending.superseded = true;
    activePending.disposition = 'withdrawn';
    activePending.withdrawn = {
      reason: trimmedReason,
      completion: compObj,
      report_status: repInsp.status,
      target_changed: !sameTarget,
      withdrawn_at: nowIso(),
    };
  }

  const remainingNonWithdrawn = group.filter(r => r.disposition !== 'withdrawn');
  const latestRound = remainingNonWithdrawn.at(-1) ?? null;
  if (!forceNew && latestRound && latestRound.received && !latestRound.invalidated && !latestRound.superseded
    && latestRound.contentKey === targetKey && latestRound.textKey === effTextKey
    && fileSha256(path.join(id.paths.root, ...latestRound.task.split('/'))) === latestRound.task_sha256
    && fileSha256(path.join(id.paths.root, ...latestRound.report.split('/'))) === latestRound.received.report_sha256) {
    return {
      ok: true, reused: true, kind: latestRound.kind, ...(isFig ? { figure_id: figureId } : {}),
      round_id: latestRound.round_id, task: latestRound.task, report: latestRound.report, task_sha256: latestRound.task_sha256,
      contentKey: targetKey,
      ...(latestRound.previous_report ? { previous_report: latestRound.previous_report } : {}),
      received: latestRound.received,
      receive_guidance: '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。',
    };
  }
  const prevReceived = [...remainingNonWithdrawn].reverse().find(r => r.received && !r.invalidated);
  const chosenMode = isFig ? null : (mode || (prevReceived ? 'continue' : 'initial'));
  const dirRel = isFig ? `${id.paths.featureRel}/AR/story-src/reviews/figures/${figureId}-${targetKey.slice(0, 12)}` : `${id.paths.featureRel}/AR/story-src/reviews/text/${targetKey.slice(0, 12)}`;
  const slot = nextRoundPaths(id.paths.root, dirRel);
  const pngRel = `${id.paths.featureRel}/AR/figures/${figureId}.png`;
  const pngCandidateRel = isFig && verifiedRenderProvenance(id.paths, figureId, asset.tree_sha256, pngRel) ? pngRel : null;
  const figSectionRange = (() => {
    if (!isFig) return '';
    const lines = id.canonicalText.split(/\r?\n/), bIdx = Math.max(0, asset.line - 1);
    let secStart = 0, secEnd = lines.length;
    for (let i = bIdx; i >= 0; i -= 1) {
      if (/^#{2,3}\s+/.test(lines[i])) { secStart = i; break; }
    }
    for (let i = bIdx + 1; i < lines.length; i += 1) {
      if (/^#{2,3}\s+/.test(lines[i])) { secEnd = i; break; }
    }
    return `L${secStart + 1}–L${secEnd}`;
  })();
  const taskBody = isFig
    ? figureReviewTaskV1({
      feature: id.paths.feature, featRel: id.paths.featureRel, figureId, textKey: effTextKey,
      assetSha256: asset.tree_sha256, contentKey: targetKey, reportRel: slot.reportRel,
      deps: asset.deps, assetProblems: asset.check?.issues ?? [], previousReportRel: prevReceived?.report ?? null,
      pngCandidateRel, sectionRange: figSectionRange,
      diagramLines: asset.diagramLines,
      neighborLines: (() => {
        const lines = id.canonicalText.split(/\r?\n/), bIdx = Math.max(0, asset.line - 1);
        const relEnd = lines.slice(bIdx).findIndex(l => l.trim() === `<!-- story-figure:${figureId}:end -->`);
        const eIdx = relEnd >= 0 ? bIdx + relEnd : bIdx;
        const fmt = (from, to) => lines.slice(from, to).map((l, i) => `L${from + i + 1}: ${l}`);
        return [...fmt(Math.max(0, bIdx - 6), bIdx), `...（正式图 ${figureId}：L${bIdx + 1}–L${eIdx + 1}）...`, ...fmt(eIdx + 1, eIdx + 7)];
      })(),
    })
    : storyReviewTaskV1({
      projectRoot: id.paths.root, feature: id.paths.feature, featRel: id.paths.featureRel, textKey: id.textKey,
      contentKey: targetKey, reportRel: slot.reportRel, mode: chosenMode, previousReportRel: prevReceived?.report ?? null,
      storyBytes: id.canonicalText, blueprintRev: id.blueprintRev, blueprintSha: id.blueprintSha,
      materials: id.materials, inventoryMaterials: id.inventoryMaterials,
      adoptedPrototypes: id.adoptedPrototypes, availablePrototypes: id.availablePrototypes,
      answers: id.answers, openDecisions: id.openDecisions, meetings: id.meetings,
    });
  fs.writeFileSync(path.join(id.paths.root, ...slot.taskRel.split('/')), taskBody, 'utf-8');
  const taskSha = sha256Hex(fs.readFileSync(path.join(id.paths.root, ...slot.taskRel.split('/'))));
  if (!isFig) st.reviews = st.reviews.filter(r => r.kind !== 'story_unreviewed');
  const rec = {
    kind: isFig ? 'figure_review' : 'story_review', round_id: slot.roundId,
    ...(isFig ? { figure_id: figureId, asset_sha256: asset.tree_sha256, source_sha256: asset.inputs?.source?.sha256 ?? null, svg_sha256: asset.svg_sha256, asset_deps: asset.deps } : { mode: chosenMode }),
    ...(creator ? { creator: String(creator).trim() } : {}),
    task: slot.taskRel, report: slot.reportRel, task_sha256: taskSha, contentKey: targetKey, textKey: effTextKey,
    ...(isFig ? {} : { business_basis_key: id.businessBasisKey }),
    story_sha256: id.storySha, blueprint_sha256: id.blueprintSha,
    ...(isFig && qual?.blueprint_reused ? { effective_blueprint_sha256: qual.effective_blueprint_sha256 } : {}),
    projection_sha256: id.projectionSha,
    materials_digest: id.materialsDigest, answers_sha256: id.answersSha,
    ...(prevReceived ? { previous_report: prevReceived.report } : {}), prepared_at: nowIso(),
  };
  st.reviews.push(rec);
  atomicWriteJson(id.paths.statePath, st);
  return {
    ok: true, reused: false, ...rec,
    receive_command: storyReceiveCommand(id.paths, slot.taskRel, slot.reportRel),
    receive_guidance: '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。',
  };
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

function verifiedRenderProvenance(paths, figureId, svgTreeSha256, candidateRel) {
  const clean = posix(candidateRel).replace(/^\.\//, '');
  const metaAbs = path.join(paths.srcDir, 'figures', `${figureId}.render.json`);
  if (!svgTreeSha256 || !fs.existsSync(metaAbs)) return false;
  try {
    const meta = JSON.parse(fs.readFileSync(metaAbs, 'utf8'));
    if (meta?.figure_id !== figureId || meta?.svg_tree_sha256 !== svgTreeSha256) return false;
    const expectedRel = posix(meta?.artifact_path ?? '').replace(/^\.\//, '');
    const expectedClean = expectedRel.startsWith('AR/') ? `${paths.featureRel}/${expectedRel}` : expectedRel;
    if (!expectedClean || expectedClean !== clean || !/^[0-9a-f]{64}$/.test(String(meta?.artifact_sha256 ?? ''))) return false;
    const abs = path.join(paths.root, ...clean.split('/'));
    return fileSha256(abs) === meta.artifact_sha256;
  } catch {
    return false;
  }
}

function resolveViewedArtifact(paths, figureId, svgTreeSha256, headerVal) {
  const clean = headerVal && !/^none$/i.test(headerVal) ? posix(headerVal).replace(/^\.\//, '') : '';
  if (!clean) return { path: null, rejected: '缺少显式 viewed_artifact 路径' };
  const rel = clean.startsWith('AR/') ? `${paths.featureRel}/${clean}` : clean;
  if (path.isAbsolute(rel) || rel.split('/').includes('..')) return { path: null, rejected: `${rel}（非法路径）` };
  const abs = path.join(paths.root, ...rel.split('/'));
  if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) return { path: null, rejected: `${rel}（文件不存在）` };
  if (rel.toLowerCase().endsWith('.svg')) {
    if (rel === `${paths.featureRel}/AR/figures/${figureId}.svg`) return { path: rel, rejected: null };
    return { path: null, rejected: `${rel}（非当前正式图 ${figureId}.svg）` };
  }
  if (verifiedRenderProvenance(paths, figureId, svgTreeSha256, rel)) return { path: rel, rejected: null };
  return { path: null, rejected: `${rel}（缺少绑定当前 svg_tree_sha256 的 AR/story-src/figures/${figureId}.render.json 同源证明）` };
}

function inspectStoryReportReceivability(paths, round, idNow, { isFig = round?.kind === 'figure_review', figureAssets = null } = {}) {
  const reportRel = round?.report;
  const reportFull = reportRel ? path.join(paths.root, ...reportRel.split('/')) : null;
  if (!reportRel || !reportFull || !fs.existsSync(reportFull) || !fs.statSync(reportFull).isFile()) {
    return { exists: false, receivable: false, status: 'missing', reportSha: null, header: null, extra: {}, reason: `找不到审查报告原件：${reportRel || '缺失'}` };
  }
  const reportBytes = fs.readFileSync(reportFull);
  const reportSha = sha256Hex(reportBytes);
  const reportText = reportBytes.toString('utf-8');
  const h = parseReportHeader(reportText, ['content_key', 'figure_id', 'conclusion', 'enhance_figures', 'visual_verification', 'viewed_artifact']);
  if (!h._body) {
    return { exists: true, receivable: false, status: 'empty_body', reportSha, header: h, extra: {}, reason: `审查报告 ${reportRel} 仅有头部键行、缺少实际审读正文，拒绝收件` };
  }
  if (!('conclusion' in h) || !String(h.conclusion || '').trim()) {
    return { exists: true, receivable: false, status: 'first_answer_only', reportSha, header: h, extra: {}, reason: `审查报告 ${reportRel} 尚未给出最终 conclusion（仅首答或草稿，尚不可收件）` };
  }
  if (h.conclusion !== 'pass' && h.conclusion !== 'fail') {
    return { exists: true, receivable: false, status: 'invalid_conclusion', reportSha, header: h, extra: {}, reason: `报告 conclusion 必须为 pass 或 fail（实得 ${h.conclusion || '缺失'}）` };
  }
  if (h.content_key !== round.contentKey) {
    return { exists: true, receivable: false, status: 'content_key_mismatch', reportSha, header: h, extra: {}, reason: `报告 content_key（${h.content_key || '缺失'}）与派单 ${round.contentKey} 不一致` };
  }
  const extra = {};
  if (!isFig) {
    if (!('enhance_figures' in h)) {
      return { exists: true, receivable: false, status: 'invalid_enhance_figures', reportSha, header: h, extra: {}, reason: '报告头缺少 enhance_figures 字段（填 none 或正式图 ID 列表）' };
    }
    const rawEnh = String(h.enhance_figures).trim();
    const enh = /^none$/i.test(rawEnh) ? [] : rawEnh.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
    if (!/^none$/i.test(rawEnh) && !enh.length) {
      return { exists: true, receivable: false, status: 'invalid_enhance_figures', reportSha, header: h, extra: {}, reason: 'enhance_figures 无有效值' };
    }
    const badIds = idNow ? enh.filter(fid => !(idNow.figs ?? []).some(f => f.id === fid)) : [];
    if (badIds.length) {
      return { exists: true, receivable: false, status: 'invalid_enhance_figures', reportSha, header: h, extra: {}, reason: `enhance_figures 包含不存在的正式图 ID：${badIds.join('、')}` };
    }
    extra.enhance_figures = enh;
  } else {
    if (h.figure_id !== round.figure_id) {
      return { exists: true, receivable: false, status: 'invalid_figure_header', reportSha, header: h, extra: {}, reason: `单图报告 figure_id（${h.figure_id || '缺失'}）与派单 ${round.figure_id} 不一致` };
    }
    if (h.visual_verification !== 'rendered_view' && h.visual_verification !== 'source_only') {
      return { exists: true, receivable: false, status: 'invalid_figure_header', reportSha, header: h, extra: {}, reason: `visual_verification 必须为 rendered_view 或 source_only（实得 ${h.visual_verification || '缺失'}）` };
    }
    if (h.visual_verification === 'rendered_view') {
      const assetsMap = figureAssets ?? idNow?.figureAssets ?? {};
      const viewed = resolveViewedArtifact(paths, round.figure_id, assetsMap[round.figure_id]?.tree_sha256, h.viewed_artifact);
      if (!viewed.path) {
        return {
          exists: true, receivable: false, status: 'invalid_viewed_artifact', reportSha, header: h, extra: {},
          reason: `rendered_view 未能核实同源实看图像${viewed.rejected ? `（${viewed.rejected}）` : ''}——须实看 ${paths.featureRel}/AR/figures/${round.figure_id}.svg 或带 .render.json 同源证明的同版渲染图；仅核源码时填 source_only`,
        };
      }
      extra.viewed_artifact = viewed.path;
    }
    extra.figure_id = round.figure_id;
    extra.visual_verification = h.visual_verification;
  }
  return { exists: true, receivable: true, status: 'receivable', reportSha, reportText, header: h, extra, reason: '' };
}

export function receiveStoryReview(projectRoot, feature, { taskPath, completion, receipt, providerId = null, executor = null, reason = '' } = {}) {
  let comp, rec;
  try { comp = typeof completion === 'string' ? JSON.parse(completion) : completion; } catch { throw new GateError('receive 拒绝：completion 不是合法 JSON'); }
  const receiptRaw = typeof receipt === 'string' ? receipt : JSON.stringify(receipt);
  if (!comp?.invocation || comp.state !== 'completed') throw new GateError('receive 拒绝：调用未处于 completed 状态或缺少 invocation 标识');
  try { rec = JSON.parse(receiptRaw); } catch { throw new GateError('receive 拒绝：receipt 不是合法 JSON'); }

  const paths = resolveProjectPaths(projectRoot, feature), taskRel = posix(path.isAbsolute(taskPath) ? path.relative(paths.root, taskPath) : taskPath);
  const st = loadStateSafe(projectRoot, feature, paths.featureRoot), reviews = Array.isArray(st.reviews) ? st.reviews : [];
  const pending = [...reviews].reverse().find(r => (r.kind === 'story_review' || r.kind === 'figure_review') && r.task === taskRel);
  if (!pending) throw new GateError(`state.json 中找不到任务 ${taskRel}`);
  if (pending.invalidated) throw new GateError(`审查任务 ${taskRel} 已因首读失效撤销通过资格（${pending.invalidation_reason || '读序失效'}），重复接收不能恢复资格；请重新执行 review --prepare`);
  if (pending.disposition === 'withdrawn') throw new GateError(`审查任务 ${taskRel} 已显式撤回作废（${pending.withdrawn?.reason || 'withdrawn'}），禁止再接收该旧轮次`);
  const groupNonWithdrawn = reviews.filter(r => r.kind === pending.kind && (!pending.figure_id || r.figure_id === pending.figure_id) && r.disposition !== 'withdrawn');
  const latestInGroup = groupNonWithdrawn.at(-1) ?? null;
  if (pending.superseded || (latestInGroup && pending !== latestInGroup && !pending.received)) {
    throw new GateError(`审查任务 ${taskRel} 已被新派单取代，拒绝接收过期任务`);
  }
  if (reviews.some(r => r !== pending && (r.received?.invocation === comp.invocation || r.withdrawn?.completion?.invocation === comp.invocation))) {
    throw new GateError(`调用信号 ${comp.invocation} 已被既有轮次受理或撤回占用，禁止跨轮重放`);
  }
  if (fileSha256(path.join(paths.root, ...taskRel.split('/'))) !== pending.task_sha256) throw new GateError(`任务文件 ${taskRel} 已被修改或缺失`);
  if (rec.status !== 'ok' || rec.report_path !== path.posix.basename(pending.report) || !/^[0-9a-f]{64}$/.test(String(rec.sha256 ?? '')) || !Number.isInteger(rec.blocker_count) || rec.blocker_count < 0) {
    throw new GateError('receive 拒绝：短回执缺少 status:"ok"、匹配 report_path、64 位 sha256 或非负整数 blocker_count');
  }
  const execId = String(executor || providerId || comp.executor || '').trim();
  const invalidReason = String(reason ?? '').trim();
  if (!execId) {
    throw new GateError(`receive 拒绝：${pending.kind === 'figure_review' ? '单图复核' : 'Story 全文审查'}必须明确独立执行者标识（--executor / --provider / completion.executor）`);
  }
  if (pending.kind === 'figure_review') {
    if (invalidReason) throw new GateError('receive 拒绝：--reason 首读失效作废仅适用于 Story 全文审查（story_review）');
    if (pending.creator && execId.toLowerCase() === String(pending.creator).trim().toLowerCase()) {
      throw new GateError(`receive 拒绝：单图复核创建者（${pending.creator}）与执行者须独立隔离，不能同一身份`);
    }
  }
  const reportFull = path.join(paths.root, ...pending.report.split('/'));
  if (pending.received) {
    if (pending.received.invocation === comp.invocation && pending.received.report_sha256 === rec.sha256) {
      if (!fs.existsSync(reportFull) || fileSha256(reportFull) !== pending.received.report_sha256) {
        throw new GateError(`审查报告原件 ${pending.report} 缺失或与已收摘要不符，拒绝幂等放行`);
      }
      if (execId && pending.received.executor && execId !== pending.received.executor) {
        throw new GateError(`执行者（${execId}）与首次收件记录（${pending.received.executor}）不符`);
      }
      if (invalidReason) {
        if (pending.received.conclusion !== 'pass') {
          throw new GateError('receive 拒绝：--reason 仅用于标明首读失效的 pass 报告并撤销通过资格，不能用来抹掉或改写 fail 否决');
        }
        pending.superseded = true;
        pending.invalidated = true;
        pending.invalidation_reason = invalidReason;
        pending.invalidated_at = nowIso();
        atomicWriteJson(paths.statePath, st);
        return { ok: true, idempotent: false, invalidated: true, superseded: true, invalidation_reason: invalidReason, kind: pending.kind, ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey };
      }
      return { ok: true, idempotent: true, kind: pending.kind, ...(pending.figure_id ? { figure_id: pending.figure_id } : {}), ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey };
    }
    throw new GateError(`该派单 ${taskRel} 已接收过报告，拒绝覆写已有收件记录`);
  }
  const idNow = computeReviewIdentity(projectRoot, feature);
  let qualNow = null;
  if (pending.kind === 'figure_review') {
    qualNow = checkStoryReview(projectRoot, feature, idNow);
    if (qualNow.textKey !== pending.textKey) throw new GateError(`receive 拒绝：有效业务稿依据已变化（当前 textKey=${qualNow.textKey.slice(0, 12)}），请重派单图复核`);
    if (qualNow.figureAssets[pending.figure_id]?.single_key !== pending.contentKey) {
      throw new GateError(`receive 拒绝：单图 ${pending.figure_id} 资产或关联依据已变化，请重新 --prepare --figure ${pending.figure_id}`);
    }
  } else if (idNow.textKey !== pending.textKey) {
    throw new GateError(`receive 拒绝：正文或依据已变化（当前 textKey=${idNow.textKey.slice(0, 12)}），请重派审查`);
  }

  const repInsp = inspectStoryReportReceivability(paths, pending, idNow, {
    isFig: pending.kind === 'figure_review',
    figureAssets: qualNow?.figureAssets ?? idNow.figureAssets,
  });
  if (!repInsp.exists) throw new GateError(repInsp.reason);
  if (repInsp.reportSha !== rec.sha256) throw new GateError(`报告 ${pending.report} 实际字节 SHA 与回执不一致`);
  if (!repInsp.receivable) throw new GateError(`receive 拒绝：${repInsp.reason}`);

  const h = repInsp.header;
  if (rec.blocker_count > 0 && h.conclusion === 'pass') throw new GateError('报告 conclusion 为 pass，但回执 blocker_count > 0');
  if (invalidReason && h.conclusion !== 'pass') {
    throw new GateError('receive 拒绝：--reason 仅用于标明首读失效的 pass 报告，fail 报告请不带 --reason 按正常否决接收以保留真实阻断');
  }

  pending.received = { invocation: comp.invocation, ...(execId ? { executor: execId } : {}), report_sha256: repInsp.reportSha, conclusion: h.conclusion, blocker_count: rec.blocker_count, ...repInsp.extra, received_at: nowIso() };
  if (invalidReason) {
    pending.superseded = true;
    pending.invalidated = true;
    pending.invalidation_reason = invalidReason;
    pending.invalidated_at = nowIso();
  }
  if (pending.kind === 'story_review') st.reviews = st.reviews.filter(r => r.kind !== 'story_unreviewed');
  atomicWriteJson(idNow.paths.statePath, st);
  if (pending.kind === 'story_review' && h.conclusion === 'pass' && !invalidReason) writeReviewStatusZone(idNow.paths.featureRoot, idNow.canonicalText, []);
  return {
    ok: true, idempotent: false,
    ...(invalidReason ? { invalidated: true, superseded: true, invalidation_reason: invalidReason } : {}),
    kind: pending.kind, ...pending.received, task: pending.task, report: pending.report, contentKey: pending.contentKey,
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

/**
 * 单一蓝图质询状态判定（供 status/next/admit 共享）：
 * 联合当前有效轮次与盘面工作稿摘要判定待收、blocker、待准入或工作稿已改需重新准备，消除 next->admit->reject 死循环。
 */
function resolveBlueprintQuestioningState(paths, state, bpSha = null) {
  const reviews = Array.isArray(state?.reviews) ? state.reviews : [];
  const latestBpQ = [...reviews].reverse().find(r => r.kind === 'blueprint_questioning' && !r.superseded) ?? null;
  if (!latestBpQ) {
    return {
      status: 'none', next_action: 'prepare', latestBpQ: null,
      pending_questioning: false, questioning_blocked: false, pending_admit: false,
      report_present: false, provider_label: null, reason: null,
    };
  }
  const canonicalRel = posix(path.relative(paths.root, paths.blueprintPath));
  const reportAbs = latestBpQ.report ? path.join(paths.root, ...posix(latestBpQ.report).split('/')) : null;
  const reportPresent = Boolean(reportAbs && fs.existsSync(reportAbs));
  const providerLabel = latestBpQ.provider_label ?? null;
  if (!latestBpQ.received) {
    return {
      status: 'pending_receive', next_action: 'receive', latestBpQ,
      pending_questioning: true, questioning_blocked: false, pending_admit: false,
      report_present: reportPresent, provider_label: providerLabel,
      reason: `存在待收件的最新蓝图独立质询轮次（r${latestBpQ.round_id}，任务 ${latestBpQ.task}），须先核实状态并完成 review --receive（确认已派不再重派）`,
    };
  }
  const draftCheck = !latestBpQ.work_draft_path || latestBpQ.work_draft_path === canonicalRel
    ? isBlueprintWorkingDraftCurrentForRound(paths.root, canonicalRel, latestBpQ)
    : isBlueprintWorkingDraftCurrentForRound(paths.root, latestBpQ.work_draft_path, latestBpQ);
  const draftUnchanged = draftCheck.current;
  if ((latestBpQ.received?.blocker_count ?? 0) > 0) {
    if (draftUnchanged) {
      return {
        status: 'blocked_same_draft', next_action: 'revise', latestBpQ,
        pending_questioning: false, questioning_blocked: true, pending_admit: false,
        report_present: reportPresent, provider_label: providerLabel,
        reason: `最新蓝图质询轮次（r${latestBpQ.round_id}）存在 ${latestBpQ.received.blocker_count} 个阻断项，请按 ${latestBpQ.report} / ${latestBpQ.received?.merged_path ?? ''} 退回蓝图设计修改后再执行 review --prepare`,
      };
    }
    return {
      status: 'blocked_draft_changed', next_action: 'prepare', latestBpQ,
      pending_questioning: false, questioning_blocked: false, pending_admit: false,
      report_present: reportPresent, provider_label: providerLabel,
      reason: `工作稿相对 r${latestBpQ.round_id}（有 ${latestBpQ.received.blocker_count} 项 blocker）已修订，请执行 review --prepare 发起增量复审`,
    };
  }
  const bpAdmittedMatch = Boolean(
    latestBpQ.received && (latestBpQ.received.blocker_count ?? 0) === 0
    && state?.blueprint?.admission?.status === 'pass'
    && (state.blueprint?.admitted_task_sha256 ? state.blueprint.admitted_task_sha256 === latestBpQ.task_sha256 : state.blueprint?.task_sha256 === latestBpQ.task_sha256)
    && (!state.blueprint?.admitted_round_id || state.blueprint.admitted_round_id === latestBpQ.round_id)
    && (!state.blueprint?.candidate_sha256 || state.blueprint.candidate_sha256 === latestBpQ.candidate_sha256),
  );
  if (!bpAdmittedMatch) {
    if (!draftUnchanged) {
      return {
        status: 'pass_draft_changed', next_action: 'prepare', latestBpQ,
        pending_questioning: false, questioning_blocked: false, pending_admit: false,
        report_present: reportPresent, provider_label: providerLabel,
        reason: `工作稿 ${latestBpQ.work_draft_path || canonicalRel} 在 r${latestBpQ.round_id} 质询通过后已有新修改，须执行 review --prepare 重新定界质询（不进入旧轮 --admit）`,
      };
    }
    return {
      status: 'pending_admit', next_action: 'admit', latestBpQ,
      pending_questioning: false, questioning_blocked: false, pending_admit: true,
      report_present: reportPresent, provider_label: providerLabel,
      reason: `最新蓝图质询轮次（r${latestBpQ.round_id}）已通过且工作稿未改，请执行 review --admit 刷新正式蓝图与投影`,
    };
  }
  return {
    status: 'admitted', next_action: null, latestBpQ,
    pending_questioning: false, questioning_blocked: false, pending_admit: false,
    report_present: reportPresent, provider_label: providerLabel, reason: null,
  };
}

export function isAdmittedBlueprintCurrentOrEquivalent(paths, state, bpSha, projSha, bpDoc = null, preloadedRead = null) {
  const qState = resolveBlueprintQuestioningState(paths, state, bpSha);
  const { latestBpQ } = qState;
  if (qState.pending_questioning) return { admitted: false, exact: false, latestBpQ, pending_questioning: true, qState, reason: qState.reason };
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
  const storyReviews = reviews.filter(r => r.kind === 'story_review' && r.disposition !== 'withdrawn');
  const latestSr = storyReviews.at(-1) ?? null;
  let effectiveTextKey = id.textKey;
  let acceptedOnCurrent = [];
  let curStory = null;
  let pendingStoryReview = null;
  let stalePendingStoryReview = null;
  let failedStoryReview = null;
  const missingArtifacts = [];
  let blueprintReused = false, effectiveBlueprintSha = id.blueprintSha, effFigureAssets = id.figureAssets, reuseBlockReason = null;

  const invalidatedLatest = Boolean(latestSr?.invalidated);
  if (latestSr) {
    if (latestSr.invalidated) {
      reuseBlockReason = `最新 Story 审查件（${latestSr.task}）已因首读失效撤销通过资格（${latestSr.invalidation_reason || '读序失效'}），尚未完成新独立复核；须执行 review --prepare --reader task --new`;
      missingArtifacts.push(`story_review（替代已失效任务 ${latestSr.task} 的新轮审查）`);
    } else if (!latestSr.received) {
      if (latestSr.contentKey === id.textKey && latestSr.textKey === id.textKey) {
        pendingStoryReview = latestSr;
        const repInsp = inspectStoryReportReceivability(id.paths, latestSr, id, { isFig: false });
        missingArtifacts.push(
          repInsp.exists
            ? `${latestSr.report}（${repInsp.receivable ? '报告已就绪待执行 --receive' : repInsp.reason}；pending task=${latestSr.task}, round=${latestSr.round_id ?? '?'}）`
            : `${latestSr.report}（pending task=${latestSr.task}, round=${latestSr.round_id ?? '?'}）`,
        );
        reuseBlockReason = `存在待收件的最新 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}，report=${latestSr.report}），须先完成 review --receive，不得沿用旧通过结论`;
      } else {
        stalePendingStoryReview = {
          task: latestSr.task,
          report: latestSr.report,
          round_id: latestSr.round_id,
          contentKey: latestSr.contentKey,
          textKey: latestSr.textKey,
        };
        missingArtifacts.push(`旧待收任务 ${latestSr.task}（round=${latestSr.round_id ?? '?'}，需核实原调用并 --new 撤回替代，再完成当前稿独立审查）`);
        reuseBlockReason = `原待收 Story 独立审查任务（${latestSr.task}，round=${latestSr.round_id ?? '?'}）对应旧稿/旧依据，当前正文或依据已变更（旧任务原件保留）；请核实原调用后使用 review --prepare --target story --new 替代并完成当前稿审查`;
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
        reuseBlockReason = `最新 Story 审查未通过（conclusion=${latestSr.received.conclusion}, blocker_count=${latestSr.received.blocker_count ?? 0}），不得跨越重用更早通过结论`;
      } else if (!storyMatchesBusinessBasis(latestSr, id)) {
        reuseBlockReason = '稿件、材料、人答、规则或知识在已有审查后已变动（business_basis_key 不一致），请重新完成 Story 独立审查';
      } else {
        const baseRes = findBaselineBlueprintBySha(id, latestSr.blueprint_sha256);
        if (!baseRes.ok) {
          reuseBlockReason = baseRes.reason;
        } else {
          const eq = compareBlueprintBusinessEquivalence(baseRes.blueprint, id.blueprintDoc);
          if (eq.equivalent) {
            blueprintReused = true;
            effectiveTextKey = latestSr.textKey;
            effectiveBlueprintSha = latestSr.blueprint_sha256;
            acceptedOnCurrent = storyReviews.filter(r => r.contentKey === effectiveTextKey && r.received && !r.invalidated);
            curStory = latestSr;
            effFigureAssets = Object.fromEntries(Object.entries(id.figureAssets).map(([fid, a]) => [
              fid, { ...a, single_key: sha256Hex(canonicalJson([effectiveTextKey, fid, a.tree_sha256 || 'missing'])) },
            ]));
          } else {
            reuseBlockReason = `蓝图改动超出纯工程元数据范围（${eq.diff_paths.slice(0, 5).join('、') || eq.reason}），须重新执行 Story 独立审查`;
          }
        }
      }
    }
  }
  const unreviewed = [...reviews].reverse().find(r => r.kind === 'story_unreviewed' && r.contentKey === effectiveTextKey);
  const anyPendingStory = storyReviews.some(r => !r.received);
  const anyInvalidatedStory = storyReviews.some(r => r.invalidated);
  const priorFail = storyReviews.some(r => r.received?.conclusion === 'fail');
  const stalePrior = !blueprintReused && storyReviews.some(r => r.received && !r.invalidated && r.textKey !== id.textKey);
  const authorEnhanced = Object.entries(effFigureAssets).filter(([, a]) => a.present).map(([fid]) => fid);
  const reqSet = new Set(authorEnhanced);
  for (const r of acceptedOnCurrent) {
    for (const fid of r.received.enhance_figures ?? []) reqSet.add(fid);
  }
  const enhanceFigures = [...reqSet].sort();
  let status = 'blocked', enhancementFulfilled = true;
  const visualSummary = {}, pendingFigures = [], pendingFigureReviews = {}, failedFigureReviews = {};
  if (curStory) {
    const storyRepSha = curStory.report ? fileSha256(path.join(id.paths.root, ...curStory.report.split('/'))) : null;
    if (!storyRepSha || storyRepSha !== curStory.received.report_sha256) {
      missingArtifacts.push(`${curStory.report ?? 'story_review report'}（报告原件缺失或被篡改）`);
      problems.push(`当前版 Story 审查报告原件 ${curStory.report ?? '缺失'} 不存在或已被篡改（磁盘 SHA 与收件记录不符）`);
    } else if (curStory.received.conclusion !== 'pass' || curStory.received.blocker_count > 0) {
      failedStoryReview = {
        task: curStory.task,
        report: curStory.report,
        round_id: curStory.round_id,
        conclusion: curStory.received.conclusion,
        blocker_count: curStory.received.blocker_count ?? 0,
      };
      problems.push(`当前版 Story 审查未通过（conclusion=${curStory.received.conclusion}, blocker_count=${curStory.received.blocker_count}）`);
    } else {
      status = 'pass';
      for (const fid of enhanceFigures) {
        const asset = effFigureAssets[fid];
        const sameKeyFigs = asset
          ? reviews.filter(r => r.kind === 'figure_review' && r.figure_id === fid && r.contentKey === asset.single_key && r.disposition !== 'withdrawn')
          : [];
        const curFig = sameKeyFigs.at(-1) ?? null;
        const figRepSha = curFig?.received && curFig.report ? fileSha256(path.join(id.paths.root, ...curFig.report.split('/'))) : null;
        if (!asset) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          missingArtifacts.push(`formal figure ${fid} in AR/story.md`);
          problems.push(`必做增强图 ${fid} 不再存在于正文正式图`);
        } else if (!asset.present) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          missingArtifacts.push(`${id.paths.featureRel}/AR/figures/${fid}.svg`);
          problems.push(`必做增强图 ${fid} 缺少 SVG 资产 AR/figures/${fid}.svg`);
        } else if (!asset.check?.ok) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          problems.push(`必做增强图 ${fid} 未通过 SVG 安全检查：${(asset.check?.issues ?? []).join('；')}`);
        } else if (!curFig || curFig.invalidated) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          missingArtifacts.push(`figure_review:${fid}（缺少单图独立复核，single_key=${asset.single_key.slice(0, 12)}）`);
          problems.push(`必做增强图 ${fid} 缺少当前资产的独立复核（single_key=${asset.single_key.slice(0, 12)}）`);
        } else if (!curFig.received) {
          enhancementFulfilled = false; pendingFigures.push(fid); pendingFigureReviews[fid] = curFig;
          missingArtifacts.push(`${curFig.report}（pending figure task=${curFig.task}, round=${curFig.round_id ?? '?'}）`);
          problems.push(`必做增强图 ${fid} 存在待收件的独立复核任务（${curFig.task}），须先执行 review --receive`);
        } else if (!figRepSha || figRepSha !== curFig.received.report_sha256) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          missingArtifacts.push(`${curFig.report ?? `figure_review:${fid} report`}（复核报告缺失或被篡改）`);
          problems.push(`必做增强图 ${fid} 复核报告原件 ${curFig.report ?? '缺失'} 不存在或已被篡改`);
        } else if (curFig.received.conclusion !== 'pass' || curFig.received.blocker_count > 0) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          failedFigureReviews[fid] = {
            task: curFig.task,
            report: curFig.report,
            round_id: curFig.round_id,
            conclusion: curFig.received.conclusion,
            blocker_count: curFig.received.blocker_count ?? 0,
          };
          problems.push(`必做增强图 ${fid} 复核未通过（conclusion=${curFig.received.conclusion}）`);
        } else {
          visualSummary[fid] = {
            visual_verification: curFig.received.visual_verification,
            ...(curFig.received.viewed_artifact ? { viewed_artifact: curFig.received.viewed_artifact } : {}),
            report: curFig.report,
            report_sha256: curFig.received.report_sha256,
          };
        }
      }
      if (!enhancementFulfilled) status = 'blocked';
    }
  } else if (unreviewed && !invalidatedLatest && !pendingStoryReview && !anyPendingStory && !anyInvalidatedStory && !priorFail && !stalePrior && enhanceFigures.length === 0) {
    const svgBad = Object.entries(effFigureAssets).filter(([, a]) => a.present && !a.check?.ok).map(([fid, a]) => `图 ${fid} 安检未过：${(a.check?.issues ?? []).join('；')}`);
    if (svgBad.length) problems.push(...svgBad); else status = 'unreviewed';
  } else {
    if (reuseBlockReason) problems.push(reuseBlockReason);
    else if (enhanceFigures.length > 0 && !curStory) {
      missingArtifacts.push(`story_review（含增强图 ${enhanceFigures.join('、')} 的当前版全文审查）`);
      problems.push(`已有增强 SVG（${enhanceFigures.join('、')}），须完成当前版全文及单图独立复核`);
    } else {
      missingArtifacts.push(`story_review（当前版全文审查，textKey=${effectiveTextKey.slice(0, 12)}）`);
      problems.push(stalePrior ? '稿件或材料在已有审查后已变动（textKey 已变更），请重新完成 Story 独立审查' : priorFail ? '前版 Story 审查有未关闭阻断（fail），不得跳过复核' : '缺少当前版 Story 独立审查（可运行 review --prepare 或确无独立读者时 --reader unavailable）');
    }
  }
  for (const [fid, a] of Object.entries(effFigureAssets)) {
    if (a.present && !a.check?.ok && !enhanceFigures.includes(fid)) problems.push(`AR/figures/${fid}.svg 安检未过：${(a.check?.issues ?? []).join('；')}`);
  }
  const deliverable = problems.length === 0 && (status === 'pass' || status === 'unreviewed') && enhancementFulfilled;
  return {
    ok: true, deliverable, status, textKey: effectiveTextKey, contentKey: effectiveTextKey,
    blueprint_reused: blueprintReused, effective_blueprint_sha256: effectiveBlueprintSha,
    enhancement_fulfilled: enhancementFulfilled, enhance_figures: enhanceFigures, pending_figures: pendingFigures,
    ...(Object.keys(pendingFigureReviews).length ? { pending_figure_reviews: pendingFigureReviews } : {}),
    ...(Object.keys(failedFigureReviews).length ? { failed_figure_reviews: failedFigureReviews } : {}),
    ...(pendingStoryReview ? { pending_story_review: { task: pendingStoryReview.task, report: pendingStoryReview.report, round_id: pendingStoryReview.round_id } } : {}),
    ...(stalePendingStoryReview ? { stale_pending_story_review: stalePendingStoryReview } : {}),
    ...(failedStoryReview ? { failed_story_review: failedStoryReview } : {}),
    ...(missingArtifacts.length ? { missing_artifacts: [...new Set(missingArtifacts)] } : {}),
    ...(problems.length ? {
      blocking_details: {
        ...(pendingStoryReview ? { pending_story_review: { task: pendingStoryReview.task, report: pendingStoryReview.report, round_id: pendingStoryReview.round_id } } : {}),
        ...(stalePendingStoryReview ? { stale_pending_story_review: stalePendingStoryReview } : {}),
        ...(Object.keys(pendingFigureReviews).length ? { pending_figure_reviews: pendingFigureReviews } : {}),
        ...(failedStoryReview ? { failed_story_review: failedStoryReview } : {}),
        ...(Object.keys(failedFigureReviews).length ? { failed_figure_reviews: failedFigureReviews } : {}),
        missing_artifacts: [...new Set(missingArtifacts)],
      },
    } : {}),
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
