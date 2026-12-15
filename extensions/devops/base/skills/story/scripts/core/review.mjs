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

const LEAD_OBJ_SKIP_KEYS = new Set([
  'sha256', 'task_sha256', 'report_sha256', 'blueprint_sha256', 'projection_sha256', 'revision',
  'created_at', 'updated_at', 'kind', 'status', 'schema_version', 'severity',
]);

function safeText(val, maxLen = 140, seen = new Set()) {
  if (val === null || val === undefined || typeof val === 'boolean') return '';
  if (typeof val === 'string' || typeof val === 'number') {
    const s = String(val).replace(/\s+/g, ' ').trim();
    return maxLen > 0 && s.length > maxLen ? `${s.slice(0, maxLen - 1)}…` : s;
  }
  if (Array.isArray(val)) {
    const parts = val.map(item => safeText(item, 0, seen)).filter(Boolean);
    const joined = [...new Set(parts)].join(' / ');
    return maxLen > 0 && joined.length > maxLen ? `${joined.slice(0, maxLen - 1)}…` : joined;
  }
  if (typeof val === 'object') {
    if (seen.has(val)) return '';
    seen.add(val);
    try {
      const idVal = safeText(
        val.ac_id ?? val.gap_id ?? val.decision_id ?? val.contract_id ?? val.flow_id ?? val.node_id ?? val.fact_id ?? val.item_id ?? val.id ?? '',
        48,
        seen,
      );
      const priorityKeys = [
        'prose', 'text', 'summary', 'title', 'label', 'name', 'statement', 'description',
        'expected_behavior', 'expected_result', 'visible_result', 'trigger', 'condition', 'when',
        'known_by', 'owner', 'recovery_owner', 'action', 'recovery_action', 'owner_action',
        'user_action', 'handling', 'recovery', 'recovery_basis', 'fallback', 'retry', 'compensation',
        'allowed_actions', 'forbidden_actions', 'prohibited_actions', 'outcomes', 'outcome',
        'decision', 'rationale', 'reason', 'why', 'what', 'meaning', 'value',
        'operation', 'operation_id', 'role', 'responsibility', 'target', 'effect', 'boundary',
      ];
      const parts = [];
      for (const k of priorityKeys) {
        if (val[k] === undefined || val[k] === null) continue;
        const txt = safeText(val[k], 0, seen);
        if (txt && !parts.includes(txt)) parts.push(txt);
        if (parts.length >= 4) break;
      }
      if (!parts.length) {
        for (const [k, v] of Object.entries(val)) {
          if (LEAD_OBJ_SKIP_KEYS.has(k) || v === undefined || v === null) continue;
          const txt = safeText(v, 0, seen);
          if (txt && txt !== idVal) parts.push(`${k}=${txt}`);
          if (parts.length >= 3) break;
        }
      }
      const body = parts.join('；');
      const full = idVal && body && !body.startsWith(idVal) ? `${idVal}: ${body}` : (body || idVal);
      return maxLen > 0 && full.length > maxLen ? `${full.slice(0, maxLen - 1)}…` : full;
    } finally {
      seen.delete(val);
    }
  }
  return '';
}

function collectBlueprintTextItems(items, limit = 3) {
  const out = [];
  for (const item of items) {
    const txt = safeText(item, 140);
    if (txt && !out.includes(txt)) out.push(txt);
    if (out.length >= limit) break;
  }
  return out;
}

function formatLabeledLead(label, items, limit = 3) {
  const vals = collectBlueprintTextItems(Array.isArray(items) ? items : [items], limit);
  return vals.length ? `${label}：${vals.join('；')}` : '';
}

function collectOperationOutcomeLeads(bp, views, nodes, flows, mutations, contracts, decisions) {
  const buckets = { unknown: [], partial_effect: [], rejected: [], succeeded: [], other: [] };
  const addEntry = (ownerLabel, key, val) => {
    const txt = safeText(val, 140);
    if (!txt) return;
    const normKey = String(key || '').toLowerCase();
    const bucket = normKey.includes('unknown') ? 'unknown'
      : normKey.includes('partial') ? 'partial_effect'
        : normKey.includes('reject') || normKey.includes('fail') ? 'rejected'
          : normKey.includes('succ') ? 'succeeded'
            : 'other';
    const prefix = ownerLabel ? `${ownerLabel}[${key}]` : `[${key}]`;
    const entry = `${prefix} ${txt}`;
    if (!buckets[bucket].includes(entry)) buckets[bucket].push(entry);
  };
  const scanHolder = (holder, fallbackName) => {
    const oo = holder?.operation_outcomes;
    if (!oo) return;
    const ownerLabel = safeText(holder.operation || holder.contract_id || holder.mutation_id || holder.decision_id || holder.flow_id || holder.node_id || holder.title || fallbackName, 40);
    if (Array.isArray(oo)) {
      oo.forEach((item, idx) => {
        if (Array.isArray(item?.outcomes) && item.outcomes.length) {
          const opName = safeText(item.operation_id || item.operation || ownerLabel, 40);
          item.outcomes.forEach((sub, sIdx) => {
            addEntry(opName, safeText(sub?.kind || sub?.state || sub?.status || `state#${sIdx + 1}`, 24), sub);
          });
        } else {
          addEntry(ownerLabel, safeText(item?.kind || item?.state || item?.status || item?.outcome || `state#${idx + 1}`, 24), item);
        }
      });
    } else if (isPlainObj(oo)) {
      for (const [k, v] of Object.entries(oo)) addEntry(ownerLabel, k, v);
    }
  };
  contracts.forEach(c => scanHolder(c, 'contract'));
  mutations.forEach(m => scanHolder(m, 'mutation'));
  decisions.forEach(d => scanHolder(d, 'decision'));
  flows.forEach(f => scanHolder(f, 'flow'));
  nodes.forEach(n => scanHolder(n, 'node'));
  views.forEach(v => scanHolder(v, 'view'));
  if (bp?.operation_outcomes) scanHolder(bp, 'blueprint');
  return [...buckets.unknown, ...buckets.partial_effect, ...buckets.rejected, ...buckets.other, ...buckets.succeeded];
}

function extractBlueprintChapterLeads(bp, contractChapters, ctx) {
  const rs = isPlainObj(bp?.review_summary) ? bp.review_summary : {};
  const views = Array.isArray(bp?.design_views) ? bp.design_views : [];
  const nodes = views.flatMap(v => (Array.isArray(v?.nodes) ? v.nodes : []));
  const flows = views.flatMap(v => (Array.isArray(v?.runtime_data_flows) ? v.runtime_data_flows : []));
  const mutations = flows.flatMap(f => (Array.isArray(f?.mutations) ? f.mutations : []));
  const contracts = Array.isArray(bp?.contracts) ? bp.contracts : [];
  const relations = Array.isArray(bp?.relations) ? bp.relations : [];
  const providers = Array.isArray(bp?.providers) ? bp.providers : [];
  const decisions = Array.isArray(bp?.decisions_and_gaps?.decisions) ? bp.decisions_and_gaps.decisions : [];
  const storyDetails = Array.isArray(bp?.story_details) ? bp.story_details : [];
  const dataDomains = Array.isArray(bp?.data_domains) ? bp.data_domains : [];
  const qualityAttrs = Array.isArray(bp?.quality_attributes) ? bp.quality_attributes : [];
  const facts = Array.isArray(bp?.discovery?.facts) ? bp.discovery.facts : [];
  const scopeItems = Array.isArray(bp?.discovery?.inputs?.current_scope_items) ? bp.discovery.inputs.current_scope_items : [];
  const reqTrace = Array.isArray(bp?.discovery?.requirement_traceability)
    ? bp.discovery.requirement_traceability
    : (Array.isArray(bp?.requirement_traceability) ? bp.requirement_traceability : []);

  const acceptanceHolders = [
    ...nodes.map(n => n?.acceptance).filter(Boolean),
    ...flows.map(f => f?.acceptance).filter(Boolean),
    ...views.map(v => v?.acceptance).filter(Boolean),
  ];
  const criteria = [
    ...acceptanceHolders.flatMap(a => (Array.isArray(a?.criteria) ? a.criteria : (a?.criteria ? [a.criteria] : []))),
    ...(Array.isArray(bp?.acceptance) ? bp.acceptance : []),
  ];
  const boundaries = acceptanceHolders.flatMap(a => (Array.isArray(a?.boundaries) ? a.boundaries : (a?.boundaries ? [a.boundaries] : [])));
  const outcomeLeads = collectOperationOutcomeLeads(bp, views, nodes, flows, mutations, contracts, decisions);
  const recoveryItems = [
    ...(bp?.failure_recovery ? (Array.isArray(bp.failure_recovery) ? bp.failure_recovery : [bp.failure_recovery]) : []),
    ...views.flatMap(v => (Array.isArray(v?.failure_recovery) ? v.failure_recovery : (v?.failure_recovery ? [v.failure_recovery] : []))),
    ...flows.flatMap(f => (Array.isArray(f?.failure_recovery) ? f.failure_recovery : (f?.failure_recovery ? [f.failure_recovery] : []))),
    ...nodes.flatMap(n => (Array.isArray(n?.failure_recovery) ? n.failure_recovery : (n?.failure_recovery ? [n.failure_recovery] : []))),
    ...mutations.flatMap(m => (Array.isArray(m?.failure_recovery) ? m.failure_recovery : (m?.failure_recovery ? [m.failure_recovery] : []))),
    ...contracts.flatMap(c => (Array.isArray(c?.failure_recovery) ? c.failure_recovery : (c?.failure_recovery ? [c.failure_recovery] : []))),
  ];
  const nodeFlowContracts = [...nodes, ...flows].map(x => x?.contracts).filter(isPlainObj);
  const byChapterId = {
    '01-background': [
      formatLabeledLead('背景', [rs.background || rs.positioning || rs.summary || facts[0]], 1),
      formatLabeledLead('问题', [rs.problem], 1),
      formatLabeledLead('目标', [rs.goals || rs.title], 2),
      formatLabeledLead('变更范围', [...(rs.in_scope ? [rs.in_scope] : []), ...scopeItems], 2),
      formatLabeledLead('最早可见结果', [outcomeLeads[0], rs.summary ? '' : storyDetails[0]], 1),
      formatLabeledLead('完成边界', [...boundaries, ...criteria], 1),
    ],
    '02-users-and-scope': [
      formatLabeledLead('协作方与提供者', [...providers, ...nodes.map(n => n?.role || n?.actor || n?.title)], 3),
      formatLabeledLead('纳入范围', [rs.in_scope, ...scopeItems], 2),
      formatLabeledLead('不纳入边界', [rs.non_goals, ...boundaries], 2),
    ],
    '03-journey-or-capabilities': [
      formatLabeledLead('设计视图与能力', views.map(v => v?.title || v?.summary || v?.view_id), 3),
      formatLabeledLead('关键旅程与节点', [...views.flatMap(v => v?.journeys ?? []), ...nodes.map(n => n?.title || n?.responsibility || n?.node_id)], 3),
      formatLabeledLead('业务细节', storyDetails, 2),
    ],
    '04-functional-flow': [
      formatLabeledLead('运行时数据流', flows.map(f => ({ flow_id: f?.flow_id, title: f?.title || f?.summary, trigger: f?.trigger })), 3),
      formatLabeledLead('状态变更', [...mutations, ...nodeFlowContracts.flatMap(c => c.state_management ?? [])], 3),
      formatLabeledLead('模块关系', relations, 3),
    ],
    '05-interfaces-and-contracts': [
      formatLabeledLead('外部契约与操作', contracts.map(c => ({ contract_id: c?.contract_id || c?.operation, summary: c?.summary, table_schema: c?.table_schema })), 3),
      formatLabeledLead('接口与数据模型', [...nodeFlowContracts.flatMap(c => c.interfaces ?? []), ...nodeFlowContracts.flatMap(c => c.data_models ?? []), ...dataDomains], 3),
      formatLabeledLead('集成点与提供者', [...nodeFlowContracts.flatMap(c => c.integration_points ?? []), ...providers], 2),
    ],
    '06-decisions-and-rules': [
      formatLabeledLead('关键设计裁决', decisions, 3),
      formatLabeledLead('未决 gap', ctx.gaps.map(g => `${g.gap_id}: ${g.label || g.unlock_condition || g.owner}`), 3),
      formatLabeledLead('依据事实', facts, 2),
    ],
    '07-exceptions': [
      formatLabeledLead('四态后果与禁止伤害', outcomeLeads, 3),
      formatLabeledLead('失败恢复与补偿', recoveryItems, 3),
      formatLabeledLead('错误与幂等边界', [...contracts.flatMap(c => c?.errors ?? []), ...contracts.map(c => c?.idempotency).filter(Boolean)], 2),
    ],
    '08-quality-and-acceptance': [
      formatLabeledLead('验收标准', criteria, 3),
      formatLabeledLead('完成边界', boundaries, 2),
      formatLabeledLead('非功能与质量属性', [...contracts.map(c => c?.nfr).filter(Boolean), ...qualityAttrs], 2),
    ],
    '09-delivery-and-rollout': [
      formatLabeledLead('发布与联调安排', [...views.map(v => v?.rollout).filter(Boolean), ...views.map(v => v?.coordination).filter(Boolean)], 2),
      formatLabeledLead('部件与文件落点', [...nodeFlowContracts.flatMap(c => c.components ?? []), ...nodeFlowContracts.flatMap(c => c.modules ?? []), ...nodeFlowContracts.flatMap(c => c.files ?? [])], 3),
      formatLabeledLead('依赖与阻塞解锁', [...relations, ...ctx.gaps], 2),
    ],
    '10-appendix': [
      formatLabeledLead('需求追溯', reqTrace, 3),
      formatLabeledLead('蓝图与材料定位', [
        ...ctx.blueprintGraphs.map(g => g.graph_id),
        ...ctx.adoptedMaterials.map(m => `${m.id}@v${m.version}`),
        ...(ctx.answers.length ? [`${ctx.answersLocator}(${ctx.answers.length})`] : []),
      ], 3),
    ],
  };

  return contractChapters.map((ch, idx) => {
    const key = byChapterId[ch.id] ? ch.id : Object.keys(byChapterId)[idx];
    const leads = (key && byChapterId[key] ? byChapterId[key] : []).filter(Boolean);
    return {
      id: ch.id,
      title: ch.title,
      relation: ch.starter?.relation || ch.guide,
      leads,
      ...(idx === 0 && leads.length ? { ch1_leads: leads } : {}),
    };
  });
}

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
    adoptedMaterials, inventoryMaterials, adoptedPrototypes, availablePrototypes,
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
  const hasDocRefresh = fs.existsSync(path.join(paths.featureRoot, 'AR', 'story-src', 'doc-refresh.md'));
  const contractChapters = readJsonOrNull(path.join(BASE_ROOT, 'skills', 'story', 'contracts', 'story-chapters.json'))?.chapters ?? [];
  const chapterGuidance = extractBlueprintChapterLeads(bp, contractChapters, {
    adoptedMaterials, blueprintGraphs, answers, answersLocator, gaps,
  });
  const ch1Leads = chapterGuidance[0]?.ch1_leads ?? [];
  const downstreamLeadLines = chapterGuidance.slice(1)
    .filter(ch => ch.leads.length)
    .map(ch => `分章依据起点（${ch.title}）：${ch.leads.join('；')}`);
  const cardLines = [
    '成文口诀：从读者要做的动作写起。用图画出交接和回流，条件及精确值进表，并列项用列表，短句交代理由。把每个长段和长单元格拆回相应的动作，保全例外、否定与权限。沿正式图走一遍，若读者会在交叉处跟错人、条件或去向，按同一关系重排为同 ID SVG。',
    `蓝图正文与评审投影：${paths.featureRel}/blueprint/component-blueprint.yaml、${paths.featureRel}/blueprint/component-blueprint.review.md`,
    ...(ch1Leads.length ? [`首章旧困境/改动与目标依据起点：${ch1Leads.join('；')}`] : []),
    ...downstreamLeadLines,
    `采用材料：${adoptedMaterials.length ? adoptedMaterials.map(m => `${m.id}@v${m.version}（${m.draftPath || m.readingPath || m.sourcePath}）`).join('；') : '（未见已采用材料）'}`,
    ...(hasDocRefresh ? [`已签会议与更新记录：${paths.featureRel}/AR/story-src/doc-refresh.md`] : []),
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
    const prior = st.reviews.filter(r => r.kind === 'story_review');
    const priorFail = prior.some(r => r.received?.conclusion === 'fail');
    const stalePrior = prior.some(r => r.received && r.textKey !== id.textKey);
    const pendingFigs = prior.filter(r => r.textKey === id.textKey && r.received?.conclusion === 'pass').flatMap(r => r.received.enhance_figures ?? []);
    if (priorFail || stalePrior || pendingFigs.length) {
      const why = priorFail ? '前版独立审查存在未关闭 fail 阻断' : pendingFigs.length ? `尚有必做增强图未复核（${pendingFigs.join('、')}）` : '稿件/依据在已有审查后已修改（textKey 已变更）';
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
  const active = [...group].reverse().find(r => !r.superseded && !r.invalidated);
  if (active && !active.received) {
    const trimmedReason = String(reason ?? '').trim();
    const hasWithdrawalArgs = Boolean(taskPath || completion || trimmedReason);
    if (hasWithdrawalArgs && !forceNew) {
      throw new GateError('显式替代待收轮次失败：传入 --task / --completion / --reason 时必须同时提供 --new（禁止在未传 --new 时忽略撤回参数）');
    }
    if (forceNew) {
      const pendingRepAbs = active.report ? path.join(id.paths.root, ...active.report.split('/')) : null;
      const reportExists = Boolean(pendingRepAbs && fs.existsSync(pendingRepAbs));
      if (!hasWithdrawalArgs) {
        if (reportExists) {
          throw new GateError(`存在待收任务 ${active.task} 且报告 ${active.report} 已生成，禁止用 --new 跳过收件；请先执行 ${storyReceiveCommand(id.paths, active.task, active.report)}`);
        }
        throw new GateError(`存在待收任务 ${active.task}，禁止无依据 --new 覆盖；请先执行 ${storyReceiveCommand(id.paths, active.task, active.report)}，或确已撤回且无报告时传入 --new --task ${active.task} --completion '{"invocation":"<调用标识>","state":"cancelled"}' --reason <撤回原因>`);
      }
      const taskRelArg = taskPath ? posix(path.isAbsolute(taskPath) ? path.relative(id.paths.root, taskPath) : taskPath) : '';
      if (!taskRelArg || taskRelArg !== active.task) {
        throw new GateError(`显式替代待收轮次失败：必须传入当前待收任务路径 ${active.task}（实际收到：${taskRelArg || '缺失'}）`);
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
      if (reportExists) {
        throw new GateError(`待收任务 ${active.task} 的报告 ${active.report} 已存在，禁止借撤回跳过收件；请先执行 ${storyReceiveCommand(id.paths, active.task, active.report)}`);
      }
      active.superseded = true;
      active.disposition = 'withdrawn';
      active.withdrawn = { reason: trimmedReason, completion: compObj, withdrawn_at: nowIso() };
    }
  }
  if (!forceNew && active && active.contentKey === targetKey && active.textKey === effTextKey
    && fileSha256(path.join(id.paths.root, ...active.task.split('/'))) === active.task_sha256
    && (!active.received || fileSha256(path.join(id.paths.root, ...active.report.split('/'))) === active.received.report_sha256)) {
    return {
      ok: true, reused: true, kind: active.kind, ...(isFig ? { figure_id: figureId } : {}),
      round_id: active.round_id, task: active.task, report: active.report, task_sha256: active.task_sha256,
      contentKey: targetKey,
      ...(active.previous_report ? { previous_report: active.previous_report } : {}),
      ...(active.received ? { received: active.received } : { receive_command: storyReceiveCommand(id.paths, active.task, active.report) }),
      receive_guidance: '任务返回后，先用本任务、原始终止回执和报告接收结论，再按报告决定改哪里。否决也交回。',
    };
  }
  const prevReceived = [...group].reverse().find(r => r.received && !r.invalidated);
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
  for (const r of group) r.superseded = true;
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
  if (pending.superseded) throw new GateError(`审查任务 ${taskRel} 已被新派单取代，拒绝接收过期任务`);
  if (reviews.some(r => r !== pending && r.received?.invocation === comp.invocation)) throw new GateError(`调用信号 ${comp.invocation} 已被既有派单受理，禁止跨轮重放`);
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
  if (pending.kind === 'figure_review') {
    const qualNow = checkStoryReview(projectRoot, feature, idNow);
    if (qualNow.textKey !== pending.textKey) throw new GateError(`receive 拒绝：有效业务稿依据已变化（当前 textKey=${qualNow.textKey.slice(0, 12)}），请重派单图复核`);
    if (qualNow.figureAssets[pending.figure_id]?.single_key !== pending.contentKey) {
      throw new GateError(`receive 拒绝：单图 ${pending.figure_id} 资产或关联依据已变化，请重新 --prepare --figure ${pending.figure_id}`);
    }
  } else if (idNow.textKey !== pending.textKey) {
    throw new GateError(`receive 拒绝：正文或依据已变化（当前 textKey=${idNow.textKey.slice(0, 12)}），请重派审查`);
  }
  if (!fs.existsSync(reportFull)) throw new GateError(`找不到审查报告原件：${pending.report}`);
  const reportBytes = fs.readFileSync(reportFull), reportSha = sha256Hex(reportBytes), reportText = reportBytes.toString('utf-8');
  if (reportSha !== rec.sha256) throw new GateError(`报告 ${pending.report} 实际字节 SHA 与回执不一致`);

  const h = parseReportHeader(reportText, ['content_key', 'figure_id', 'conclusion', 'enhance_figures', 'visual_verification', 'viewed_artifact']);
  if (h.content_key !== pending.contentKey) throw new GateError(`报告 content_key（${h.content_key || '缺失'}）与派单 ${pending.contentKey} 不一致`);
  if (h.conclusion !== 'pass' && h.conclusion !== 'fail') throw new GateError(`报告 conclusion 必须为 pass 或 fail（实得 ${h.conclusion || '缺失'}）`);
  if (rec.blocker_count > 0 && h.conclusion === 'pass') throw new GateError('报告 conclusion 为 pass，但回执 blocker_count > 0');
  if (!h._body) throw new GateError(`审查报告 ${pending.report} 仅有头部键行、缺少实际审读正文，拒绝收件`);
  if (invalidReason && h.conclusion !== 'pass') {
    throw new GateError('receive 拒绝：--reason 仅用于标明首读失效的 pass 报告，fail 报告请不带 --reason 按正常否决接收以保留真实阻断');
  }

  const extra = {};
  if (pending.kind === 'story_review') {
    if (!('enhance_figures' in h)) throw new GateError('报告头缺少 enhance_figures 字段（填 none 或正式图 ID 列表）');
    const rawEnh = String(h.enhance_figures).trim(), enh = /^none$/i.test(rawEnh) ? [] : rawEnh.split(/[,，\s]+/).map(s => s.trim()).filter(Boolean);
    if (!/^none$/i.test(rawEnh) && !enh.length) throw new GateError('enhance_figures 无有效值');
    const badIds = enh.filter(fid => !idNow.figs.some(f => f.id === fid));
    if (badIds.length) throw new GateError(`enhance_figures 包含不存在的正式图 ID：${badIds.join('、')}`);
    extra.enhance_figures = enh;
  } else {
    if (h.figure_id !== pending.figure_id) throw new GateError(`单图报告 figure_id（${h.figure_id || '缺失'}）与派单 ${pending.figure_id} 不一致`);
    if (h.visual_verification !== 'rendered_view' && h.visual_verification !== 'source_only') throw new GateError(`visual_verification 必须为 rendered_view 或 source_only（实得 ${h.visual_verification || '缺失'}）`);
    if (h.visual_verification === 'rendered_view') {
      const viewed = resolveViewedArtifact(paths, pending.figure_id, idNow.figureAssets[pending.figure_id]?.tree_sha256, h.viewed_artifact);
      if (!viewed.path) {
        throw new GateError(`receive 拒绝：rendered_view 未能核实同源实看图像${viewed.rejected ? `（${viewed.rejected}）` : ''}——须实看 ${paths.featureRel}/AR/figures/${pending.figure_id}.svg 或带 .render.json 同源证明的同版渲染图；仅核源码时填 source_only`);
      }
      extra.viewed_artifact = viewed.path;
    }
    extra.figure_id = pending.figure_id;
    extra.visual_verification = h.visual_verification;
  }
  pending.received = { invocation: comp.invocation, ...(execId ? { executor: execId } : {}), report_sha256: reportSha, conclusion: h.conclusion, blocker_count: rec.blocker_count, ...extra, received_at: nowIso() };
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
  const storyReviews = reviews.filter(r => r.kind === 'story_review');
  const latestSr = storyReviews.at(-1) ?? null;
  let effectiveTextKey = id.textKey;
  let acceptedOnCurrent = [];
  let curStory = null;
  let pendingStoryReview = null;
  let failedStoryReview = null;
  let blueprintReused = false, effectiveBlueprintSha = id.blueprintSha, effFigureAssets = id.figureAssets, reuseBlockReason = null;

  const invalidatedLatest = Boolean(latestSr?.invalidated);
  if (latestSr) {
    if (latestSr.invalidated) {
      reuseBlockReason = `最新 Story 审查件（${latestSr.task}）已因首读失效撤销通过资格（${latestSr.invalidation_reason || '读序失效'}），尚未完成新独立复核；须执行 review --prepare --reader task --new`;
    } else if (!latestSr.received) {
      if (latestSr.contentKey === id.textKey && latestSr.textKey === id.textKey) {
        pendingStoryReview = latestSr;
        reuseBlockReason = `存在待收件的最新 Story 独立审查任务（${latestSr.task}），须先完成 review --receive，不得沿用旧通过结论`;
      } else {
        reuseBlockReason = `原待收 Story 独立审查任务（${latestSr.task}）对应旧稿/旧依据，当前正文或依据已变更（旧任务原件保留）；请对当前稿重新执行 review --prepare`;
      }
    } else {
      const latestRepSha = latestSr.report ? fileSha256(path.join(id.paths.root, ...latestSr.report.split('/'))) : null;
      const latestTaskSha = latestSr.task ? fileSha256(path.join(id.paths.root, ...latestSr.task.split('/'))) : null;
      if (latestSr.contentKey === id.textKey) {
        curStory = latestSr;
        acceptedOnCurrent = storyReviews.filter(r => r.contentKey === effectiveTextKey && r.received && !r.invalidated);
      } else if (!latestTaskSha || latestTaskSha !== latestSr.task_sha256) {
        reuseBlockReason = `最新 Story 审查任务 ${latestSr.task ?? '缺失'} 不存在或已被篡改，无法复用`;
      } else if (!latestRepSha || latestRepSha !== latestSr.received.report_sha256) {
        reuseBlockReason = `最新 Story 审查报告 ${latestSr.report ?? '缺失'} 不存在或已被篡改，无法复用`;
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
  const priorFail = storyReviews.some(r => r.received?.conclusion === 'fail'), stalePrior = !blueprintReused && storyReviews.some(r => r.received && !r.invalidated && r.textKey !== id.textKey);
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
        const sameKeyFigs = asset ? reviews.filter(r => r.kind === 'figure_review' && r.figure_id === fid && r.contentKey === asset.single_key) : [];
        const curFig = sameKeyFigs.at(-1) ?? null;
        const figRepSha = curFig?.received && curFig.report ? fileSha256(path.join(id.paths.root, ...curFig.report.split('/'))) : null;
        if (!asset) { enhancementFulfilled = false; pendingFigures.push(fid); problems.push(`必做增强图 ${fid} 不再存在于正文正式图`); }
        else if (!asset.present) { enhancementFulfilled = false; pendingFigures.push(fid); problems.push(`必做增强图 ${fid} 缺少 SVG 资产 AR/figures/${fid}.svg`); }
        else if (!asset.check?.ok) { enhancementFulfilled = false; pendingFigures.push(fid); problems.push(`必做增强图 ${fid} 未通过 SVG 安全检查：${(asset.check?.issues ?? []).join('；')}`); }
        else if (!curFig) { enhancementFulfilled = false; pendingFigures.push(fid); problems.push(`必做增强图 ${fid} 缺少当前资产的独立复核（single_key=${asset.single_key.slice(0, 12)}）`); }
        else if (!curFig.received) {
          enhancementFulfilled = false; pendingFigures.push(fid); pendingFigureReviews[fid] = curFig;
          problems.push(`必做增强图 ${fid} 存在待收件的独立复核任务（${curFig.task}），须先执行 review --receive`);
        }
        else if (!figRepSha || figRepSha !== curFig.received.report_sha256) { enhancementFulfilled = false; pendingFigures.push(fid); problems.push(`必做增强图 ${fid} 复核报告原件 ${curFig.report ?? '缺失'} 不存在或已被篡改`); }
        else if (curFig.received.conclusion !== 'pass' || curFig.received.blocker_count > 0) {
          enhancementFulfilled = false; pendingFigures.push(fid);
          failedFigureReviews[fid] = {
            task: curFig.task,
            report: curFig.report,
            round_id: curFig.round_id,
            conclusion: curFig.received.conclusion,
            blocker_count: curFig.received.blocker_count ?? 0,
          };
          problems.push(`必做增强图 ${fid} 复核未通过（conclusion=${curFig.received.conclusion}）`);
        }
        else visualSummary[fid] = { visual_verification: curFig.received.visual_verification, ...(curFig.received.viewed_artifact ? { viewed_artifact: curFig.received.viewed_artifact } : {}), report: curFig.report, report_sha256: curFig.received.report_sha256 };
      }
      if (!enhancementFulfilled) status = 'blocked';
    }
  } else if (unreviewed && !invalidatedLatest && !pendingStoryReview && !priorFail && !stalePrior && enhanceFigures.length === 0) {
    const svgBad = Object.entries(effFigureAssets).filter(([, a]) => a.present && !a.check?.ok).map(([fid, a]) => `图 ${fid} 安检未过：${(a.check?.issues ?? []).join('；')}`);
    if (svgBad.length) problems.push(...svgBad); else status = 'unreviewed';
  } else {
    if (reuseBlockReason) problems.push(reuseBlockReason);
    else if (enhanceFigures.length > 0 && !curStory) problems.push(`已有增强 SVG（${enhanceFigures.join('、')}），须完成当前版全文及单图独立复核`);
    else problems.push(stalePrior ? '稿件或材料在已有审查后已变动（textKey 已变更），请重新完成 Story 独立审查' : priorFail ? '前版 Story 审查有未关闭阻断（fail），不得跳过复核' : '缺少当前版 Story 独立审查（可运行 review --prepare 或确无独立读者时 --reader unavailable）');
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
    ...(failedStoryReview ? { failed_story_review: failedStoryReview } : {}),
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
  return { bpSha, projSha, curStorySha, identity, rev, regCurrent };
}
