import fs from 'node:fs';
import os from 'node:os';
import { parseYaml } from '../../../../hooks/shared/yaml.mjs';
import { spawnSync } from 'node:child_process';
import { figureAssets, figureReferences, figureFiles, validateDraftFigureSources } from './figures.mjs';
import { fenceRanges, renumberStory } from './story-doc.mjs';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { inspectInboxInventory, readMaterialManifest, validateSelectionDecision } from './material-inventory.mjs';
import { readVerifiedBatchReceipt } from './material-batch.mjs';
import { buildStoryEdition, compareUpdateBaseline, snapshotProcessedMaterials } from './update-comparison.mjs';
import path from 'node:path';
import { atomicWriteJson, canonicalJson, resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';

export function updateRecord(paths, id) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id ?? '')) throw new Error('请提供本轮 --update-id');
  resolveAuthorizedPath(paths.root, [paths.root], paths.featureRoot);
  const dir = path.join(paths.srcDir, 'updates', id);
  const file = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(dir, 'record.json'));
  const record = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
  if (record && (record.feature !== paths.feature || record.update_id !== id)) throw new Error('更新记录与本次身份不符');
  return { dir, file, record };
}

const STORY = 'AR/story.md';
const { update_files: { editable } } = JSON.parse(fs.readFileSync(new URL('../../contracts/story-chapters.json', import.meta.url), 'utf8'));

function listUpdateRecords(paths) {
  const dir = path.join(paths.srcDir, 'updates');
  if (!fs.existsSync(dir)) return [];
  const rows = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (!ent.isDirectory()) continue;
    const file = path.join(dir, ent.name, 'record.json');
    if (!fs.existsSync(file)) continue;
    try {
      const rec = JSON.parse(fs.readFileSync(file, 'utf8'));
      rows.push({
        update_id: rec.update_id ?? ent.name,
        status: rec.status ?? 'open',
        request: rec.input?.request ?? null,
        targets: Array.isArray(rec.input?.targets) ? rec.input.targets : [],
        sources: Array.isArray(rec.input?.sources) ? rec.input.sources : [],
        started_at: rec.started_at ?? null,
        closed_at: rec.closed_at ?? null,
        pending: Array.isArray(rec.pending) ? rec.pending : [],
        owned_targets: Object.keys(rec.ownedAfter ?? {}),
        record: rec,
      });
    } catch (e) {
      rows.push({ update_id: ent.name, status: 'corrupt', error: String(e?.message ?? e), record: null });
    }
  }
  return rows;
}

function locateAnchor(storyText, anchor) {
  const lines = String(storyText ?? '').split(/\r?\n/);
  const fenced = new Set();
  for (const f of fenceRanges(lines)) {
    for (let i = f.from; i <= f.to; i += 1) fenced.add(i);
  }
  // 将正文按空行/标题/围栏边界切分为独立段落，支持区分同段改动与异段人改
  const linePara = new Array(lines.length).fill(-1);
  const paraLines = [];
  const lineSection = new Array(lines.length).fill('');
  let curSection = '';
  let curPara = -1;
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (fenced.has(i)) {
      if (curPara < 0 || !fenced.has(i - 1)) {
        curPara = paraLines.length;
        paraLines.push([]);
      }
      paraLines[curPara].push(line);
      linePara[i] = curPara;
      lineSection[i] = curSection;
      continue;
    }
    if (/^[ \t]*$/.test(line)) {
      curPara = -1;
      lineSection[i] = curSection;
      continue;
    }
    if (/^#{1,6}\s+/.test(line)) {
      curSection = line.trim();
      curPara = paraLines.length;
      paraLines.push([line]);
      linePara[i] = curPara;
      lineSection[i] = curSection;
      curPara = -1;
      continue;
    }
    if (curPara < 0 || fenced.has(i - 1)) {
      curPara = paraLines.length;
      paraLines.push([]);
    }
    paraLines[curPara].push(line);
    linePara[i] = curPara;
    lineSection[i] = curSection;
  }
  const paraHashes = paraLines.map(p => sha256Hex(Buffer.from(p.join('\n'), 'utf8')));
  const matches = [];
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].includes(anchor)) {
      const pIdx = linePara[i];
      matches.push({
        line: i + 1,
        text: lines[i],
        section: lineSection[i],
        paragraph_sha256: pIdx >= 0 ? paraHashes[pIdx] : sha256Hex(Buffer.from(lines[i], 'utf8')),
      });
    }
  }
  return matches;
}

export function updateStatusInventory(paths, {
  inventory = null, hostContext = null, adoptedMaterials = null, receiptPath = null, sessionRef = null, confirmationHandoff = null, basisIdentity = null,
} = {}) {
  const all = listUpdateRecords(paths);
  const open = all.filter(r => r.status === 'open');
  // 仅以有效且未被撤回的关闭记录作基线（restored 与 corrupt 不作为基线）
  const closed = all.filter(r => r.status === 'closed').sort((a, b) => String(a.closed_at ?? '').localeCompare(String(b.closed_at ?? '')) || a.update_id.localeCompare(b.update_id));
  const corrupt = all.filter(r => r.status === 'corrupt');
  const lastClosed = closed.at(-1) ?? null;
  const storyExists = fs.existsSync(paths.storyPath);
  const storyText = storyExists ? fs.readFileSync(paths.storyPath, 'utf8') : '';
  const comparison = compareUpdateBaseline(paths, {
    lastClosedRecord: lastClosed?.record ?? null,
    currentRecord: open.length === 1 ? open[0].record : null,
    storyExists,
    storyText,
    inventory,
    receiptPath,
    sessionRef,
    basisIdentity,
  });

  const stripRecord = ({ record: _r, ...meta }) => meta;
  const openSummaries = open.map(stripRecord);
  const pending = [];
  const nextActions = [];

  if (corrupt.length) {
    pending.push(`存在损坏的更新记录：${corrupt.map(c => c.update_id).join('、')}`);
  }
  if (openSummaries.length === 1) {
    pending.push(`存在在途更新 ${openSummaries[0].update_id}（${openSummaries[0].request ?? '无摘要'}）`);
    nextActions.push(`续办已有更新：传 --update-id ${openSummaries[0].update_id} 核对 prepare / feedback / close，不得另建重复记录覆盖`);
  } else if (openSummaries.length > 1) {
    pending.push(`存在 ${openSummaries.length} 个并发在途更新（${openSummaries.map(o => o.update_id).join('、')}），请按差异明确指定 --update-id`);
    nextActions.push('按 open_updates 差异列表显式指定 --update-id 续办目标更新，禁止按文件修改时间猜单');
  }
  const pendingDirect = comparison.pending_direct ?? (inventory?.direct_items ?? []).filter(it => it?.state === 'pending');
  if (comparison.pending_inbox.length) {
    pending.push(`收件箱尚有 ${comparison.pending_inbox.length} 份待导入件`);
  }
  if (pendingDirect.length) {
    pending.push(`本地直放原稿尚有 ${pendingDirect.length} 份待确认导入（${pendingDirect.map(d => d.path).join('、')}）`);
  }
  if (comparison.pending_inbox.length || pendingDirect.length) {
    nextActions.push('先确认本轮材料范围并对待导入件执行 import，复盘无剩余待导入件后再比较与决定下一步');
  }
  if (!storyExists) {
    pending.push(`当前无已落盘 Story 正文（${STORY} 不存在），走无稿盘点路径：不造空稿、不分配更新编号、不记独立更新完成`);
    if (hostContext?.origin_request) {
      nextActions.push(`本单隶属既有受管 Goal（${hostContext.origin_request}），请将本轮新事实沿原运行与原生下一步交回原责任方，禁止独立出版替代工程验收`);
    } else if (hostContext?.request_file) {
      nextActions.push(`沿原请求 ${hostContext.request_file} 与当前正式设计入口承接本轮材料与变更，确认接收后再决定是否成稿`);
    } else {
      nextActions.push('先完成材料导入并沿原生需求受理或设计入口承接，不得先调用 update inputs 造空稿开轮');
    }
  } else if (!openSummaries.length && !comparison.pending_inbox.length && !pendingDirect.length) {
    nextActions.push('本轮材料确认无待导入件后，仅在需要编辑既有稿时再以最终 sources/targets/opinions 调用一次 --action inputs 冻结写集');
  }

  return {
    ok: true,
    readonly: true,
    mode: storyExists ? 'draft_inventory' : 'no_draft_inventory',
    feature: paths.feature,
    update_id: null,
    has_story: storyExists,
    story_path: STORY,
    story_sha256: comparison.current_story_sha256,
    subject: {
      feature: paths.feature,
      output_root: paths.featureRel ?? null,
      request_file: hostContext?.request_file ?? null,
      design_admitted: hostContext?.design_admitted ?? null,
      canonical_cu_ids: hostContext?.canonical_cu_ids ?? [],
      publication_mode: hostContext?.publication_mode ?? null,
      origin_request: hostContext?.origin_request ?? null,
    },
    host_context: hostContext,
    resume_point: openSummaries.length === 1 ? openSummaries[0] : null,
    open_updates: openSummaries,
    last_closed_update: lastClosed ? stripRecord(lastClosed) : null,
    corrupt_updates: corrupt.map(stripRecord),
    inventory,
    ...(confirmationHandoff ? { confirmation_handoff: confirmationHandoff } : {}),
    adopted_materials: adoptedMaterials,
    comparison,
    pending,
    next_actions: nextActions,
  };
}

function target(paths, rel) {
  if (typeof rel !== 'string' || /[\\:]/.test(rel) || rel.split('/').some(part => !part || part === '.' || part === '..')
      || !editable.some(rule => rule.endsWith('/**') ? rel.startsWith(rule.slice(0, -2)) : rule === rel))
    throw new Error('不在单次更新可编辑范围内 ' + rel);
  const abs = path.join(paths.featureRoot, rel);
  const real = resolveAuthorizedPath(paths.root, [paths.featureRoot], abs);
  if (path.relative(fs.realpathSync(paths.featureRoot), real).split(path.sep).join('/') !== rel)
    throw new Error('写入路径存在链接或别名 ' + rel);
  return real;
}

function resolveCandidateFile(paths, updateId, rawRef, mustExist = true) {
  if (typeof rawRef !== 'string' || !rawRef.trim() || /[\\:]/.test(rawRef)) {
    throw new Error('author_candidate 必须为本轮工作目录内的相对 POSIX 路径');
  }
  const candDirAbs = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(paths.srcDir, 'updates', updateId, 'candidates'));
  const norm = path.posix.normalize(rawRef.trim().replace(/^\/+/, ''));
  const candidateAbs = path.isAbsolute(rawRef)
    ? resolveAuthorizedPath(paths.root, [candDirAbs], rawRef)
    : (() => {
      const fromFeature = path.resolve(paths.featureRoot, ...norm.split('/'));
      const fromRoot = path.resolve(paths.root, ...norm.split('/'));
      const inside = p => {
        const r = path.relative(candDirAbs, p);
        return Boolean(r && !r.startsWith('..') && !path.isAbsolute(r));
      };
      const chosen = inside(fromFeature) ? fromFeature : (inside(fromRoot) ? fromRoot : fromFeature);
      return resolveAuthorizedPath(paths.root, [candDirAbs], chosen);
    })();
  if (mustExist) {
    const st = fs.lstatSync(candidateAbs, { throwIfNoEntry: false });
    if (!st || st.isSymbolicLink() || !st.isFile()) {
      throw new Error(`本轮作者候选文件不存在或非普通文件：${rawRef}`);
    }
  }
  return {
    abs: candidateAbs,
    rel: path.relative(paths.featureRoot, candidateAbs).split(path.sep).join('/'),
    candDirAbs,
  };
}

function snapshot(file) {
  if (!fs.existsSync(file)) return null;
  const bytes = fs.readFileSync(file);
  return { sha256: sha256Hex(bytes), bytes: bytes.toString('base64') };
}
const hash = entry => entry?.sha256 ?? null;
const textOf = entry => Buffer.from(entry?.bytes ?? '', 'base64').toString('utf8');
const hashes = files => Object.fromEntries(Object.entries(files).map(([rel, v]) => [rel, hash(v)]));
const capture = (paths, files) => Object.fromEntries(files.map(rel => [rel, snapshot(target(paths, rel))]));
const source = (paths, ref) => snapshot(resolveAuthorizedPath(paths.root, [paths.root], ref));

// 采纳依据必须是另一份原件。路径经真实目录解析，硬链接按同一文件认，原话可以相同。
function decisionSource(paths, change, authority) {
  if (typeof authority !== 'string' || !authority.trim()) throw new Error('缺原决定方的独立依据');
  const resolve = ref => resolveAuthorizedPath(paths.root, [paths.root], ref);
  const file = resolve(authority);
  const stat = fs.statSync(file, { bigint: true, throwIfNoEntry: false });
  if (!stat?.isFile() || !stat.size) throw new Error('决定原件缺失或为空 ' + authority);
  const exclude = [
    ...Object.keys(change.before).map(rel => target(paths, rel)),
    ...change.input.sources, change.input.base,
    path.join(paths.srcDir, 'updates', change.update_id, 'record.json'),
  ];
  for (const ref of exclude.filter(Boolean)) {
    const other = resolve(ref);
    const identity = fs.statSync(other, { bigint: true, throwIfNoEntry: false });
    if (file === other || (identity && stat.ino !== 0n && identity.ino === stat.ino && identity.dev === stat.dev))
      throw new Error('决定依据 ' + authority + ' 指向本轮目标、记录、来稿或被评版，请引用原决定方的独立原件');
  }
  return { authority_path: path.relative(paths.root, file).split(path.sep).join('/'), authority_sha256: sha256Hex(fs.readFileSync(file)) };
}

export function updateInputs(paths, id, request, data = {}, options = {}) {
  if (options?.hostContext?.ambiguous_request) {
    throw new Error('目标存在多个受管原请求，请先传 --request-file 明确目标后再办理 inputs');
  }
  const { file, record } = updateRecord(paths, id);
  const { targets = [STORY], sources = [], opinions = [], base = null } = data;
  const input = { request, targets, sources, opinions, base, actor: data.actor ?? null };
  const candRel = `AR/story-src/updates/${id}/candidates/story.md`;
  const initCandidate = (bEntry) => {
    if (!bEntry?.bytes) return;
    const cand = resolveCandidateFile(paths, id, candRel, false);
    if (!fs.existsSync(cand.abs)) {
      fs.mkdirSync(path.dirname(cand.abs), { recursive: true });
      fs.writeFileSync(cand.abs, Buffer.from(bEntry.bytes, 'base64'), { flag: 'wx' });
    }
  };
  if (record) {
    if (canonicalJson(input) !== canonicalJson(record.input)) {
      const hasOwned = Object.keys(record.ownedAfter ?? {}).length > 0;
      throw new Error(hasOwned ? '更新编号已有写后归属，绝不接受换输入覆盖，请另选编号' : '更新编号已用于其他输入，请另选编号');
    }
    initCandidate(record.before?.[STORY]);
    return updatePrepare(paths, record, options);
  }
  if (!request?.trim() || !Array.isArray(targets) || !targets.length || new Set(targets.map(t => String(t).toLowerCase())).size !== targets.length || !Array.isArray(sources) || !Array.isArray(opinions))
    throw new Error('请提供更新原话和目标清单');
  const before = capture(paths, [...new Set([STORY, ...targets])]);
  if (!before[STORY]) throw new Error('当前稿缺失 ' + STORY + '（无稿路径请先用不带 --update-id 的只读 status 盘点并沿原请求/设计入口承接，不得造空稿开轮）');
  for (const row of opinions) {
    if (row.targets?.some(ref => !targets.includes(ref))) throw new Error('意见目标未纳入本轮快照');
    if (!row.text?.trim() || !row.anchor?.trim() || !['wording', 'behavior'].includes(row.kind))
      throw new Error('每条意见须有原话、被评位置和影响类型');
  }

  // 写前同源盘点与早冻门禁：纯改词且无材料/图片变化保留直改；遇新件、只补图、待导入/缺件或本单有材料登记时先完成当轮确认再冻结 inputs
  const inv = options?.inventory ?? inspectInboxInventory(paths.root, paths.feature, { featureDir: paths.featureRoot });
  const isPureWording = opinions.length > 0
    && opinions.every(o => o.kind === 'wording')
    && !sources.length
    && targets.every(t => t === STORY)
    && data.material_intake !== true
    && !options?.receiptPath;
  if (!isPureWording) {
    const pendingInbox = (inv.items ?? []).filter(it => it.state === 'pending');
    const pendingDirect = (inv.direct_items ?? []).filter(it => it.state === 'pending');
    if (pendingInbox.length || pendingDirect.length) {
      const parts = [];
      if (pendingInbox.length) parts.push(`收件箱 ${pendingInbox.length} 份（${pendingInbox.map(p => p.path).join('、')}）`);
      if (pendingDirect.length) parts.push(`本地直放原稿 ${pendingDirect.length} 份（${pendingDirect.map(d => d.path).join('、')}）`);
      throw new Error(`尚有未导入待处理件：${parts.join('；')}，请先完成本轮材料确认与导入后再冻结 inputs`);
    }
    const unknownItems = [...(inv.items ?? []), ...(inv.direct_items ?? [])].filter(it => it.state === 'unknown');
    const missingItems = inv.missing ?? [];
    if (unknownItems.length || missingItems.length || (inv.gaps ?? []).length) {
      const reasons = [
        ...unknownItems.map(u => `${u.path}（${u.reason ?? '不可读'}）`),
        ...missingItems.map(m => `${m.path}（${m.reason ?? '已登记原件缺失'}）`),
        ...(inv.gaps ?? []).map(g => `${g.path ?? ''} ${g.reason ?? ''}`.trim()),
      ];
      throw new Error(`材料盘点存在阻塞缺口（${reasons.join('；')}），请先核实修复后再冻结 inputs`);
    }
  }
  const hasMaterialInventory = (inv.items?.length ?? 0) > 0 || (inv.direct_items?.length ?? 0) > 0 || fs.existsSync(paths.materialsPath);
  if (!isPureWording && (options?.sessionRef || options?.receiptPath || data.material_intake === true || hasMaterialInventory)) {
    if (options?.receiptPath) {
      const recCheck = readVerifiedBatchReceipt(paths.root, paths.featureRoot, paths.feature, options.receiptPath, { expectedSessionRef: options.sessionRef || null });
      if (!recCheck.ok) throw new Error(`指定系统回执不可核实：${recCheck.error}`);
    }
    let manifest = null;
    try { manifest = readMaterialManifest(paths.featureRoot); } catch (err) { throw new Error(`材料索引不可读：${err.message}`); }
    const sel = manifest?.notes?.source_selection ?? null;
    const checkOriginText = sel?.decision?.basis === 'reply'
      && (!options?.sessionRef || sel.session_ref === options.sessionRef)
      ? request
      : null;
    const decCheck = sel
      ? validateSelectionDecision(sel.decision, {
        feature: paths.feature,
        originText: checkOriginText,
        selectedItems: Array.isArray(sel.selected_items) ? sel.selected_items : [],
        explicitSpecs: Array.isArray(sel.explicit_specs) ? sel.explicit_specs : null,
      })
      : { ok: false };
    if (!sel || !decCheck.ok) {
      throw new Error(decCheck.error || '本轮更新尚未完成当轮材料盘点与用户确认，请先完成盘点问答并登记本轮选择后再冻结 inputs');
    }
    if (options?.sessionRef && sel.session_ref !== options.sessionRef) {
      throw new Error('本单已存在的材料确认记录不属于当前更新会话，请在本轮重新盘点确认后再冻结 inputs');
    }
  }

  const originalAssets = figureAssets(paths.featureRoot, textOf(before[STORY]));
  const incoming = Object.fromEntries(sources.map(ref => [ref, source(paths, ref)]));
  const change = {
    feature: paths.feature, update_id: id, input, started_at: new Date().toISOString(),
    before, originalAssets, reviewed: base ? source(paths, base) : null, incoming, decisions: [], ownedAfter: {},
  };
  atomicWriteJson(file, change);
  initCandidate(before[STORY]);
  return updatePrepare(paths, change, { ...options, inventory: inv });
}

export function updatePrepare(paths, change, options = {}) {
  if (!change) throw new Error('本轮尚未保留原件，请先办理 inputs');
  const { input, before, ownedAfter, reviewed, incoming, decisions } = change;
  const current = capture(paths, Object.keys(before));
  const issues = [];
  const sources = Object.entries(incoming).map(([ref, raw]) => {
    if (!raw || hash(source(paths, ref)) !== hash(raw)) issues.push('来源缺失或已换版 ' + ref);
    return { path: ref, sha256: hash(raw), status: !raw ? 'missing' : 'acquired' };
  });
  const opinions = input.opinions.map((row, index) => {
    const hasExternalBase = Boolean(input.base || row.external);
    const base = reviewed ?? (!hasExternalBase ? before[STORY] : null);
    const originalMatches = base ? locateAnchor(textOf(base), row.anchor) : [];
    const localMatches = current[STORY] ? locateAnchor(textOf(current[STORY]), row.anchor) : [];
    const missingBaseVersion = Boolean(hasExternalBase && !/^[0-9a-f]{64}$/i.test(String(row.version ?? '')));
    const liveConflict = !base || missingBaseVersion || (row.version && row.version !== hash(base))
      ? '外来批注缺被评版底稿或被评版本摘要不符'
      : originalMatches.length !== 1 || localMatches.length !== 1 || originalMatches[0].text !== localMatches[0].text ? '定位不唯一或同段已改' : null;
    const decision = decisions[index];
    let pending = !decision || decision.outcome === 'pending';
    let effectiveConflict = decision ? decision.conflict : liveConflict;
    let needsDecision = row.kind === 'behavior' || Boolean(effectiveConflict);
    if (!pending && !change.status) {
      if (decision.evaluated_base_sha256 && hash(base) !== decision.evaluated_base_sha256) {
        pending = true;
        effectiveConflict = '被评底稿已在裁定后变化';
        needsDecision = true;
        issues.push(`意见 ${index} 原 ${decision.outcome} 决定绑定的被评底稿已变化，请重新核对并 feedback`);
      } else if (decision.outcome === 'retained' || decision.outcome === 'equivalent') {
        let staleWhy = null;
        if (decision.anchor_match_count === 1) {
          if (localMatches.length === 0) staleWhy = '原绑定锚点已消失';
          else if (localMatches.length > 1) staleWhy = '原绑定锚点定位不再唯一（存在歧义）';
          else if (localMatches[0].text !== decision.anchor_line || localMatches[0].paragraph_sha256 !== decision.anchor_paragraph_sha256) {
            staleWhy = '原绑定同段正文已在裁定后被改写';
          }
        } else if (decision.evaluated_story_sha256 && hash(current[STORY]) !== decision.evaluated_story_sha256) {
          staleWhy = '原无唯一锚点绑定且现稿已变化';
        }
        if (staleWhy) {
          pending = true;
          effectiveConflict = staleWhy;
          needsDecision = true;
          issues.push(`意见 ${index} 原 ${decision.outcome} 决定失效（${staleWhy}），不能沿用旧确认，请按现稿重新 feedback`);
        }
      }
      if (!pending && needsDecision) {
        try {
          const actual = decisionSource(paths, change, decision.authority);
          if (actual.authority_sha256 !== decision.authority_sha256 || actual.authority_path !== decision.authority_path)
            throw new Error('裁定依据已变 ' + decision.authority);
        } catch (error) {
          pending = true;
          issues.push('意见 ' + index + ' ' + error.message + '，请按现有原件重新 feedback');
        }
      }
    }
    return {
      ...row, index, route: needsDecision ? 'original_request' : 'author', conflict: effectiveConflict,
      decision: decision ?? null, pending,
    };
  });
  const priorClosed = listUpdateRecords(paths)
    .filter(r => r.status === 'closed' && r.update_id !== change.update_id)
    .sort((a, b) => String(a.closed_at ?? '').localeCompare(String(b.closed_at ?? '')) || a.update_id.localeCompare(b.update_id))
    .at(-1) ?? null;
  const storyText = current[STORY] ? textOf(current[STORY]) : '';
  const inventory = options?.inventory ?? inspectInboxInventory(paths.root, paths.feature, { featureDir: paths.featureRoot });
  const comparison = compareUpdateBaseline(paths, {
    lastClosedRecord: priorClosed?.record ?? null,
    currentRecord: change,
    storyExists: Boolean(current[STORY]),
    storyText,
    inventory,
    receiptPath: options?.receiptPath ?? null,
    sessionRef: options?.sessionRef ?? null,
    basisIdentity: options?.basisIdentity ?? null,
  });
  const numbering = renumberStory(storyText);
  const candidateDir = `AR/story-src/updates/${change.update_id}/candidates`;

  // 显式 --renumber 仅在未结案轮次、本轮授权候选目录内应用确定性编号差异（绝不改正式正文或已关闭轮次）
  let renumberApplied = null;
  if (options?.renumber === true) {
    if (change.status && change.status !== 'open') {
      throw new Error(`更新 ${change.update_id} 已处于 ${change.status} 状态，禁止执行 --renumber`);
    }
    const candRel = options.candidatePath || `${candidateDir}/story.md`;
    const cand = resolveCandidateFile(paths, change.update_id, candRel, false);
    const seedText = fs.existsSync(cand.abs) ? fs.readFileSync(cand.abs, 'utf8') : textOf(before[STORY]);
    const candNum = renumberStory(seedText);
    if (candNum.gaps.length || candNum.ambiguous_links.length) {
      renumberApplied = {
        applied: false,
        candidate_path: cand.rel,
        base_sha256: hash(before[STORY]),
        sha256: sha256Hex(Buffer.from(seedText, 'utf8')),
        reason: '存在跳级缺口或歧义旧锚点，未自动改写候选文件，请先核对 gaps 与 ambiguous_links',
        changes: candNum.changes,
        updated_links: candNum.updated_links,
        ambiguous_links: candNum.ambiguous_links,
        gaps: candNum.gaps,
      };
    } else {
      const nextBuf = Buffer.from(candNum.text, 'utf8');
      fs.mkdirSync(path.dirname(cand.abs), { recursive: true });
      fs.writeFileSync(cand.abs, nextBuf);
      renumberApplied = {
        applied: true,
        candidate_path: cand.rel,
        base_sha256: hash(before[STORY]),
        sha256: sha256Hex(nextBuf),
        changed: candNum.changed,
        changes: candNum.changes,
        updated_links: candNum.updated_links,
        ambiguous_links: [],
        gaps: [],
      };
    }
  }

  const links = storyText.split(/\r?\n/).flatMap((line, i) =>
    /^#{2,4} |!\[|^\||^(?:~~~|```)mermaid/.test(line) ? [{ line: i + 1, text: line }] : []);
  return {
    feature: change.feature, update_id: change.update_id, request: input.request,
    status: change.status ?? 'open', before: hashes(before), current: hashes(current), ownedAfter: hashes(ownedAfter),
    candidate_dir: candidateDir,
    candidate_path: `${candidateDir}/story.md`,
    ...(change.applied ? { applied: change.applied } : {}),
    reviewed: hash(reviewed), sources, opinions, issues, targets: input.targets, inspect: links,
    numbering: {
      changed: numbering.changed,
      error_count: numbering.gaps.length + numbering.changes.filter(c => c.error).length,
      changes: numbering.changes,
      updated_links: numbering.updated_links,
      ambiguous_links: numbering.ambiguous_links,
      gaps: numbering.gaps,
    },
    ...(renumberApplied ? { renumber_applied: renumberApplied } : {}),
    comparison,
    ...(change.preservedExternal ? { preservedExternal: change.preservedExternal } : {}),
    pending: change.pending ?? [], started_at: change.started_at, closed_at: change.closed_at,
  };
}

export function updateFeedback(paths, id, data) {
  const { file, record } = updateRecord(paths, id);
  const prep = updatePrepare(paths, record);
  const { index, outcome, reason, authority } = data;
  const row = prep.opinions[index];
  if (prep.status !== 'open' || !Number.isInteger(index) || !row || !reason?.trim()
      || !['accepted', 'equivalent', 'retained', 'pending'].includes(outcome))
    throw new Error('只处理本轮未结束的意见，按原序号给出决定和处理依据');
  const currentStory = snapshot(target(paths, STORY));
  const localMatches = currentStory ? locateAnchor(textOf(currentStory), row.anchor) : [];
  const hasExternalBase = Boolean(record.input.base || row.external);
  const baseEntry = record.reviewed ?? (!hasExternalBase ? record.before[STORY] : null);
  const decision = {
    index,
    outcome,
    reason,
    conflict: row.conflict,
    evaluated_base_sha256: hash(baseEntry),
    evaluated_story_sha256: hash(currentStory),
    anchor_match_count: localMatches.length,
    anchor_line: localMatches.length === 1 ? localMatches[0].text : null,
    anchor_paragraph_sha256: localMatches.length === 1 ? localMatches[0].paragraph_sha256 : null,
    anchor_section: localMatches.length === 1 ? localMatches[0].section : null,
    condition: { kind: row.kind, route: row.route, had_conflict: Boolean(row.conflict) },
  };
  if (outcome !== 'pending' && row.route === 'original_request')
    Object.assign(decision, { authority }, decisionSource(paths, record, authority));
  record.decisions[index] = decision;
  record.pending = [];
  atomicWriteJson(file, record);
  return updatePrepare(paths, record);
}

// 在业务完成时取本次能确认的事实。锁超时或坏账不得把版本采集推迟到补记时。
function completedBy(root, actor) {
  const text = value => typeof value === 'string' && value.trim() || null;
  const gaps = [];
  const version = (file, name) => {
    try {
      const raw = fs.readFileSync(file, 'utf8');
      const parsed = String(file).endsWith('.json') ? JSON.parse(raw) : parseYaml(raw, { projectRoot: root });
      const value = text(parsed?.version);
      if (!value) gaps.push(name + ' 缺版本');
      return value;
    } catch (error) {
      gaps.push(name + ' 版本未取得 ' + error.message);
      return null;
    }
  };
  return {
    agent: text(actor?.agent), model: text(actor?.model),
    ext: version(new URL('../../../../../manifest.yaml', import.meta.url), 'Extension'),
    fw: version(path.join(root, 'framework/package.json'), 'Framework'), gaps,
  };
}

function verifiedBytes(entry, rel) {
  if (!entry) return null;
  const buf = Buffer.from(entry.bytes, 'base64');
  if (sha256Hex(buf) !== entry.sha256) throw new Error('备份摘要不符 ' + rel);
  return buf;
}

// 跳过围栏内的标题与空行分段，保留原始换行，每段作为一次合并单位。只采用无冲突的结果，不写冲突标记。
function splitStoryParagraphs(text) {
  const rawLines = text.match(/[^\n]*\n|[^\n]+$/g) ?? [];
  const plainLines = rawLines.map(line => line.replace(/\r?\n$/, ''));
  const fenced = new Set();
  for (const f of fenceRanges(plainLines)) {
    for (let i = f.from; i <= f.to; i++) fenced.add(i);
  }
  const parts = [];
  let buf = '';
  const flush = () => { if (buf) { parts.push(buf); buf = ''; } };
  for (let i = 0; i < rawLines.length; i++) {
    const raw = rawLines[i];
    const plain = plainLines[i];
    if (fenced.has(i)) { buf += raw; continue; }
    if (/^[ \t]*$/.test(plain)) { flush(); parts.push(raw); continue; }
    if (/^#{1,6} /.test(plain)) flush();
    buf += raw;
  }
  flush();
  return parts;
}

function mergeStoryThreeWay(oursText, baseText, theirsText, tempDir) {
  const files = [oursText, baseText, theirsText].map((txt, i) => {
    const file = path.join(tempDir, `m3-${i}-${Math.random().toString(16).slice(2, 8)}`);
    const parts = splitStoryParagraphs(txt);
    fs.writeFileSync(file, parts.filter(Boolean).map(p => JSON.stringify(p) + '\n\n').join(''));
    return file;
  });
  const merge = spawnSync('git', ['merge-file', '-p', ...files], { encoding: 'utf8', maxBuffer: 16777216 });
  if (merge.error || merge.status === null || merge.status < 0) {
    return {
      ok: false,
      toolError: true,
      conflictParagraph: null,
      error: merge.error?.message || merge.stderr || '三方合并工具启动失败',
    };
  }
  if (merge.status !== 0) {
    const at = merge.stdout?.split(/\r?\n/).findIndex(line => line.startsWith('<<<<<<<')) ?? -1;
    return {
      ok: false,
      toolError: at < 0,
      conflictParagraph: at < 0 ? null : 1 + Math.floor(at / 2),
      error: merge.stderr || (at < 0 ? `三方合并异常退出（status=${merge.status}）` : ''),
    };
  }
  const mergedText = merge.stdout.trimEnd().split(/\r?\n/).filter(Boolean).map(v => JSON.parse(v)).join('');
  return { ok: true, text: mergedText, bytes: Buffer.from(mergedText, 'utf8') };
}

/**
 * 核实作者候选 A（起点 B）是否已无冲突落入现场 L，并拆出纯他人改动底稿 H：
 * 满足 merge3(ours=L, base=A, theirs=B) = H 且 merge3(ours=H, base=B, theirs=A) == L。
 */
function verifyAuthorCandidateLanded(beforeText, authorText, liveText) {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'story-own-'));
  try {
    const rev = mergeStoryThreeWay(liveText, authorText, beforeText, temp);
    if (!rev.ok) {
      return {
        ok: false,
        toolError: Boolean(rev.toolError),
        conflictParagraph: rev.conflictParagraph,
        reason: rev.toolError
          ? `三方合并工具失败：${rev.error}`
          : `作者候选与现场存在同段冲突（段落 ${rev.conflictParagraph ?? '未知'}）`,
      };
    }
    const fwd = mergeStoryThreeWay(rev.text, beforeText, authorText, temp);
    if (!fwd.ok || fwd.text !== liveText) {
      return {
        ok: false,
        toolError: Boolean(fwd.toolError),
        reason: fwd.toolError
          ? `三方合并工具失败：${fwd.error}`
          : '作者候选无法与现场三方还原匹配，无法确认作者改动已无损落入现场',
      };
    }
    return { ok: true, humanBaseText: rev.text, humanBaseSha256: sha256Hex(rev.bytes) };
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

/**
 * 显式合入本轮独立作者候选 A 到授权现场正文（只读计算 merge3(L, B, A)，无冲突且写前 L 未变化才原子落盘并读回）。
 * 严禁把现场 L 复制为 A；已签受管稿须走 Maison 原生作者，绝不走本独立写入口。
 */
export function updateApply(paths, id, options = {}) {
  if (options?.hostContext?.request_file && options?.hostContext?.recorded_draft_sha256) {
    return {
      ok: false,
      status: 'apply_blocked',
      reason: 'managed_draft_forbidden',
      message: '已签受管稿必须由 Maison 原生作者按原请求办理，不得使用独立 update --action apply',
    };
  }
  const { file, record } = updateRecord(paths, id);
  if (!record) throw new Error('本轮尚未保留原件，请先办理 inputs');
  if (record.status && record.status !== 'open') {
    throw new Error(`本轮更新 ${id} 已处于 ${record.status} 状态，禁止执行 apply`);
  }
  if (!record.input.targets.includes(STORY)) {
    return {
      ok: false,
      status: 'apply_blocked',
      reason: 'target_not_authorized',
      message: `${STORY} 不在本轮获准写入目标内`,
    };
  }
  if (Object.hasOwn(record.ownedAfter ?? {}, STORY)) {
    return {
      ok: false,
      status: 'apply_blocked',
      reason: 'already_owned',
      message: `${STORY} 已在本轮锁定写后归属，不得重复 apply`,
    };
  }
  const prep = updatePrepare(paths, record);
  const pendingOps = prep.opinions.filter(o => o.pending).map(o => o.index);
  if (prep.issues.length || pendingOps.length) {
    return {
      ok: false,
      status: 'apply_blocked',
      reason: 'pending_decisions_or_issues',
      issues: prep.issues,
      pending_opinions: pendingOps,
      message: '本轮尚有未决意见或待核问题，完成 feedback 后再执行 apply',
    };
  }

  const bEntry = record.before?.[STORY];
  if (!bEntry?.bytes) throw new Error('缺少本轮写前正文快照');
  const bSha = hash(bEntry);
  if (options?.baseSha && options.baseSha !== bSha) {
    return {
      ok: false,
      status: 'apply_blocked',
      reason: 'base_sha_mismatch',
      message: '传入 base_sha256 与冻结前像 B 不符，禁止以现场或其他版本冒充起点',
    };
  }

  const candRel = options?.candidatePath || `AR/story-src/updates/${id}/candidates/story.md`;
  const cand = resolveCandidateFile(paths, id, candRel, true);
  const candSnap = snapshot(cand.abs);
  const storyAbs = target(paths, STORY);
  const liveBefore = snapshot(storyAbs);
  if (!liveBefore?.bytes) {
    return { ok: false, status: 'apply_blocked', reason: 'live_missing', message: `现场正文 ${STORY} 缺失` };
  }

  const beforeText = textOf(bEntry);
  const authorText = textOf(candSnap);
  const liveText = textOf(liveBefore);
  const candSha = hash(candSnap);
  const liveShaBefore = hash(liveBefore);

  if (candSha === bSha) {
    return {
      ok: true,
      applied: false,
      already_applied: false,
      reason: 'candidate_unchanged',
      candidate_path: cand.rel,
      candidate_sha256: candSha,
      base_sha256: bSha,
      story_sha256: liveShaBefore,
    };
  }

  const recordApplied = (observedLiveSha) => {
    record.applied = {
      ...(record.applied ?? {}),
      [STORY]: {
        candidate_path: cand.rel,
        candidate_sha256: candSha,
        base_sha256: bSha,
        observed_live_sha256: observedLiveSha,
        applied_at: record.applied?.[STORY]?.applied_at ?? new Date().toISOString(),
      },
    };
    atomicWriteJson(file, record);
  };

  // 若现场已包含完全相同的候选变更，核实后直接接收而不重复写盘
  if (liveShaBefore === candSha || verifyAuthorCandidateLanded(beforeText, authorText, liveText).ok) {
    recordApplied(liveShaBefore);
    return {
      ok: true,
      applied: false,
      already_applied: true,
      candidate_path: cand.rel,
      candidate_sha256: candSha,
      base_sha256: bSha,
      story_sha256: liveShaBefore,
      preserved_human_edits: liveShaBefore !== candSha,
    };
  }

  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'story-apply-'));
  try {
    const merged = mergeStoryThreeWay(liveText, beforeText, authorText, temp);
    if (!merged.ok) {
      return {
        ok: false,
        status: 'apply_blocked',
        reason: merged.toolError ? 'merge_tool_failed' : 'merge_conflict',
        conflict_paragraph: merged.conflictParagraph,
        message: merged.toolError
          ? `三方合并工具不可用或执行失败：${merged.error}`
          : `${STORY} 作者候选与现场存在同段冲突（段落 ${merged.conflictParagraph ?? '未知'}），未写入任何冲突标记，保留现场不变`,
      };
    }
    const verifyMerged = verifyAuthorCandidateLanded(beforeText, authorText, merged.text);
    if (!verifyMerged.ok) {
      return {
        ok: false,
        status: 'apply_blocked',
        reason: verifyMerged.toolError ? 'merge_tool_failed' : 'merge_conflict',
        conflict_paragraph: verifyMerged.conflictParagraph ?? null,
        message: verifyMerged.reason,
      };
    }
    // 写前再次核现场未被并发改写，再原子写入并读回校验
    if (hash(snapshot(storyAbs)) !== liveShaBefore) {
      return {
        ok: false,
        status: 'apply_blocked',
        reason: 'live_changed_during_apply',
        message: '合并期间现场正文发生变化，已取消写入，请重新核对现场后再 apply',
      };
    }
    writeAsset(storyAbs, merged.bytes);
    const readback = fs.readFileSync(storyAbs);
    if (!readback.equals(merged.bytes)) {
      throw new Error('合入后读回正文与预期字节不一致');
    }
    const mergedSha = sha256Hex(readback);
    recordApplied(mergedSha);
    return {
      ok: true,
      applied: true,
      already_applied: false,
      candidate_path: cand.rel,
      candidate_sha256: candSha,
      base_sha256: bSha,
      story_sha256: mergedSha,
      preserved_human_edits: liveShaBefore !== bSha,
    };
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

export function updateClose(paths, id, results, options = {}) {
  const { file, record } = updateRecord(paths, id);
  const prep = updatePrepare(paths, record);
  if (prep.status === 'restored') throw new Error('本轮已撤回');
  if (prep.status === 'closed') return prep;
  const pending = [...prep.issues, ...prep.opinions.filter(r => r.pending).map(r => '意见 ' + r.index + ' 未决')];
  // 暂存本轮新提交的写后归属与外部人改保护记录，须待单文件自身正文/图/编号校验通过后再落盘锁态，避免拒收草稿提前锁死 ownedAfter
  const provisionalOwned = {};
  const provisionalPreserved = {};

  for (const rel of prep.targets) {
    const item = snapshot(target(paths, rel));
    const result = results?.[rel];
    if (Object.hasOwn(record.ownedAfter, rel)) {
      const ownedHash = hash(record.ownedAfter[rel]);
      const expectedLiveHash = record.preservedExternal?.[rel]?.observed_sha256 ?? ownedHash;
      const currentHash = hash(item);
      if (currentHash !== expectedLiveHash) {
        pending.push(rel + ' 已确认写后像与现场分叉（已确认 ' + (expectedLiveHash ?? '已删除') + '，现场 ' + (currentHash ?? '已删除') + '），保留原归属与现场待核');
      } else if (result && result.sha256 !== undefined && result.sha256 !== expectedLiveHash && result.sha256 !== ownedHash) {
        pending.push(rel + ' 传入摘要与已确认写后像不符');
      }
      continue;
    }

    // 路径 1：独立作者候选（显式 author_candidate 或本轮已由 --action apply 落盘的候选凭据）
    const appliedRec = record.applied?.[rel] ?? null;
    const explicitCandidateRef = result && typeof result.author_candidate === 'string' && result.author_candidate.trim()
      ? result.author_candidate.trim()
      : null;
    const effectiveCandidateRef = explicitCandidateRef || (!result?.kept?.trim() ? appliedRec?.candidate_path ?? null : null);

    if (effectiveCandidateRef) {
      let candInfo;
      try {
        candInfo = resolveCandidateFile(paths, id, effectiveCandidateRef, true);
      } catch (err) {
        pending.push(`${rel} ${err.message}`);
        continue;
      }
      const bSha = hash(record.before[rel]);
      if (result?.base_sha256 && result.base_sha256 !== bSha) {
        pending.push(`${rel} author_candidate 的 base_sha256 与冻结前像不符（必须以本轮冻结前像为起点，禁止复制现场冒充作者输出）`);
        continue;
      }
      const candSnap = snapshot(candInfo.abs);
      if (!explicitCandidateRef && appliedRec?.candidate_sha256 && hash(candSnap) !== appliedRec.candidate_sha256) {
        pending.push(`${rel} 作者候选（${candInfo.rel}）在 apply 后发生变化，请重新执行 --action apply 后再关闭`);
        continue;
      }
      if (result && result.sha256 !== undefined && result.sha256 !== hash(item) && result.sha256 !== hash(candSnap)) {
        pending.push(`${rel} 传入摘要与现场及作者候选均不符`);
        continue;
      }
      if (hash(candSnap) === bSha) {
        if (!result?.kept?.trim()) {
          pending.push(`${rel} 作者候选与冻结前像相同（未改），请说明保留依据 kept`);
        } else if (hash(item) !== bSha) {
          provisionalPreserved[rel] = {
            before_sha256: bSha,
            author_sha256: bSha,
            observed_sha256: hash(item),
            kept: result.kept.trim(),
            mode: 'candidate_unchanged_external_preserved',
          };
        }
        continue;
      }
      if (!item?.bytes) {
        pending.push(`${rel} 现场文件缺失，无法确认作者候选已落盘`);
        continue;
      }
      if (hash(item) === bSha) {
        pending.push(`${rel} 作者候选（${candInfo.rel}）尚未写入现场，close 不代写现场；请先执行 --action apply 合入并读回再关闭`);
        continue;
      }
      if (hash(item) === hash(candSnap)) {
        provisionalOwned[rel] = candSnap;
        continue;
      }
      if (rel === STORY) {
        const landed = verifyAuthorCandidateLanded(textOf(record.before[STORY]), textOf(candSnap), textOf(item));
        if (!landed.ok) {
          pending.push(`${rel} ${landed.reason}，保留现场待核`);
          continue;
        }
        provisionalOwned[rel] = candSnap;
        provisionalPreserved[rel] = {
          before_sha256: bSha,
          author_sha256: hash(candSnap),
          observed_sha256: hash(item),
          human_base_sha256: landed.humanBaseSha256,
          candidate_path: candInfo.rel,
          mode: 'merged_with_human_edits',
        };
        continue;
      }
      pending.push(`${rel} 非正文文件与作者候选字节不一致（现场已被他人修改），保留现场待核`);
      continue;
    }

    // 路径 2：正文无独立候选/apply 凭据时，仅允许明确 kept 保留（绝不凭现场摘要取得 ownedAfter 撤回权）
    if (rel === STORY) {
      if (result && result.sha256 === hash(item) && item?.bytes && result.kept?.trim()) {
        if (hash(record.before[rel]) !== hash(item)) {
          provisionalPreserved[rel] = {
            before_sha256: hash(record.before[rel]),
            observed_sha256: hash(item),
            kept: result.kept.trim(),
            mode: 'kept_external_preserved',
          };
        }
      } else {
        pending.push(`${STORY} 缺少本轮独立作者候选或 --action apply 凭据，仅凭现场摘要不得取得正文写后归属；请编辑本轮候选（AR/story-src/updates/${id}/candidates/story.md）并执行 --action apply 后再关闭，或未改稿时提供 kept 说明`);
      }
      continue;
    }

    // 路径 3：非正文二进制/图源/附件目标沿用原写集与字节冲突保护，不做文本自动合并
    if (result && result.sha256 === hash(item) && (item?.bytes || result.deleted === true)) {
      if (hash(record.before[rel]) === hash(item)) {
        if (!result.kept?.trim()) pending.push(rel + ' 未变，请说明保留依据');
      } else if (result.kept?.trim()) {
        provisionalPreserved[rel] = {
          before_sha256: hash(record.before[rel]),
          observed_sha256: hash(item),
          kept: result.kept.trim(),
          mode: 'kept_external_preserved',
        };
      } else {
        provisionalOwned[rel] = item;
      }
    } else {
      pending.push(rel + ' 缺本轮写后实物或摘要不符');
    }
  }

  let finalStorySha = null;
  let finalFigures = null;
  const storyErrors = [];
  if (Object.hasOwn(provisionalOwned, STORY) || !pending.length) {
    try {
      const storyBuf = fs.readFileSync(paths.storyPath);
      finalStorySha = sha256Hex(storyBuf);
      const storyText = storyBuf.toString('utf8');
      const assets = figureAssets(paths.featureRoot, storyText);
      finalFigures = assets.map(a => ({ id: a.id, path: a.path, sha256: a.sha256 }));
      const figCheck = validateDraftFigureSources(paths.featureRoot, storyText);
      if (!figCheck.ok) storyErrors.push(...figCheck.problems);
      // 关闭前核对最终正文确定性编号与图题（只读报位置与预期值，绝不静默改稿）
      const numCheck = renumberStory(storyText);
      for (const gap of numCheck.gaps) {
        storyErrors.push(`正文编号跳级：${gap.reason}`);
      }
      for (const chg of numCheck.changes) {
        if (!chg.error) continue;
        storyErrors.push(`正文第 ${chg.line} 行编号/图题/内链失序：当前「${chg.before.trim()}」，预期「${chg.after.trim()}」（可在作者候选上执行 prepare --renumber 后合并重交）`);
      }
    } catch (error) { storyErrors.push(error.message); }
  }
  if (storyErrors.length) {
    pending.push(...storyErrors);
    // 正文自身图源或确定性编号未通过时，不提前锁死 AR/story.md 归属，以便作者修订或经 author_candidate 重交
    delete provisionalOwned[STORY];
    delete provisionalPreserved[STORY];
  }

  // 合并通过单件自身校验的新归属与外部人改保护记录
  for (const [rel, snap] of Object.entries(provisionalOwned)) {
    record.ownedAfter[rel] = snap;
  }
  for (const [rel, ext] of Object.entries(provisionalPreserved)) {
    record.preservedExternal ??= {};
    record.preservedExternal[rel] = ext;
  }

  for (const row of prep.opinions.filter(r => r.decision?.outcome === 'accepted')) {
    for (const rel of row.targets ?? [STORY]) {
      if (!Object.hasOwn(record.ownedAfter, rel)) pending.push('已采纳意见 ' + row.index + ' 尚无对应实物 ' + rel);
    }
  }

  // 原已引用资产发生未纳入本轮写集的变化时，不能关成可撤回，先列出真实冲突并保留前像与人改
  const targetSet = new Set(prep.targets);
  for (const asset of record.originalAssets ?? []) {
    if (!asset?.path || targetSet.has(asset.path)) continue;
    try {
      const cur = snapshot(resolveAuthorizedPath(paths.root, [paths.featureRoot], path.resolve(paths.featureRoot, asset.path)));
      if (!cur || cur.sha256 !== asset.sha256) {
        pending.push(`原已引用资产 ${asset.path} 在本轮写集之外发生变化（写前 ${String(asset.sha256).slice(0, 12)}，现件 ${cur?.sha256 ? cur.sha256.slice(0, 12) : '缺失'}），保留前像与人改，不能关成可撤回`);
      }
    } catch (error) {
      pending.push(`原已引用资产 ${asset.path} 不可核实（${error.message}）`);
    }
  }
  record.pending = pending;
  if (!pending.length) {
    record.status = 'closed';
    record.closed_at = new Date().toISOString();
    record.closed_story_sha256 = finalStorySha;
    record.closed_figures = finalFigures ?? [];
    record.closed_materials = snapshotProcessedMaterials(paths);
    const closeBasis = (options?.basisIdentity && typeof options.basisIdentity === 'object' && Object.keys(options.basisIdentity).length)
      ? options.basisIdentity
      : (record.closed_materials?.digest ? { materials_digest: record.closed_materials.digest } : { local_story_only: true });
    const closeStoryBytes = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath) : null;
    record.closed_edition = buildStoryEdition({
      storyBytes: closeStoryBytes,
      figureAssets: record.closed_figures,
      basisIdentity: closeBasis,
    });
    record.completed_by = completedBy(paths.root, record.input.actor);
  }
  atomicWriteJson(file, record);
  return { ...updatePrepare(paths, record), ok: !pending.length };
}

function ordinaryLinkReferences(story) {
  const lines = String(story ?? '').split(/\r?\n/);
  const fenced = new Set();
  for (const f of fenceRanges(lines)) {
    for (let i = f.from; i <= f.to; i++) fenced.add(i);
  }
  const refs = [];
  lines.forEach((line, i) => {
    if (fenced.has(i)) return;
    for (const link of markdownLinks(line).links) {
      if (link.image || /^(?:https?:|mailto:|data:|#)/i.test(link.target)) continue;
      let decoded = null;
      try { decoded = decodeURIComponent(link.target.split(/[?#]/)[0]); } catch { continue; }
      if (!decoded || path.isAbsolute(decoded)) continue;
      const rel = path.posix.normalize('AR/' + decoded.replace(/\\/g, '/'));
      if (!rel || rel === 'AR' || rel.startsWith('..') || rel === STORY) continue;
      refs.push({ id: rel, path: rel });
    }
  });
  return refs;
}

function retainedStory(before, owned, current, temp, hasPreservedExternal = false) {
  if (!current) throw new Error('现场正文不存在，先核对后续删除');
  if (!owned || hash(before) === hash(current)) return verifiedBytes(current, STORY);
  if (hash(owned) === hash(current) && !hasPreservedExternal) return verifiedBytes(before, STORY);
  const res = mergeStoryThreeWay(
    verifiedBytes(current, STORY).toString('utf8'),
    verifiedBytes(owned, STORY).toString('utf8'),
    verifiedBytes(before, STORY).toString('utf8'),
    temp,
  );
  if (!res.ok) {
    throw new Error(STORY + ' 人改冲突或无法合并，段落 ' + (res.conflictParagraph ?? '未知') + ' ' + res.error);
  }
  return res.bytes;
}

function writeAsset(dest, bytes) {
  if (bytes === null) { fs.rmSync(dest, { force: true }); return; }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const tmp = dest + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, bytes, { flag: 'wx' });
  try { fs.renameSync(tmp, dest); }
  finally { fs.rmSync(tmp, { force: true }); }
}

export function updateRestore(paths, id) {
  const { file, record } = updateRecord(paths, id);
  if (!record) throw new Error('没有本轮更新原件');
  if (record.status === 'restored') return updatePrepare(paths, record);
  const { before, ownedAfter, originalAssets } = record;
  if (!before[STORY]?.bytes) throw new Error('缺少本轮写前正文');
  const current = capture(paths, Object.keys(before));
  // 逐件比较 before、可证 ownedAfter 与现件：未触碰件不挡其他项；任一已变目标缺少可证 ownedAfter 时一律阻断，不能标整轮已撤回
  const perFile = Object.keys(before).map(rel => {
    const bSha = hash(before[rel]);
    const oSha = Object.hasOwn(ownedAfter, rel) ? hash(ownedAfter[rel]) : null;
    const cSha = hash(current[rel]);
    let ownership;
    if (bSha === cSha) ownership = 'unchanged';
    else if (!Object.hasOwn(ownedAfter, rel)) ownership = 'unknown_unowned';
    else if (cSha === oSha && !record.preservedExternal?.[rel]) ownership = 'owned_match';
    else ownership = 'owned_human_edited';
    return { path: rel, before_sha256: bSha, owned_after_sha256: oSha, current_sha256: cSha, ownership };
  });
  const unownedChanged = perFile.filter(f => f.ownership === 'unknown_unowned');
  if (!Object.keys(ownedAfter).length || unownedChanged.length > 0) {
    const reason = !Object.keys(ownedAfter).length ? 'no_confirmed_after_snapshot' : 'partial_unowned_changes';
    return {
      ...updatePrepare(paths, record),
      ok: false,
      status: 'restore_blocked',
      reason,
      message: unownedChanged.length
        ? `存在缺少已核写后归属的现场变化（${unownedChanged.map(f => f.path).join('、')}），保留现场且不得标整轮已撤回；请逐件核对后决定保留或手工回退`
        : '本轮仅有写前快照而无已核实的写后归属，保留现场且不自动覆盖未知差异；请先逐件核对后决定保留或手工回退',
      files: perFile,
    };
  }
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'story-restore-'));
  try {
    const story = retainedStory(before[STORY], ownedAfter[STORY], current[STORY], temp, Boolean(record.preservedExternal?.[STORY]));
    const retained = story.toString('utf8');
    const planned = new Map(), keep = new Set();
    const mirror = path.join(temp, 'feature');
    fs.mkdirSync(mirror);
    const stage = (rel, bytes) => {
      const dest = resolveAuthorizedPath(mirror, [mirror], path.resolve(mirror, rel));
      writeAsset(dest, bytes);
    };
    // 原图按写前字节暂存。仍有人工引用的图则用现场解析，不能先把共享依赖换成旧版。
    const existing = rel => snapshot(resolveAuthorizedPath(paths.root, [paths.featureRoot], path.resolve(paths.featureRoot, rel)));
    for (const [rel, owned] of Object.entries(ownedAfter)) {
      if (rel === STORY) continue;
      target(paths, rel);
      if (!Object.hasOwn(before, rel)) throw new Error('缺少写前快照 ' + rel);
      if (hash(current[rel]) === hash(before[rel])) continue;
      if (hash(current[rel]) !== hash(owned)) throw new Error('后续人改与撤回争用 ' + rel);
      planned.set(rel, verifiedBytes(before[rel], rel));
    }
    for (const { path: rel, sha256 } of originalAssets) {
      const bytes = planned.has(rel) ? planned.get(rel) : verifiedBytes(existing(rel), rel);
      if (!bytes || sha256Hex(bytes) !== sha256) throw new Error('原图或依赖缺少同版备份 ' + rel);
      stage(rel, bytes);
    }
    const oldRefs = figureReferences(textOf(before[STORY]));
    const wanted = new Map();
    for (const ref of figureReferences(retained)) {
      const match = oldRefs.findIndex(old => old.path === ref.path && old.id === ref.id);
      if (match >= 0) oldRefs.splice(match, 1);
      const from = match < 0 ? paths.featureRoot : mirror;
      for (const asset of figureFiles(from, ref)) {
        const prior = wanted.get(asset.path);
        if (prior && prior.sha256 !== asset.sha256)
          throw new Error('图版本冲突 ' + prior.owner + ' 与 ' + ref.path + ' 需要不同版本的 ' + asset.path + '，请分开引用后再撤回');
        wanted.set(asset.path, { owner: ref.path, sha256: asset.sha256, retain: match < 0 || prior?.retain });
      }
    }
    const oldLinks = ordinaryLinkReferences(textOf(before[STORY]));
    for (const ref of ordinaryLinkReferences(retained)) {
      const match = oldLinks.findIndex(old => old.path === ref.path);
      if (match >= 0) oldLinks.splice(match, 1);
      const from = match < 0 ? paths.featureRoot : (fs.existsSync(path.resolve(mirror, ref.path)) ? mirror : paths.featureRoot);
      const filePath = path.resolve(from, ref.path);
      if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) continue;
      const assets = /\.svg$/i.test(ref.path)
        ? figureFiles(from, ref)
        : [{ id: ref.id, path: ref.path, sha256: sha256Hex(fs.readFileSync(filePath)) }];
      for (const asset of assets) {
        const prior = wanted.get(asset.path);
        if (prior && prior.sha256 !== asset.sha256)
          throw new Error('图版本冲突 ' + prior.owner + ' 与 ' + ref.path + ' 需要不同版本的 ' + asset.path + '，请分开引用后再撤回');
        wanted.set(asset.path, { owner: ref.path, sha256: asset.sha256, retain: match < 0 || prior?.retain });
      }
    }
    for (const [rel, need] of wanted) {
      if (!need.retain) continue;
      const bytes = verifiedBytes(existing(rel), rel);
      if (!bytes || sha256Hex(bytes) !== need.sha256) throw new Error('人改图或依赖在比较期间变化 ' + rel);
      stage(rel, bytes);
      if (planned.delete(rel)) keep.add(rel);
    }
    const required = figureAssets(mirror, retained);
    if (canonicalJson(hashes(current)) !== canonicalJson(hashes(capture(paths, Object.keys(before)))))
      throw new Error('比较期间现场发生变化，请重新检查');
    if (sha256Hex(story) !== hash(current[STORY])) planned.set(STORY, story);
    const applied = [];
    try {
      for (const [rel, bytes] of [...planned].sort((a, b) => Number(!a[1]) - Number(!b[1]))) {
        writeAsset(target(paths, rel), bytes);
        applied.push(rel);
      }
      const check = fs.readFileSync(paths.storyPath);
      if (!check.equals(story) || canonicalJson(figureAssets(paths.featureRoot, check.toString('utf8'))) !== canonicalJson(required))
        throw new Error('撤回后图文与预期不符');
      record.status = 'restored';
      record.restored_at = new Date().toISOString();
      atomicWriteJson(file, record);
    } catch (error) {
      for (const rel of applied.reverse()) writeAsset(target(paths, rel), verifiedBytes(current[rel], rel));
      throw error;
    }
    return { status: 'restored', restored: applied, kept: [...keep], story_sha256: sha256Hex(story) };
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}
