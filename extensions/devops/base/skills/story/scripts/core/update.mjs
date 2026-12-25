import fs from 'node:fs';
import os from 'node:os';
import { spawnSync } from 'node:child_process';
import { figureAssets, figureFiles, figureReferences, stagedSvgFacts } from './figures.mjs';
import { checkStoryInMemory, loadChapterContract, readStoryInputs, storyReader } from './story-check.mjs';
import { fenceRanges, renumberStory } from './story-doc.mjs';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { compareUpdateBaseline, snapshotProcessedMaterials } from './update-comparison.mjs';
import { scopeChanges, selectionScope } from './material-inventory.mjs';
import path from 'node:path';
import { readEnvironmentVersions } from './usage.mjs';
import { atomicWriteJson, canonicalJson, readJsonOrNull, resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';

const STORY = 'AR/story.md';
const { update_files: { editable } } = loadChapterContract();

export function updateRecord(paths, id) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id ?? '')) throw new Error('请提供本轮 --update-id');
  resolveAuthorizedPath(paths.root, [paths.root], paths.featureRoot);
  const dir = path.join(paths.srcDir, 'updates', id);
  const file = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(dir, 'record.json'));
  const record = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
  if (record && (record.feature !== paths.feature || record.update_id !== id)) throw new Error('更新记录与本次身份不符');
  return { dir, file, record };
}

function listUpdateRecords(paths) {
  const dir = path.join(paths.srcDir, 'updates');
  if (!fs.existsSync(dir)) return [];
  const rows = [];
  for (const ent of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const file = path.join(dir, ent.name, 'record.json');
    if (!ent.isDirectory() || !fs.existsSync(file)) continue;
    try {
      const rec = JSON.parse(fs.readFileSync(file, 'utf8'));
      rows.push({
        update_id: rec.update_id ?? ent.name, status: rec.status ?? 'open', request: rec.input?.request ?? null,
        targets: rec.input?.targets ?? [], sources: rec.input?.sources ?? [], started_at: rec.started_at ?? null, closed_at: rec.closed_at ?? null,
        pending: rec.pending ?? [], record: rec,
      });
    } catch (e) {
      rows.push({ update_id: ent.name, status: 'corrupt', error: String(e?.message ?? e), record: null });
    }
  }
  return rows;
}

/** 最近一次没有撤回的已结案更新，和各轮已经处理过的来稿摘要。`except` 是正在办的那一轮。 */
function closedBaseline(all, except = null) {
  const closed = all.filter(r => r.status === 'closed' && r.update_id !== except)
    .sort((a, b) => String(a.closed_at ?? '').localeCompare(String(b.closed_at ?? '')) || a.update_id.localeCompare(b.update_id));
  return { last: closed.at(-1) ?? null, seen: new Set(closed.flatMap(r => Object.values(r.record.incoming ?? {}).map(hash))) };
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

/** 不指定编号时的只读盘点。`host` 给出盘点、归属和材料是否已定。 */
export function updateStatusInventory(paths, host) {
  const { inventory, context, adoptedMaterials, settled } = host, owner = host.owner();
  const all = listUpdateRecords(paths), open = all.filter(r => r.status === 'open'), corrupt = all.filter(r => r.status === 'corrupt');
  const { last, seen } = closedBaseline(all), storyExists = fs.existsSync(paths.storyPath);
  const current = open.length === 1 ? open[0].record : null;
  const comparison = compareUpdateBaseline(paths, {
    lastClosed: last?.record ?? null, delivery: host.delivery, currentRecord: current,
    storyText: storyExists ? fs.readFileSync(paths.storyPath, 'utf8') : null, inventory, receiptPath: host.receiptPath, settled, seen, read: limited(paths, host, current?.input.targets ?? []),
  });
  const strip = ({ record: _r, ...meta }) => meta, openSummaries = open.map(strip);
  const pending = [], nextActions = [];
  if (host.scope && !host.scope.publication) pending.push(context.ambiguous_request ? '有几张原请求都管着这份稿，用 --request-file 指明一张以后才能核它的图和附件' : '原请求现在查不清，正文引用的图和附件都没有核，恢复宿主查询后重跑');
  if (corrupt.length) pending.push(`存在损坏的更新记录：${corrupt.map(c => c.update_id).join('、')}`);
  if (openSummaries.length === 1) {
    pending.push(`存在在途更新 ${openSummaries[0].update_id}（${openSummaries[0].request ?? '无摘要'}）`);
    nextActions.push(`续办已有更新：传 --update-id ${openSummaries[0].update_id} 核对 prepare / feedback / apply，不得另建重复记录覆盖`);
  } else if (openSummaries.length > 1) {
    pending.push(`存在 ${openSummaries.length} 个并发在途更新（${openSummaries.map(o => o.update_id).join('、')}），请按差异明确指定 --update-id`);
    nextActions.push('按 open_updates 差异列表显式指定 --update-id 续办目标更新，禁止按文件修改时间猜单');
  }
  if (comparison.pending_inbox.length) {
    pending.push(`收件箱尚有 ${comparison.pending_inbox.length} 份待导入件`);
    nextActions.push('先确认本轮材料范围并对待导入件执行 import，再比较与决定下一步');
  }
  if (!storyExists) {
    pending.push(`还没有 Story 正文（${STORY}），不造空稿、不分配更新编号、不记账`);
    nextActions.push(context.request_file ? `把本轮新事实交回原请求 ${context.request_file} 的设计责任方，确认接收后再决定是否成稿`
      : context.related_requests?.some(r => r.output_root) ? '这张单的稿可能交付在别处：从 host_context.related_requests 按来由选一张，用 --request-file 指明后再看'
      : '先完成材料导入并沿原生需求受理或设计入口承接，不得先调用 update inputs 造空稿开轮');
  } else if (owner.result === 'request') {
    nextActions.push(`这份稿由原请求 ${owner.request_file} 在办，把意见和依据交回那里改一次，不在这里开轮`);
  } else if (!openSummaries.length && !comparison.pending_inbox.length) {
    nextActions.push('需要编辑既有稿时，再以最终 sources、targets、opinions 调用一次 --action inputs');
  }
  return {
    ok: true, readonly: true, mode: storyExists ? 'draft_inventory' : 'no_draft_inventory', feature: paths.feature, update_id: null,
    has_story: storyExists, story_path: STORY, story_sha256: comparison.current_story_sha256, draft_owner: owner, host_context: context,
    resume_point: openSummaries.length === 1 ? openSummaries[0] : null, open_updates: openSummaries,
    last_closed_update: last ? strip(last) : null, corrupt_updates: corrupt.map(strip),
    inventory, adopted_materials: adoptedMaterials, comparison, pending, next_actions: nextActions,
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

const candidateDir = id => `AR/story-src/updates/${id}/candidates`;
/** 目标在本轮候选目录里的位置，与它在 `AR/` 下的相对位置相同。 */
const candidateRel = (id, rel) => `${candidateDir(id)}/${rel.slice(3)}`;
/** 一件候选的绝对路径。经链接或别名跳出本轮候选目录的不认。 */
function candidateFile(paths, id, rel) {
  const own = candidateRel(id, rel), dir = path.join(paths.featureRoot, ...candidateDir(id).split('/'));
  const abs = resolveAuthorizedPath(paths.root, [dir], path.join(paths.featureRoot, ...own.split('/')));
  if (path.relative(fs.realpathSync(paths.featureRoot), abs).split(path.sep).join('/') !== own) throw new Error('候选路径存在链接或别名 ' + own);
  return abs;
}
/** `view --candidate` 指的是哪一轮的候选正文和那一轮的目标。现稿、别处的文件和没有开过的轮次都不认，返回 null。 */
export function candidateTarget(paths, given) {
  const id = /^AR\/story-src\/updates\/([A-Za-z0-9][\w.-]*)\/candidates\/story\.md$/.exec(given.replace(/\\/g, '/').trim())?.[1];
  const targets = id ? updateRecord(paths, id).record?.input.targets : null;
  return targets && fs.existsSync(candidateFile(paths, id, STORY)) ? { rel: candidateRel(id, STORY), targets } : null;
}

function snapshot(file) {
  if (!fs.existsSync(file)) return null;
  const bytes = fs.readFileSync(file);
  return { sha256: sha256Hex(bytes), bytes: bytes.toString('base64') };
}
function hash(entry) { return entry?.sha256 ?? null; }
const same = (a, b) => hash(a) === hash(b);
const textOf = entry => Buffer.from(entry?.bytes ?? '', 'base64').toString('utf8');
const entryOf = text => { const bytes = Buffer.from(text, 'utf8'); return { sha256: sha256Hex(bytes), bytes: bytes.toString('base64') }; };
const hashes = files => Object.fromEntries(Object.entries(files).map(([rel, v]) => [rel, hash(v)]));
const capture = (paths, files) => Object.fromEntries(files.map(rel => [rel, snapshot(target(paths, rel))]));
const source = (paths, ref) => snapshot(resolveAuthorizedPath(paths.root, [paths.root], ref));

/**
 * 本轮能读的范围。没有原请求时按本单目录；有原请求时是它这次列出的件和本轮目标，定不下来或没读到时（`host.scope` 是空的）只有本轮目标。
 * 以前几轮写过哪些件只留作比较的依据，不替这次放宽。
 */
const scopeOf = (paths, host, targets = []) => ({
  root: paths.root, storyPath: `${paths.featureRel}/${STORY}`, outputRoot: paths.featureRel, extra: targets.map(rel => `${paths.featureRel}/${rel}`), delivery: host.scope,
});
/** 按这个范围读本单文件的函数；没有原请求时为 null，照本单目录读。范围外的件返回 undefined，不碰盘。 */
export function limited(paths, host, targets) {
  if (!host.scope) return null;
  const read = storyReader(paths.root, scopeOf(paths, host, targets));
  return rel => read(`${paths.featureRel}/${rel}`);
}

/** 一张图和它引用到的文件。读不成时只认它自己，别的图照查。 */
function filesOf(root, ref, read = null) {
  try { return figureFiles(root, ref, read); } catch {
    const at = path.resolve(root, ref.path), own = read ? read(ref.path) : fs.existsSync(at) && fs.readFileSync(at);
    return own ? [{ id: ref.id, path: ref.path, sha256: sha256Hex(own) }] : [];
  }
}
/** 正文显示的全部图。标记写坏、读不出引用时返回 null。 */
function shownFiles(root, text, read) {
  try { return [...new Map(figureReferences(text).flatMap(ref => filesOf(root, ref, read)).map(a => [a.path, a])).values()]; } catch { return null; }
}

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

/** 只改措辞、只让图更好读的不看材料。带了来稿、被评底稿或会改变行为的意见，就要先定本轮材料。 */
const needsMaterials = ({ opinions, sources, base }) => Boolean(sources.length || base || opinions.some(o => o.kind !== 'wording'));

export function updateInputs(paths, id, request, data, host) {
  const { file, record } = updateRecord(paths, id);
  const { targets = [STORY], sources = [], opinions = [], base = null } = data;
  const input = { request, targets, sources, opinions, base, actor: data.actor ?? null };
  const seed = (change) => {
    for (const rel of targets) {
      const cand = candidateFile(paths, id, rel), was = change.before[rel];
      if (!was || fs.existsSync(cand)) continue;
      fs.mkdirSync(path.dirname(cand), { recursive: true });
      fs.writeFileSync(cand, Buffer.from(was.bytes, 'base64'), { flag: 'wx' });
    }
  };
  if (record) {
    if (canonicalJson(input) !== canonicalJson(record.input)) throw new Error('更新编号已用于其他输入，请另选编号');
    if ((record.status ?? 'open') === 'open') seed(record);
    return updatePrepare(paths, record, host);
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
  const owner = host.owner();
  if (owner.result === 'request') return { ok: false, status: 'not_opened', ...handBack(owner) };
  let selection = null;
  if (needsMaterials(input)) {
    const settled = host.selection();
    if (!settled.ok) return { ...settled, status: 'not_opened' };
    selection = settled.selection;
  }
  const change = {
    feature: paths.feature, update_id: id, input, started_at: new Date().toISOString(),
    selection, materials: snapshotProcessedMaterials(paths),
    before, originalAssets: shownFiles(paths.featureRoot, textOf(before[STORY]), limited(paths, host, targets)) ?? [], reviewed: base ? source(paths, base) : null,
    incoming: Object.fromEntries(sources.map(ref => [ref, source(paths, ref)])), decisions: [], ownedAfter: {},
  };
  atomicWriteJson(file, change);
  seed(change);
  return updatePrepare(paths, change, host);
}

export const handBack = owner => ({
  reason: 'owned_by_request', request_file: owner.request_file, next_action: owner.next_action, owner: owner.owner,
  message: `这份稿由原请求 ${owner.request_file} 在办。把意见、依据和候选交回那里，由原作者只改一次，现稿没有动`,
});
export const notVerified = owner => ({
  reason: 'owner_unverified', request_file: owner.request_file, query: owner.reason ?? '宿主没有给出这张请求的完成结论', recovery: owner.recovery ?? '恢复宿主查询后用原编号重跑',
  message: '现在核不清这份稿归谁：可以比较、写候选、记意见，不写现稿',
});

/** 开轮以后材料选择或实物变了没有。先比当前选用记录，再把选中的原件和随附图从磁盘重读一遍。 */
function selectionChanges(paths, record) {
  if (!record.selection) return [];
  const now = readJsonOrNull(paths.materialsPath)?.notes?.source_selection ?? null, recorded = selectionScope(now);
  if (recorded.sha256 !== record.selection.scope_sha256) return scopeChanges(record.selection.scope, recorded.rows);
  const disk = selectionScope(now, { root: paths.root, featureRel: paths.materialRel });
  return disk.sha256 === recorded.sha256 ? [] : scopeChanges(recorded.rows, disk.rows);
}
const reselected = changed => ({
  reason: 'source_selection_changed', changed,
  message: `开轮以后材料变了：${changed.map(c => `${c.key}${c.image ? ` 的 ${c.image}` : ''} ${c.reason}`).join('；')}。误删误换的恢复原件后接着合入，确实改了选择就用新编号从现稿另开一轮`,
});

/** 开轮后用户更正过选择，或现在核不了：候选和记录都留着，不写现稿。核的是这一轮自己那句话，后来别的委托选了同样的材料也不能代替。 */
const corrected = (record, host) => {
  const held = record.selection ? host.corrected(record.selection) : null;
  return held && { ...held, message: held.reason === 'selection_corrected' ? '开轮以后用户更正过用哪些材料，这轮候选不能按原来的选择合入。按更正的话重新导入后，用新编号从现稿另开一轮' : '现在核不了这轮选定的材料是否仍然有效，先不写现稿' };
};

export function updatePrepare(paths, change, host, { renumber = false } = {}) {
  if (!change) throw new Error('本轮尚未保留原件，请先办理 inputs');
  const { input, before, ownedAfter = {}, reviewed, incoming, decisions } = change, open = (change.status ?? 'open') === 'open';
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
    if (!pending && open) {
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
  const storyText = current[STORY] ? textOf(current[STORY]) : '', { last, seen } = closedBaseline(listUpdateRecords(paths), change.update_id);
  const comparison = compareUpdateBaseline(paths, {
    lastClosed: last?.record ?? null, delivery: host.delivery, currentRecord: change, storyText: current[STORY] ? storyText : null,
    inventory: host.inventory, receiptPath: host.receiptPath, settled: Boolean(change.selection), seen, read: limited(paths, host, change.input.targets),
  });

  // 只在本轮候选里应用确定的编号差异，不改正式正文
  let renumbered = null;
  if (renumber) {
    if (!open) throw new Error(`更新 ${change.update_id} 已处于 ${change.status} 状态，禁止执行 --renumber`);
    const cand = candidateFile(paths, change.update_id, STORY), was = snapshot(cand) ?? before[STORY], next = renumberStory(textOf(was));
    const applied = !next.gaps.length && !next.ambiguous_links.length, after = applied ? entryOf(next.text) : was;
    if (applied) writeAsset(cand, Buffer.from(after.bytes, 'base64'));
    renumbered = {
      applied, candidate_path: candidateRel(change.update_id, STORY), sha256: hash(after), changed: applied && !same(was, after),
      changes: next.changes, updated_links: next.updated_links, ambiguous_links: next.ambiguous_links, gaps: next.gaps,
      ...(applied ? {} : { reason: '存在跳级缺口或歧义旧锚点，没有改写候选，请先核对 gaps 与 ambiguous_links' }),
    };
  }

  const inspect = storyText.split(/\r?\n/).flatMap((line, i) =>
    /^#{2,4} |!\[|^\||^(?:~~~|```)mermaid/.test(line) ? [{ line: i + 1, text: line }] : []);
  const numbering = renumberStory(storyText), changes = open ? selectionChanges(paths, change) : [], owner = open ? host.owner() : null;
  const held = open && !changes.length ? corrected(change, host) : null;
  return {
    feature: change.feature, update_id: change.update_id, request: input.request,
    status: change.status ?? 'open', before: hashes(before), current: hashes(current), ownedAfter: hashes(ownedAfter),
    candidate_dir: candidateDir(change.update_id), candidates: Object.fromEntries(input.targets.map(rel => [rel, candidateRel(change.update_id, rel)])),
    ...(open ? {
      apply_blocked_by: [
        ...(owner.result === 'request' ? [handBack(owner)] : owner.result === 'unknown' ? [notVerified(owner)] : []),
        ...(changes.length ? [reselected(changes)] : held ? [held] : []),
        ...(opinions.some(o => o.pending) ? [{ reason: 'pending_decisions', opinions: opinions.filter(o => o.pending).map(o => o.index), message: '这些意见还没有结论，先逐条 feedback' }] : []),
      ],
      decision_templates: opinions.filter(o => o.pending).map(o => ({ index: o.index, outcome: null, reason: null, ...(o.route === 'original_request' ? { authority: null } : {}) })),
    } : {}),
    selection: change.selection ? { ...change.selection, scope: undefined } : null,
    ...(change.applied ? { written: Object.fromEntries(Object.entries(change.applied).map(([rel, w]) => [rel, { sha256: hash(w.after), confirmed: w.confirmed ?? false, at: w.at ?? w.applied_at }])) } : {}),
    reviewed: hash(reviewed), sources, opinions, issues, targets: input.targets, inspect,
    numbering: {
      changed: numbering.changed, error_count: numbering.gaps.length + numbering.changes.filter(c => c.error).length, changes: numbering.changes,
      updated_links: numbering.updated_links, ambiguous_links: numbering.ambiguous_links, gaps: numbering.gaps,
    },
    ...(renumbered ? { renumber_applied: renumbered } : {}),
    comparison,
    ...(change.preservedExternal ? { preservedExternal: change.preservedExternal } : {}), ...(change.undo ? { undo: change.undo } : {}),
    pending: change.pending ?? [], started_at: change.started_at, closed_at: change.closed_at,
  };
}

export function updateFeedback(paths, id, data, host) {
  const { file, record } = updateRecord(paths, id);
  const prep = updatePrepare(paths, record, host);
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
  return updatePrepare(paths, record, host);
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

/**
 * 按段三方合并，以 `ours` 为主把 `base` 到 `theirs` 的变化放进来，不写冲突标记。
 * 有冲突时返回第几段和双方内容；`keepOurs` 时冲突段保留 `ours`，其余照合。
 */
function mergeStory(ours, base, theirs, { keepOurs = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'story-merge-'));
  try {
    const files = [ours, base, theirs].map((text, i) => {
      const file = path.join(dir, String(i));
      fs.writeFileSync(file, splitStoryParagraphs(text).map(p => JSON.stringify(p) + '\n\n').join(''));
      return file;
    });
    const run = spawnSync('git', ['merge-file', '-p', ...(keepOurs ? ['--ours'] : []), ...files], { encoding: 'utf8', maxBuffer: 16777216 });
    if (run.error || run.status === null || run.status < 0 || run.status > 127) throw Object.assign(new Error(`三方合并工具不可用或执行失败：${run.error?.message || run.stderr}`), { reason: 'merge_tool_failed' });
    const rows = run.stdout.split(/\r?\n/).filter(Boolean);
    if (!run.status) return { text: rows.map(v => JSON.parse(v)).join(''), conflicts: [] };
    const conflicts = [];
    let paragraph = 0, side = null;
    for (const row of rows) {
      if (row.startsWith('<<<<<<<')) { side = 'live'; conflicts.push({ paragraph: paragraph + 1, live: '', candidate: '' }); }
      else if (row.startsWith('=======')) side = 'candidate';
      else if (row.startsWith('>>>>>>>')) side = null;
      else {
        const text = JSON.parse(row);
        if (side) conflicts.at(-1)[side] += text;
        if (side !== 'candidate' && text.trim()) paragraph += 1;
      }
    }
    return { text: null, conflicts };
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}

function writeAsset(dest, bytes) {
  if (bytes === null) { fs.rmSync(dest, { force: true }); return; }
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const tmp = dest + '.' + process.pid + '.tmp';
  fs.writeFileSync(tmp, bytes, { flag: 'wx' });
  try { fs.renameSync(tmp, dest); }
  finally { fs.rmSync(tmp, { force: true }); }
}

/**
 * 本轮确实写下过的那一版，只来自脚本写后读回的字节；写了一半没读回的，只认再前一次写成的。
 * 现场碰巧相同、作者交回的摘要都不算。没有凭据时返回 undefined，删除返回 null。
 */
function written(paths, record, rel) {
  const w = record.applied?.[rel];
  if (w && Object.hasOwn(w, 'after')) {
    const own = w.confirmed ? w.after : w.prior;
    return same(own, record.before[rel]) ? undefined : own;
  }
  if (Object.hasOwn(record.ownedAfter ?? {}, rel)) return record.ownedAfter[rel];
  if (!w?.candidate_path) return undefined;
  const kept = snapshot(path.join(paths.featureRoot, ...w.candidate_path.split('/')));
  return kept && hash(kept) === w.candidate_sha256 ? kept : undefined;
}

/** 稿件检查发现的问题，去掉会随上文移动的行号，便于看出哪些是这次才有的。 */
function storyProblems(storyText, scope) {
  const contract = loadChapterContract(), res = checkStoryInMemory({ chapters: contract.chapters, headingCounters: contract.heading_counters, storyPath: scope.storyPath, ...readStoryInputs(scope.root, { ...scope, storyText }) });
  return { problems: new Map(res.problems.map(p => [p.replace(/第 [\d、]+ 行/g, ''), p])), unverified: res.described.unverified };
}

/** 正文这一步合出来是什么。`author` 只含本轮真正写进去的段落，别人已经写成一样的不算本轮的。 */
function storyStep(live, own, candidate) {
  const [L, P, C] = [live, own, candidate].map(textOf), merged = mergeStory(L, P, C);
  if (merged.conflicts.length || merged.text === L) return { conflicts: merged.conflicts, next: null };
  const author = mergeStory(P, L, merged.text);
  // 反着退一次要能回到现场，退不回就说明认不清哪些段是谁写的
  const back = author.conflicts.length ? author : mergeStory(merged.text, author.text, P);
  if (back.conflicts.length || back.text !== L) return { conflicts: back.conflicts, unclear: true, next: null };
  return { conflicts: [], next: entryOf(merged.text), author: entryOf(author.text) };
}

/**
 * 把本轮候选合入现稿。先重核归属和材料，再在内存里合好、查过，才按“图和附件、正文、删除”的次序写。
 * 任何一件被别人改成了别的内容，这次就一件都不写。
 */
export function updateApply(paths, id, { deletes = [] }, host) {
  const { file, record } = updateRecord(paths, id);
  if (!record) throw new Error('本轮尚未保留原件，请先办理 inputs');
  if ((record.status ?? 'open') !== 'open') throw new Error(`本轮更新 ${id} 已处于 ${record.status} 状态，禁止执行 apply`);
  const { before, input: { targets } } = record;
  if (!Array.isArray(deletes) || deletes.some(rel => rel === STORY || !targets.includes(rel))) throw new Error('deletes 只能列本轮目标里要删掉的图或附件');
  const blocked = (why) => ({ ok: false, status: 'apply_blocked', ...why, candidate_dir: candidateDir(id) });
  const owner = host.owner();
  if (owner.result !== 'free') return blocked(owner.result === 'request' ? handBack(owner) : notVerified(owner));
  const changes = selectionChanges(paths, record);
  if (changes.length) return blocked(reselected(changes));
  const held = corrected(record, host);
  if (held) return blocked(held);
  const prep = updatePrepare(paths, record, host), undecided = prep.opinions.filter(o => o.pending).map(o => o.index);
  if (prep.issues.length || undecided.length) {
    return blocked({ reason: 'pending_decisions_or_issues', issues: prep.issues, pending_opinions: undecided, decision_templates: prep.decision_templates, message: '本轮还有未决意见或待核问题，完成 feedback 后再合入' });
  }

  const live = capture(paths, targets), plan = [], foreign = [], already = [];
  for (const rel of targets) {
    const w = record.applied?.[rel], gone = deletes.includes(rel), cand = snapshot(candidateFile(paths, id, rel)), want = gone ? null : cand;
    const own = written(paths, record, rel), known = own === undefined ? before[rel] : own;
    if (!gone && !cand) continue;
    if (w?.confirmed && (gone ? w.after === null : hash(cand) === w.candidate_sha256)) continue; // 上次合入后没再改
    if (same(want, known)) continue;
    const row = { rel, before: live[rel], prior: known, candidate_sha256: hash(cand) };
    if (rel === STORY) {
      if (!live[rel]) { foreign.push({ path: rel, live_sha256: null, candidate_sha256: hash(cand), message: '现稿不在了' }); continue; }
      const step = storyStep(live[rel], known, cand);
      if (step.conflicts.length || step.unclear) {
        foreign.push({ path: rel, live_sha256: hash(live[rel]), candidate_sha256: hash(cand), conflicts: step.conflicts,
          message: step.conflicts.length ? `现稿第 ${step.conflicts.map(c => c.paragraph).join('、')} 段与候选改在同一处` : '现稿与候选的改动分不清先后' });
      }
      else if (step.next) plan.push({ ...row, bytes: step.next, after: step.author });
      else already.push(rel);
    } else if (same(live[rel], want)) already.push(rel);
    else if (same(live[rel], known) || same(live[rel], before[rel])) plan.push({ ...row, bytes: want, after: want });
    else foreign.push({ path: rel, live_sha256: hash(live[rel]), candidate_sha256: hash(cand), message: '开轮以后已被别人换过' });
  }
  if (foreign.length) {
    return blocked({ reason: 'live_changed', live_changed: foreign,
      message: `${foreign.map(f => `${f.path} ${f.message}`).join('；')}。这次一件都没有写。保留别人的版本就从候选里去掉这一处，要在它上面接着改就另开一轮` });
  }

  const raw = entry => (entry ? Buffer.from(entry.bytes, 'base64') : null), nextStory = plan.find(p => p.rel === STORY)?.bytes ?? snapshot(paths.storyPath);
  const overlay = new Map(plan.filter(p => p.rel !== STORY).map(p => [`${paths.featureRel}/${p.rel}`, raw(p.bytes)]));
  const scope = scopeOf(paths, host, targets);
  const none = { problems: new Map(), unverified: [] }, old = plan.length ? storyProblems(fs.readFileSync(paths.storyPath, 'utf8'), scope).problems : none.problems;
  const found = plan.length ? storyProblems(textOf(nextStory), { ...scope, overlay }) : none;
  const problems = [...found.problems].filter(([key]) => !old.has(key)).map(([, text]) => text), read = storyReader(paths.root, { ...scope, overlay });
  for (const { rel, bytes } of plan) {
    if (!bytes || !/\.svg$/i.test(rel)) continue;
    const facts = stagedSvgFacts(rel, p => read(`${paths.featureRel}/${p}`));
    if (facts.unread) continue; // 查不了，已列在 unverified
    if (facts.error || facts.problems?.length) problems.push(`${rel} ${facts.error ?? facts.problems.join('，')}`);
  }
  if (problems.length) {
    return blocked({ reason: 'story_check_failed', problems, message: '候选合入后稿件检查不过，现稿没有动。改候选后重新 apply，编号问题可先 prepare --renumber' });
  }

  // 先图和附件，后正文，最后删除：任何时刻正文都不指向还没写入或已经删掉的图
  plan.sort((a, b) => (a.bytes ? a.rel === STORY : 2) - (b.bytes ? b.rel === STORY : 2));
  const prior = structuredClone(record.applied ?? {}), done = [];
  try {
    for (const p of plan) {
      const at = target(paths, p.rel);
      if (!same(snapshot(at), p.before)) throw new Error(`${p.rel} 在合入期间被改动`);
      const row = { candidate_sha256: p.candidate_sha256, prior: p.prior, after: p.after, live_sha256: hash(p.bytes), confirmed: false, at: new Date().toISOString() };
      record.applied = { ...(record.applied ?? {}), [p.rel]: row };
      atomicWriteJson(file, record);
      writeAsset(at, raw(p.bytes));
      done.push(p);
      if (!same(snapshot(at), p.bytes)) throw new Error(`${p.rel} 写后读回不一致`);
      row.confirmed = true;
      atomicWriteJson(file, record);
    }
  } catch (error) {
    for (const p of done.reverse()) writeAsset(target(paths, p.rel), raw(p.before));
    record.applied = prior;
    atomicWriteJson(file, record);
    throw new Error(`${error.message}，本次写过的已还原，请重新核对现场后再 apply`);
  }
  return { ...settle(paths, file, record, {}, host), ok: true, applied: plan.length > 0, applied_files: plan.map(p => p.rel),
    ...(already.length ? { already_present: already } : {}), ...(found.unverified.length ? { unverified: found.unverified } : {}), ...(old.size && plan.length ? { existing_problems: [...old.values()] } : {}) };
}

/** 逐个目标认定这一轮留下了什么：能证明是本轮写的直接登记，其余要作者写明 `kept`，进 `template`。 */
function judge(paths, record, results, host) {
  const owned = {}, preserved = {}, template = {}, pending = [], read = storyReader(paths.root, scopeOf(paths, host, host.scope ? [] : (record.originalAssets ?? []).map(a => a.path)));
  const id = record.update_id, keptOf = rel => String(results?.[rel]?.kept ?? '').trim();
  for (const rel of record.input.targets) {
    const now = snapshot(target(paths, rel)), was = record.before[rel], own = written(paths, record, rel), cand = snapshot(candidateFile(paths, id, rel));
    const w = record.applied?.[rel], kept = keptOf(rel);
    const unapplied = cand && (w?.confirmed ? hash(cand) !== w.candidate_sha256 : !same(cand, was) && !same(cand, now)) && !same(cand, own);
    const note = mode => { preserved[rel] = { before_sha256: hash(was), ...(own !== undefined ? { author_sha256: hash(own) } : {}), observed_sha256: hash(now), ...(kept ? { kept } : {}), mode }; };
    if (unapplied && !kept) {
      pending.push(`${rel} 的候选还没有合入，先 apply，或写明 kept 放弃这处候选`);
    } else if (own !== undefined && same(own, now)) { owned[rel] = own; continue; }
    else if (own && now && rel === STORY) {
      const back = mergeStory(textOf(now), textOf(own), textOf(was)), again = back.conflicts.length ? back : mergeStory(back.text, textOf(was), textOf(own));
      if (!again.conflicts.length && again.text === textOf(now)) { owned[rel] = own; note('merged_with_human_edits'); continue; }
    }
    if (kept) { if (own !== undefined || !same(now, was)) note('kept_external_preserved'); continue; }
    template[rel] = { evidence: own === undefined ? null : 'applied', ...(own === undefined ? {} : { live_changed: !same(own, now) }), observed_sha256: hash(now), kept: null };
    if (!unapplied) pending.push(own === undefined ? `${rel} ${same(now, was) ? '没有改动' : '现场的改动不是本轮写的'}，请写明保留依据 kept` : `${rel} 合入以后又被改过，请写明保留依据 kept，或改候选再合入`);
  }
  // 没打算动的已引用图被别人换过，或现在已不在可读范围：先列出，写明 kept 才放行，不归本轮
  for (const asset of record.originalAssets ?? []) {
    if (record.input.targets.includes(asset.path)) continue;
    const now = read(`${paths.featureRel}/${asset.path}`), sha = now ? sha256Hex(now) : null;
    if (sha === asset.sha256) continue;
    if (keptOf(asset.path)) { preserved[asset.path] = { before_sha256: asset.sha256, observed_sha256: sha, kept: keptOf(asset.path), mode: 'outside' }; continue; }
    template[asset.path] = { evidence: null, outside: true, observed_sha256: sha, kept: null };
    pending.push(`不在本轮目标里的 ${asset.path} ${now === undefined ? '现在不在可读范围，没有核它变没变' : `在开轮以后被${now ? '换过' : '删掉'}`}，看过后写明 kept`);
  }
  return { owned, preserved, template, pending };
}

/** 能结案就结案，否则存下未决项并交回 `close_template`。 */
function settle(paths, file, record, results, host) {
  const prep = updatePrepare(paths, record, host), { owned, preserved, template, pending } = judge(paths, record, results, host);
  pending.unshift(...prep.issues, ...prep.opinions.filter(o => o.pending).map(o => `意见 ${o.index} 未决`));
  for (const row of prep.opinions.filter(o => o.decision?.outcome === 'accepted')) {
    for (const rel of row.targets ?? [STORY]) if (written(paths, record, rel) === undefined) pending.push(`已采纳意见 ${row.index} 尚无对应实物 ${rel}`);
  }
  record.pending = pending;
  if (!pending.length) {
    const story = snapshot(paths.storyPath);
    Object.assign(record, {
      status: 'closed', closed_at: new Date().toISOString(), ownedAfter: owned, ...(Object.keys(preserved).length ? { preservedExternal: preserved } : {}),
      closed_story_sha256: hash(story), closed_figures: shownFiles(paths.featureRoot, textOf(story), limited(paths, host, record.input.targets)),
      closed_materials: record.materials ?? snapshotProcessedMaterials(paths),
      // 业务完成时就取能确认的版本，锁超时或坏账不得把它推迟到补记时
      completed_by: readEnvironmentVersions(paths.root, record.input.actor),
    });
  }
  atomicWriteJson(file, record);
  return { ...updatePrepare(paths, record, host), ...(pending.length ? { close_template: template } : {}) };
}

export function updateClose(paths, id, results, host) {
  const { file, record } = updateRecord(paths, id);
  if (!record) throw new Error('本轮尚未保留原件，请先办理 inputs');
  if (record.undo || record.status === 'restored') throw new Error('本轮已撤回');
  if (record.status === 'closed') return updatePrepare(paths, record, host);
  const done = settle(paths, file, record, results, host);
  return { ...done, ok: done.status === 'closed' };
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

/** 保留的正文还用着哪些文件：`now` 是后来的人加的引用，`old` 是写前就有的引用。读不出引用时返回 null。 */
function stillUsed(paths, retained, beforeText, mirror, read) {
  const prior = [...figureReferences(beforeText), ...ordinaryLinkReferences(beforeText)], now = [], old = [];
  for (const ref of [...figureReferences(retained), ...ordinaryLinkReferences(retained)]) {
    const at = prior.findIndex(p => p.path === ref.path && p.id === ref.id);
    if (at >= 0) prior.splice(at, 1);
    if (at < 0) now.push([ref.path, ...filesOf(paths.featureRoot, ref, read).map(f => f.path)]);
    else old.push(filesOf(mirror, ref).map(f => f.path));
  }
  return { now, old };
}

/**
 * 撤回这一轮确实写下的部分：每件比较写前、本轮写后和现场，证明不了归属的、后来有人改过的都保留。
 * 正文按段退，冲突段保留现场；仍被保留段落引用的图和依赖一起留下。不动远端，不改账本。
 * 要写之前和合入一样先核稿归谁：在办的请求管着现稿，或现在核不清，就一件都不写，只说清本来要退哪几件。
 */
export function updateRestore(paths, id, host) {
  const { file, record } = updateRecord(paths, id);
  if (!record) throw new Error('没有本轮更新原件');
  const { before } = record, beforeStory = before[STORY];
  if (!beforeStory?.bytes) throw new Error('缺少本轮写前正文');
  for (const [rel, entry] of Object.entries(before)) if (entry && sha256Hex(Buffer.from(entry.bytes, 'base64')) !== entry.sha256) throw new Error('备份摘要不符 ' + rel);
  const live = capture(paths, Object.keys(before)), files = new Map(), plan = new Map();
  const say = (rel, result, reason = null) => files.set(rel, { path: rel, result, ...(reason ? { reason } : {}) });
  const undone = new Set((record.undo?.files ?? []).filter(f => f.result === 'reverted').map(f => f.path));
  let retained = live[STORY] ? textOf(live[STORY]) : '';
  for (const rel of Object.keys(before)) {
    const own = undone.has(rel) ? undefined : written(paths, record, rel);
    if (same(live[rel], before[rel])) say(rel, 'kept', 'unchanged');
    else if (own === undefined) say(rel, 'kept', 'no_after_evidence');
    else if (same(live[rel], own)) { plan.set(rel, before[rel]); say(rel, 'reverted'); }
    else if (rel !== STORY || !live[rel]) say(rel, 'kept', 'edited_after');
    else {
      const texts = [textOf(live[rel]), textOf(own), textOf(before[rel])], whole = mergeStory(...texts), part = whole.conflicts.length ? mergeStory(...texts, { keepOurs: true }) : whole;
      if (part.text !== texts[0]) plan.set(rel, entryOf(part.text));
      if (whole.conflicts.length) say(rel, 'conflict', `第 ${whole.conflicts.map(c => c.paragraph).join('、')} 段后来又被改过${plan.has(rel) ? '，其余段已退回' : ''}`);
      else say(rel, plan.has(rel) ? 'reverted' : 'kept', plan.has(rel) ? null : 'edited_after');
    }
  }
  if (plan.has(STORY)) retained = textOf(plan.get(STORY));
  const finish = (status) => {
    const rows = [...files.values()].map(f => ({ ...f, sha256: hash(snapshot(target(paths, f.path))) }));
    return { ok: status !== 'restore_blocked', status, files: rows, restored: [...plan.keys()], story_sha256: hash(snapshot(paths.storyPath)) };
  };
  const owner = plan.size ? host.owner() : null;
  if (owner && owner.result !== 'free') {
    const why = owner.result === 'request' ? { ...handBack(owner), message: '这份稿现在由原请求在办，撤回会盖掉它正在用的稿，现场没有动。要退的改动交给原请求处理，或等它办完后用原编号重跑' }
      : { ...notVerified(owner), message: '现在核不清这份稿归谁，现场没有动' };
    const would_restore = [...plan].map(([rel, entry]) => ({ path: rel, live_sha256: hash(live[rel]), restore_sha256: hash(entry) }));
    for (const { path: rel } of would_restore) say(rel, 'kept', why.reason);
    return { ...finish('restore_blocked'), restored: [], would_restore, ...why };
  }

  const keep = (rel, result, reason) => { plan.delete(rel); say(rel, result, reason); }, read = limited(paths, host, Object.keys(before));
  const onDisk = rel => { const at = path.join(paths.featureRoot, ...rel.split('/')); return read ? read(rel) : fs.existsSync(at) ? fs.readFileSync(at) : null; };
  const mirror = fs.mkdtempSync(path.join(os.tmpdir(), 'story-restore-'));
  try {
    // 写前的样子：要退回的取写前字节，其余取现场
    for (const rel of new Set([...(record.originalAssets ?? []).map(a => a.path), ...[...plan.keys()].filter(rel => rel !== STORY)])) {
      const bytes = plan.has(rel) ? plan.get(rel) && Buffer.from(plan.get(rel).bytes, 'base64') : onDisk(rel);
      if (bytes) writeAsset(resolveAuthorizedPath(mirror, [mirror], path.resolve(mirror, rel)), bytes);
    }
    let used = null;
    try { used = stillUsed(paths, retained, textOf(beforeStory), mirror, read); } catch { /* 下面按读不清处理 */ }
    const planned = () => [...plan.keys()].filter(rel => rel !== STORY);
    if (!used) for (const rel of planned()) keep(rel, 'kept', '保留的正文里有读不出的图引用，不能确定它是否还在用');
    else {
      const now = new Set(used.now.flat()), wrote = planned().some(rel => now.has(rel));
      for (const rel of planned()) if (now.has(rel)) keep(rel, ...(used.old.some(group => group.includes(rel)) ? ['conflict', '保留的段落和写前的段落要用它的不同版本'] : ['kept', 'still_referenced']));
      // 旧图要用的件被留在新版时，这张旧图也保持现状，不拼出一张两版混合的图
      for (const group of used.old) {
        if (group.some(rel => files.get(rel)?.result === 'conflict')) for (const rel of group) if (plan.has(rel)) keep(rel, 'conflict', '它的依赖被保留的段落占用');
        for (const rel of group) if (files.get(rel)?.reason === 'edited_after') files.get(rel).note = '正文引用的这张图不是当时那一版';
      }
      // 图源目录里没被正文直接引用的数据和查看件，看不出是哪张图的；本轮写的图还留着时一起留下
      const linked = new Set([...now, ...used.old.flat()]);
      if (wrote) for (const rel of planned()) if (rel.startsWith('AR/story-src/') && !linked.has(rel)) keep(rel, 'kept', '可能还被保留的图使用');
    }
  } finally { fs.rmSync(mirror, { recursive: true, force: true }); }

  if (canonicalJson(hashes(live)) !== canonicalJson(hashes(capture(paths, Object.keys(before))))) throw new Error('比较期间现场发生变化，请重新检查');
  const done = [], raw = entry => (entry ? Buffer.from(entry.bytes, 'base64') : null), order = ([rel, entry]) => (entry ? (rel === STORY ? 1 : 0) : 2);
  if (!plan.size) return record.undo ? { ok: true, status: record.status, files: record.undo.files, restored: [], story_sha256: hash(live[STORY]) } : { ...finish('restore_blocked'), message: '没有一处能证明是本轮写的、又还保持原样，现场没有动' };
  try {
    for (const [rel, entry] of [...plan].sort((a, b) => order(a) - order(b))) {
      writeAsset(target(paths, rel), raw(entry));
      done.push(rel);
      if (!same(snapshot(target(paths, rel)), entry)) throw new Error(`撤回后读回不一致 ${rel}`);
    }
    // 没改动过的不影响“全部退回”
    const out = finish([...files.values()].every(f => f.result === 'reverted' || f.reason === 'unchanged') ? 'restored' : 'partially_restored');
    record.status = out.status;
    record.undo = { at: new Date().toISOString(), files: out.files };
    atomicWriteJson(file, record);
    return out;
  } catch (error) {
    for (const rel of done.reverse()) writeAsset(target(paths, rel), raw(live[rel]));
    throw error;
  }
}
