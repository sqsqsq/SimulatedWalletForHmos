#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { extensionRoot, isValidFeatureId, LEFTOVER_ENTERPRISE, readJsonOrNull, resolveAuthorizedPath, relDisplay, sha256Hex, sourceOf } from '../../../../hooks/shared/paths.mjs';
import { resolveInitTarget, resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import { confirmInteraction, findDraftOwner, publicationView, readBlueprint, readDelivery, resolveStoryContext } from '../../../../hooks/shared/framework-access.mjs';
import { buildInventory, dataFormat, describeInventory, entryKey, MaterialError, scopeChanges, selectionScope } from './material-inventory.mjs';
import { acquire, listBatchReceipts, readVerifiedBatchReceipt } from './material-batch.mjs';
import { deliveredSelection, resolveAdoptedMaterials } from './material-adoption.mjs';
import { importSources, previewSource, applyMeetingCorrections, retireSource, materializeScope } from './materials.mjs';
import { checkFile } from './story-check.mjs';
import { figureDrift, figureReader, readingWork, switchView } from './figures.mjs';
import { historyRoots, publicationStatus, publish } from './publish.mjs';
import { recordUsage, finalizeUsage } from './usage.mjs';
import { candidateTarget, handBack, limited, notVerified, updateInputs, updateRecord, updatePrepare, updateFeedback, updateApply, updateClose, updateRestore, updateStatusInventory } from './update.mjs';

const COMMANDS = {
  init: '<编号或目录> [--source-dir <目录>] [--out <批次目录>] [--request-file <原请求>]（给了原请求才返回材料问题）',
  status: '--feature <编号> [--request-file <原请求> | --operation-ref <本次操作>] [--receipt <回执路径>]（只读，含材料盘点、要问用户的问题与五个结论）',
  import: '--feature <编号> [--receipt <回执路径>] [--request-file <原请求> | --operation-ref <本次操作>] [--basis origin | --basis reply --question <实际问句> [--reply-ref <答复定位>] | --basis statement --message-quote <用户主动说的原话>|--message-ref <那句话的定位>] [--shown-inventory <提问时的盘点摘要>] [--confirm] [--data <差异JSON或文件> | --retire <相对键> | --meeting-corrections --meeting <路径> | --preview <文件> | --scope <JSON>]',
  check: '--feature <编号> [--request-file <原请求>] [--acceptance <JSON>]',
  view: '--feature <编号> [--request-file <原请求>] --mode status|prepare|mermaid|svg|toggle [--id <图号>] [--candidate <候选正文>] [--sync story|mirror]',
  update: '--feature <编号> [--request-file <原请求>] [--update-id <本轮编号>] --action status|inputs|prepare|feedback|apply|close|restore [--operation-quote <发起更新的原话>] [--operation-ref <本次操作>] [--receipt <回执路径>] [--renumber] [--request <原话>] [--data <JSON或文件>]（inputs 开轮，close 只收 {"<路径>":{"kept":"<保留理由>"}}）',
  feedback: '--text <原话> 或标准输入（无需单号，定位目标仓反馈 Skill）',
  publish: '--feature <编号> [--request-file <原请求>] --status [--remote] [--attachments <点名附件清单>] | --archive [--sha256 <摘要>] [--selection-sha256 <集合摘要> [--confirm-remote <JSON>]] [--attachments <点名附件清单>] | --archive --archive-id <归档号> --recover-only | --archive --archive-id <归档号> --resume-paths <逗号分隔的件> --confirm-remote <JSON> | --restore [--archive-id <归档号>] [--confirm-remote <JSON> | --cancel-conflict <版本>]',
  usage: '--finalize (--feature <编号> --run-id <运行号> | --request-file <原请求> | --feature <编号> | --direct --feature <编号> --evidence <检查报告>) [--candidate <路径>]',
};

const VALUE_FLAGS = new Set([
  '--project-root', '--feature', '--source-dir', '--out', '--receipt',
  '--preview', '--meeting', '--retire', '--scope', '--blueprint', '--component',
  '--acceptance', '--mode', '--id', '--sync', '--expected-story-sha', '--expected-mirror-sha', '--update-id', '--action', '--request', '--data',
  '--basis', '--question', '--reply-ref', '--message-quote', '--message-ref', '--shown-inventory', '--operation-ref', '--operation-quote',
  '--text', '--sha256', '--selection-sha256', '--confirm-remote', '--archive-id', '--cancel-conflict', '--attachments', '--resume-paths', '--request-file',
  '--run-id', '--evidence', '--candidate', '--agent', '--model',
]);
const SWITCHES = new Set(['--help', '--json', '--confirm', '--status', '--remote', '--archive', '--recover-only', '--restore', '--finalize', '--direct', '--renumber', '--recover-mirror', '--meeting-corrections']);

const FORBIDDEN_USAGE_FLAGS = new Set([
  '--spent', '--duration', '--seconds', '--success', '--author', '--committer', '--steps', '--elapsed',
]);

const RETIRED_COMMANDS = new Set(['next', 'decide', 'project', 'review', 'dispatch']);
const VALID_CLASSES = ['RR', 'SR', 'AR', 'UX', 'IMAGES', 'MEETING'];

function fail(rule, observed, file = '', extra = {}) {
  return { ok: false, error: { rule, observed, path: file }, deliverable: false, problems: [observed], ...extra };
}

function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map(), unknown = [];
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '-h' || a === '--help') {
      flags.add('--help');
    } else if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (VALUE_FLAGS.has(a)) {
        if (next !== undefined && (['--text', '--question', '--message-quote', '--operation-quote', '--request'].includes(a) || !next.startsWith('--'))) {
          values.set(a, next);
          i += 1;
        } else {
          flags.add(a);
        }
      } else {
        flags.add(a);
        if (!SWITCHES.has(a)) unknown.push(a);
      }
    } else {
      positionals.push(a);
    }
  }
  return { cmd: positionals[0] || null, positionals, flags, values, unknown };
}

/** 正文与图源不一致时两个同步方向各一条命令，带当前两侧摘要；看过两边再选一条，不用自己拼。 */
function syncCommands(feature, values, drifts, storyRel = null) {
  const request = values.get('--request-file');
  const command = (d, side) => ['view', '--feature', feature, ...(request ? ['--request-file', request] : []), ...(storyRel ? ['--candidate', storyRel] : []),
    '--mode', 'prepare', '--id', d.id, '--sync', side, '--expected-story-sha', d.story_sha256, '--expected-mirror-sha', d.mirror_sha256, '--json'];
  return drifts.map(d => ({ id: d.id, sync_commands: { story: command(d, 'story'), mirror: command(d, 'mirror') } }));
}

const emit = (payload, jsonMode, text = null) => process.stdout.write(jsonMode || !text ? `${JSON.stringify(payload)}\n` : text);

function readJsonArg(raw, root) {
  const s = String(raw ?? '').trim();
  if (!s) throw new Error('缺少 JSON 参数或文件路径');
  try {
    return JSON.parse(s.startsWith('{') || s.startsWith('[') ? s : fs.readFileSync(path.isAbsolute(s) ? s : path.resolve(root, s), 'utf8'));
  } catch (e) {
    throw new Error(`JSON 参数无效或文件不可读（${e?.message ?? e}）`);
  }
}

function formatInitText(res, fallbackId) {
  const lines = [`[story init] ${res.status} ${res.mode ?? ''} ${res.feature ?? fallbackId}`];
  if (res.destination) lines.push(`批次 ${res.destination}`);
  for (const item of res.items ?? []) {
    lines.push(`原件 ${item.original_path} sha256=${item.original_sha256}${item.revision ? ` 版本 ${item.revision}` : ''}`);
    if (item.readable_path) lines.push(`可读稿 ${item.readable_path} sha256=${item.readable_sha256} ${item.status}`);
  }
  for (const img of res.images ?? []) lines.push(`图片 ${img.path} sha256=${img.sha256}`);
  for (const review of res.reviews ?? []) lines.push(`回流待核 ${review.path} sha256=${review.sha256}`);
  for (const m of res.missing ?? []) lines.push(`缺项 ${m.kind} ${m.reason}`);
  if (res.remote_baseline) lines.push(res.remote_baseline.kind === 'absent' ? '平台上还没有本单正文' : `远端基线 ${res.remote_baseline.revision} sha256=${res.remote_baseline.sha256}`);
  if (res.baseline_gap) lines.push(res.baseline_gap);
  if (!res.ok) lines.push(`${res.reason} ${res.unlock_condition}`);
  return `${lines.join('\n')}\n`;
}

function resolveFeedbackHandoff(projectRoot, rawMessage) {
  const message = rawMessage == null ? '' : String(rawMessage);
  if (!message.trim()) throw new Error('请原样提供工具问题说明');
  const extRoot = extensionRoot(projectRoot);
  const dir = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(extRoot, 'devops/adapters/skills/feedback'));
  const skill = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(dir, 'SKILL.md'));
  const skillRel = relDisplay(projectRoot, skill);
  if (!fs.existsSync(skill)) {
    return {
      ok: true,
      status: 'unconfigured',
      sent: false,
      expected_skill: skillRel,
      message,
      reason: `未配置目标反馈 Skill（${skillRel}），未发送`,
    };
  }
  return {
    ok: true,
    status: 'handoff',
    sent: false,
    skill_path: skillRel,
    skill,
    message,
    next_action: `请按目标仓反馈 Skill（${skillRel}）原样办理并如实报告回执`,
  };
}

/** 本次操作的起点：原请求或宿主给过的操作定位，二选一。都没给返回 null。 */
function startOf(values) {
  const request_file = values?.get('--request-file') || null, operation_ref = values?.get('--operation-ref') || null;
  if (request_file && operation_ref) throw new Error('--request-file 与 --operation-ref 只能给一个：开发用原请求，独立更新用本次操作');
  return request_file ? { request_file } : operation_ref ? { operation_ref } : null;
}
const startArgs = start => (start?.request_file ? ['--request-file', start.request_file] : start?.operation_ref ? ['--operation-ref', start.operation_ref] : []);
/** 选用记录凭的是哪句话，用来向宿主重核。 */
const saidIn = s => ({ basis: s.basis, ...(s.basis === 'reply' ? { question_ref: s.question_ref, ...(s.reply_ref ? { reply_ref: s.reply_ref } : {}) } : s.basis === 'statement' ? { message_ref: s.message_ref } : {}) });
/** 续办原请求时交给宿主的定位。摘要只说明选了什么，让宿主看得出同一句话下选择变过、要重新取材，不代表用户批准，也不代表已经送到。 */
const interactionOf = s => ({ ...saidIn(s), selection_sha256: selectionScope(s).sha256 });

/** 已有选用记录还算不算数：用记录里的整组定位向宿主重核，只有同一起点才沿用。 */
function reviewSelection(projectRoot, feature, selection, start) {
  if (!selection.basis) return { status: 'unverified', reason: '这份选用没有核实依据，其中的件、用途和排除理由只作候选' };
  if (!start) return { status: 'not_checked', reason: '没有给出原请求或本次操作，未重核' };
  const got = confirmInteraction(projectRoot, { subject_ref: feature, ...start, ...saidIn(selection) });
  if (got.status !== 'ok') return { status: got.status, reason: got.reason };
  return got.data.origin_ref === selection.origin_ref ? { status: 'ok' } : { status: 'other_commission', reason: '这是另一次委托定下的选择，本次要重新确认' };
}

/** 重核不出“仍然有效”时怎么办。两种都不让用户重答：一种拿更正的话重核，一种等读口恢复。 */
const HELD = {
  stale: { reason: 'selection_corrected', recovery: '用户更正过。那句话是他主动说的，用 selection.amend_args 核它并重新导入。是在回答某道题，就按那道题核。不让用户重答。' },
  unavailable: { reason: 'selection_unverified', recovery: '本次没能重核，已有选用和材料都保留。恢复原对话记录或宿主读口后用同一组定位再核，不让用户重答。' },
};

/** 本单现有的材料、已有的选用记录和它采用的那一批系统件。各入口都从这里取同一份盘点。 */
function takeInventory(projectRoot, feature, paths, receiptPath = null) {
  const selection = readJsonOrNull(paths.materialsPath)?.notes?.source_selection ?? null;
  const wanted = receiptPath ?? selection?.receipt?.project_path ?? null;
  const checked = wanted ? readVerifiedBatchReceipt(projectRoot, paths.materialRoot, feature, wanted) : null, receipt = checked?.ok ? checked.receipt : null;
  return { selection, checked, receipt, inventory: buildInventory(projectRoot, { feature, featureRoot: paths.materialRoot, receipt }) };
}

/** 选定以后新到或换过、还没有取舍的件。随附图跟着正文，正文没动只换了图时才单独列出。 */
function unhandled(inventory, selection) {
  const known = new Set([...(selection?.selected_items ?? []), ...(selection?.excluded ?? []), ...(selection?.unread ?? [])].map(entryKey));
  const fresh = new Set(inventory.items.filter(i => i.state === 'pending').map(i => i.key));
  return inventory.items.filter(i => (fresh.has(i.key) || !known.has(i.key)) && i.state !== 'unknown' && !i.same_as && !i.edited_from
    && (!i.attached_to || (fresh.has(i.key) && !fresh.has(i.attached_to))));
}

/**
 * 材料现状。给了本次起点时另附要告诉用户的 `facts`、要问的那一行 `ask` 和得到答复后运行的导入参数。
 * 已经选定、材料也没变就不再问；只有新到或换过的件就只问它们；用户更正过或暂时核不了时也不重问。
 */
function inventoryView(projectRoot, feature, paths, { start = null, receiptPath = null, external = null } = {}) {
  const { selection, checked, receipt, inventory } = takeInventory(projectRoot, feature, paths, receiptPath);
  const out = { inventory, ...(checked && !checked.ok ? { receipt_error: checked.error } : {}) };
  // 取过件却没指明用哪一批：列出来各给一条命令，不替人取最新的
  const batches = receipt ? [] : listBatchReceipts(projectRoot, paths.materialRoot);
  if (batches.length) out.receipt_candidates = batches.map(b => ({ ...b, status_args: ['status', '--feature', feature, ...startArgs(start), '--receipt', b.path, '--json'] }));
  let fresh = null, held = null;
  if (selection) {
    const review = reviewSelection(projectRoot, feature, selection, start);
    out.selection = { ...review, ...(start ? { amend_args: ['import', '--feature', feature, ...(receipt ? ['--receipt', receipt.project_path] : []), ...startArgs(start), '--basis', 'statement', '--message-quote', '<用户主动说的原话>', '--confirm',
      '--data', '{"arrived":[],"overrides":[],"excluded":[],"image_decisions":[]}（只写原话点到的件，每件带 path 和 quote）', '--json'] } : {}), ...(selection.basis ? { source_interaction: interactionOf(selection) } : {}), ...deliveredSelection(projectRoot, selection, external, paths.materialRel) };
    const news = unhandled(inventory, selection);
    if (review.status === 'ok') { if (!news.length) return { ...out, confirmation_handoff: null }; fresh = news; }
    held = HELD[review.status] ?? null;
  }
  if (!start) return out;
  if (!receipt && batches.length && !held) held = { reason: 'receipt_required', recovery: '本单取过件，请从 receipt_candidates 里选定这次用的那一批再看问题。' };
  const { facts, ask } = describeInventory(inventory, fresh), shown = inventory.inventory_sha256;
  return {
    ...out,
    confirmation_handoff: {
      facts, inventory_sha256: shown, ask: held ? null : ask, ...(held ?? {}),
      next_import_args: held ? null : ['import', '--feature', feature, ...(receipt ? ['--receipt', receipt.project_path] : []), ...startArgs(start),
        '--basis', 'reply', '--question', ask, '--shown-inventory', shown, '--json'],
      ...(held ? {} : { data_format: dataFormat(inventory) }),
    },
  };
}

const RECOVER = {
  missing: '用户还没有回答这道题。等原问题的答复，不当成“不补”。',
  invalid: '按 issues 列出的候选问题、答复或发言重核，连发两句时指定最后一句。用户是在回答某道题就用 reply，没被问就说的才用 statement。确有歧义时只澄清那一部分。',
  stale: '用户后来更正过，就拿更正的那句去核；只是连发了两句，就改指最后一句。不让用户重答。',
  unavailable: '材料已整理，选择尚未核实。回到持有原对话的主会话，或等宿主读口恢复后用同一组参数重跑，不让用户重答。',
};

/** 向宿主核实用户那句话。他说过没有、说的是不是本单由宿主判断，这里不再从字面另判一次；范围定没定由 `--confirm` 表达。 */
function verifyChoice(projectRoot, feature, flags, values) {
  const basis = values.get('--basis') || null, question = values.get('--question') || null, confirm = flags.has('--confirm');
  const quote = values.get('--message-quote') || null, message = values.get('--message-ref') || null;
  if (!basis) {
    if (confirm || question || quote || message || values.has('--reply-ref')) throw new MaterialError('要写成选择，先用 --basis origin、reply 或 statement 说明核哪句话');
    return null;
  }
  const start = startOf(values);
  if (!['origin', 'reply', 'statement'].includes(basis)) throw new MaterialError('--basis 只有 origin（原委托）、reply（本题答复）和 statement（用户没被问就主动说的）');
  if (!start) throw new MaterialError('核实用户的话要给出起点：--request-file 或 --operation-ref');
  if (basis === 'reply' && !question) throw new MaterialError('--basis reply 要用 --question 写明实际展示给用户的那一句');
  if (basis === 'statement' && !quote === !message) throw new MaterialError('--basis statement 要用 --message-quote 给出用户主动说的原话，或用 --message-ref 给出核过的定位，只给一个');
  const got = confirmInteraction(projectRoot, { subject_ref: feature, ...start, basis, ...(basis === 'reply' ? { question_ref: question, reply_ref: values.get('--reply-ref') } : { message_quote: quote, message_ref: message }) });
  return { status: got.status, data: got.data, reason: got.reason, issues: got.issues, question, confirm, shown: values.get('--shown-inventory') || null };
}

function handleInit(projectRoot, feature, values, jsonMode) {
  const target = resolveInitTarget(projectRoot, {
    locator: feature,
    sourceDir: values.get('--source-dir') || null,
    outDir: values.get('--out') || null,
  });
  const start = startOf(values);
  const res = acquire(
    {
      projectRoot,
      feature: target.feature,
      locator: target.locator,
      kind: target.kind,
      ...(target.sourceDir ? { sourceDir: target.sourceDir } : {}),
      ...(target.kind === 'local' ? {} : { historyRoots: historyRoots(projectRoot, target.feature, null) }),
    },
    target.destDir,
    { allowedRoots: [projectRoot], saveBatchReceipt: target.kind !== 'local' },
  );
  const payload = start && target.feature
    ? { ...res, ...inventoryView(projectRoot, target.feature, resolveProjectPaths(projectRoot, target.feature), { start, receiptPath: res.batch_receipt_path || null }) }
    : res;
  emit(payload, jsonMode, formatInitText(res, target.feature ?? target.locator));
  return res.ok ? 0 : 1;
}

function handleImport(projectRoot, feature, paths, flags, values, jsonMode) {
  if (flags.has('--meeting-corrections')) {
    emit(applyMeetingCorrections(projectRoot, feature, { meeting: values.get('--meeting') || null }), jsonMode);
    return 0;
  }
  if (values.get('--retire')) {
    emit(retireSource(projectRoot, feature, values.get('--retire')), jsonMode);
    return 0;
  }
  if (values.get('--scope')) {
    const wanted = readJsonArg(values.get('--scope'), projectRoot);
    emit(materializeScope(projectRoot, feature, wanted, { blueprintId: values.get('--blueprint') || feature, componentId: values.get('--component') || null }), jsonMode);
    return 0;
  }
  const selectionData = values.has('--data') ? readJsonArg(values.get('--data'), projectRoot) : null;
  const receiptPath = values.get('--receipt') || null, choice = verifyChoice(projectRoot, feature, flags, values);
  try {
    const res = importSources(projectRoot, feature, { featureDir: paths.materialRoot, selectionData, receiptPath, choice });
    const batches = receiptPath ? [] : listBatchReceipts(projectRoot, paths.materialRoot).filter(b => b.path !== res.source_selection?.receipt?.project_path);
    if (batches.length) res.receipt_candidates = batches;
    if (!choice) return res;
    const { confirmation, source_selection: selection } = res, request = values.get('--request-file');
    if (confirmation.status !== 'ok') confirmation.recovery = RECOVER[confirmation.status];
    if (confirmation.applied) {
      const delivery = request ? readDelivery(projectRoot, request) : null;
      Object.assign(confirmation, { source_interaction: interactionOf(selection) }, deliveredSelection(projectRoot, selection, delivery?.data?.external_source, paths.materialRel));
      if (confirmation.delivered === false) confirmation.recovery = '新选的件还没到设计者手里，先停依赖它的设计。带 source_interaction 续办原请求，再跑 status 看到 delivered 为 true 才接着做。';
    }
    return res;
  } catch (error) {
    if (error instanceof MaterialError && error.details?.rule === 'import_classification_required') {
      const classifyPath = relDisplay(projectRoot, path.join(paths.materialRoot, 'inbox', '.classify.json'));
      const guide = relDisplay(projectRoot, path.join(extensionRoot(projectRoot), 'devops/base/skills/story/rules/inbox_import.md'));
      const unclassified = Array.isArray(error.details.unclassified) ? error.details.unclassified : [];
      return fail('import_classification_required', error.message, classifyPath, {
        classify_path: classifyPath,
        guide,
        classes: VALID_CLASSES,
        ...(unclassified.length ? { unclassified } : {}),
      });
    }
    throw error;
  }
}

const queryNote = ctx => (ctx?.query ? { request_query: { status: ctx.query.status, reason: ctx.query.reason, ...(ctx.query.recovery ? { recovery: ctx.query.recovery } : {}) } } : {});
const relatedNote = ctx => (ctx?.related?.length ? { related_requests: ctx.related.map(r => ({ request_file: r.request_file, subject_id: r.subject_id, locator: r.locator, output_root: r.output_root, pending_operation_id: r.pending_operation_id, match_reason: r.match_reason })) } : {});
const readDesign = (projectRoot, feature, paths) => (fs.existsSync(paths.blueprintPath) ? readBlueprint(projectRoot, feature) : null);

function handleStatus(projectRoot, feature, paths, values, ctx) {
  const storyExists = fs.existsSync(paths.storyPath);
  const origin = sourceOf(projectRoot, feature);
  const originNote = origin.reason ?? (origin.leftover ? LEFTOVER_ENTERPRISE : null);
  const status = {
    ok: true,
    feature,
    source: origin.kind,
    ...(originNote ? { source_note: originNote } : {}),
    output_root: paths.featureRel,
    story_path: relDisplay(projectRoot, paths.storyPath),
    story: storyExists,
    ...(storyExists ? { story_sha256: sha256Hex(fs.readFileSync(paths.storyPath)) } : {}),
  };
  if (!ctx.ok) return { ...status, ambiguous: true, candidates: ctx.candidates };
  const { delivery } = ctx;
  Object.assign(status, inventoryView(projectRoot, feature, paths, { start: startOf(values), receiptPath: values.get('--receipt') || null, external: delivery?.external_source ?? null }));
  if (ctx.request_file) {
    status.request = {
      request_file: ctx.request_file, subject_id: ctx.subject_id, locator: ctx.row?.locator ?? null, output_root: ctx.output_root,
      ...(delivery ? { origin_gap: delivery.origin_gap, design_intent: delivery.design_intent, external_source: delivery.external_source, document: delivery.publication.document, ...delivery.request } : {}),
    };
  }
  Object.assign(status, { conclusions: publicationView(delivery) }, queryNote(ctx), relatedNote(ctx));

  const designRead = readDesign(projectRoot, feature, paths);
  if (designRead) Object.assign(status, { design_admitted: designRead.data?.admitted ?? null, ...(designRead.status === 'ok' ? {} : { design_query: designRead.reason }) });
  // 独立导入索引仅在存在 AR/story-src/materials.json 时读取，与受管状态严格分开
  if (!fs.existsSync(paths.materialsPath)) return status;
  const storyText = storyExists ? fs.readFileSync(paths.storyPath, 'utf8') : null;
  const { meetings, adopted_gaps, conflictFiles } = resolveAdoptedMaterials(projectRoot, feature, { designRead, storyText, featureRoot: paths.materialRoot, storyDir: `${paths.featureRel}/AR` });
  return { ...status, meetings, adopted_gaps, conflictFiles };
}

/** 这次更新要问宿主和盘点的事，各动作共用一份：盘点、原请求、材料定没定、稿归谁。 */
function updateHost(projectRoot, feature, paths, values, ctx) {
  const receiptPath = values.get('--receipt') || null, given = values.get('--operation-ref') || null, delivery = ctx?.delivery ?? null, p = delivery?.publication;
  const { selection, inventory } = takeInventory(projectRoot, feature, paths, receiptPath), designRead = readDesign(projectRoot, feature, paths);
  const reviewed = new Map();
  let owner = null;
  /** 更新的起点是本次操作，不拿这张单以前的开发请求代替。给了定位就不再查一次。 */
  const operation = () => {
    const began = given ? null : confirmInteraction(projectRoot, { subject_ref: feature, basis: 'operation', operation_quote: values.get('--operation-quote') });
    return given ? { ref: given } : began.status === 'ok' ? { ref: began.data.operation_ref } : { ref: null, reason: began.reason };
  };
  const view = ({ ref, reason }) => {
    const out = inventoryView(projectRoot, feature, paths, { start: ref ? { operation_ref: ref } : null, receiptPath });
    if (!ref) {
      out.confirmation_handoff = { facts: describeInventory(inventory).facts, inventory_sha256: inventory.inventory_sha256, ask: null, next_import_args: null, reason: 'operation_origin_unavailable',
        detail: reason, recovery: '缺的是本次操作的起点，不是用户的答复。发起更新的那句话不是最后一句时，用 --operation-quote 给出它的原话重跑。' };
    }
    return { ...out, ...(ref ? { operation_ref: ref } : {}) };
  };
  return {
    inventory, receiptPath, delivery, scope: requestScope(ctx), operation, view, designRead,
    context: {
      request_file: ctx?.request_file ?? null, subject_id: ctx?.subject_id ?? feature, ambiguous_request: ctx?.reason === 'ambiguous_request', candidates: ctx?.candidates ?? null,
      design_admitted: designRead?.data?.admitted ?? null, canonical_cu_ids: designRead?.data?.units.map(u => u.id) ?? [], origin_request: ctx?.row?.origin_request ?? null,
      publication_mode: p?.mode ?? null, review_required: p?.review.required ?? null, review_current: p?.review.current ?? null,
      conclusions: publicationView(delivery), ...queryNote(ctx), ...relatedNote(ctx),
    },
    owner: () => (owner ??= findDraftOwner(projectRoot, { feature, storyPath: paths.storyPath, requestFile: values.get('--request-file') || null })),
    /** 重核一份选用当时凭的那句话，定位都取自它自己：用户更正过、或暂时核不了，都不写现稿。返回拦下的原因，仍有效时为 null。 */
    corrected(chosen) {
      if (!reviewed.has(chosen)) {
        const got = reviewSelection(projectRoot, feature, chosen, { operation_ref: chosen.origin_ref });
        reviewed.set(chosen, got.status === 'ok' ? null : { ...(HELD[got.status] ?? HELD.unavailable), detail: got.reason ?? null });
      }
      return reviewed.get(chosen);
    },
    /** 本轮材料定了没有：选用记录核过、起点就是本次操作、没有还没处理的件，实物也还是选定的那一批。 */
    selection() {
      const began = operation(), scope = selectionScope(selection), disk = selectionScope(selection, { root: projectRoot, featureRel: paths.materialRel });
      if (!began.ref) return { ok: false, reason: 'operation_origin_unavailable', ...view(began) };
      const settled = selection?.basis && selection.origin_ref === began.ref && !unhandled(inventory, selection).length && scope.sha256 === disk.sha256;
      const held = settled ? this.corrected(selection) : null;
      if (!settled || held) {
        return { ok: false, reason: held?.reason ?? 'source_selection_required', changed: scopeChanges(scope.rows, disk.rows),
          message: held?.recovery ?? '本轮用哪些材料还没定，先按 confirmation_handoff 确认并导入，再开轮', ...view(began) };
      }
      const { basis, origin_ref, question_ref, reply_ref, message_ref } = selection;
      return { ok: true, selection: { basis, origin_ref, question_ref, reply_ref, ...(message_ref ? { message_ref } : {}), scope_sha256: scope.sha256, scope: scope.rows } };
    },
  };
}

/** 这一轮留给后面的复核：哪些要回工程看，哪些稿件改动没有被原来的独审覆盖。结案后随时可以按编号再取。 */
function reviewChecks(result, context) {
  const engineering = (result.opinions ?? []).filter(o => o.kind === 'behavior' && !['retained', 'equivalent'].includes(o.decision?.outcome))
    .map(o => ({ index: o.index, text: o.text, anchor: o.anchor, targets: o.targets ?? ['AR/story.md'], outcome: o.decision?.outcome ?? 'pending' }));
  const story = Object.keys(result.ownedAfter ?? {}), others = Object.keys(result.preservedExternal ?? {});
  return {
    needs_engineering_recheck: engineering.length > 0, engineering_items: engineering,
    needs_story_recheck: story.length > 0 && context.review_current !== true, story_items: story, changed_by_others: others,
    local_closed_not_platform_accepted: true,
    outcome_category: result.status !== 'closed' ? 'open_pending' : engineering.length ? 'behavior_updated_recheck_required'
      : !story.length ? 'no_draft_edit_retained' : context.review_required ? 'local_updated_review_required' : 'local_wording_updated',
  };
}

function handleUpdate(projectRoot, feature, paths, values, flags, ctx = null) {
  const id = values.get('--update-id'), action = values.get('--action'), host = updateHost(projectRoot, feature, paths, values, ctx);
  const data = values.has('--data') ? readJsonArg(values.get('--data'), projectRoot) : {}, record = () => updateRecord(paths, id).record;
  /** 结案的当场记账；写账失败用同一编号 close 只补记录，不重做业务。 */
  const finish = (result) => {
    const out = { ...result, host_context: host.context, review_checks: reviewChecks(result, host.context) };
    if (result.status !== 'closed') return out;
    try { return { ...out, usage: recordUsage(paths, 'story update', result) }; } catch (error) {
      return { ...out, usage: { recorded: false, reason: error.message, action: '修复账本后用同一编号 close 只补记录，不重做业务' } };
    }
  };
  switch (action) {
    case 'inputs': return updateInputs(paths, id, values.get('--request'), data, host);
    case 'prepare': return updatePrepare(paths, record(), host, { renumber: flags.has('--renumber') });
    case 'feedback': return updateFeedback(paths, id, data, host);
    case 'apply': { const done = updateApply(paths, id, data, host); return done.ok ? finish(done) : done; }
    case 'close': return finish(updateClose(paths, id, data, host));
    case 'restore': return updateRestore(paths, id, host);
    case 'status': {
      if (id) { const now = updatePrepare(paths, record(), host); return { ...now, review_checks: reviewChecks(now, host.context) }; }
      const { inventory: _same, ...view } = host.view(host.operation());
      const storyText = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath, 'utf8') : null;
      const adoptedMaterials = fs.existsSync(paths.materialsPath) ? resolveAdoptedMaterials(projectRoot, feature, { designRead: host.designRead, storyText, featureRoot: paths.materialRoot, storyDir: `${paths.featureRel}/AR` }) : null;
      return { ...updateStatusInventory(paths, { ...host, adoptedMaterials, settled: view.confirmation_handoff === null }), ...view };
    }
    default: return fail('invalid_update', '请指定本次更新动作');
  }
}

/**
 * 稿件检查能读哪些件：原请求这次交付的件，或者 null，表示宿主说清了没有原请求、可以按本单目录读。
 * 几张请求定不下来、查询不可用、认出了请求却没读到交付，都给空的，一件也不放宽。
 */
const requestScope = ctx => ctx.delivery ?? (ctx.ok && !ctx.query && !ctx.request_file ? null : {});

async function run() {
  const { cmd, positionals, flags, values, unknown } = parseArgs(process.argv.slice(2));
  const jsonMode = flags.has('--json');
  const projectRoot = path.resolve(values.get('--project-root') || '.');
  const feature = values.get('--feature') || (cmd === 'init' ? positionals[1] : '');

  if (!cmd || flags.has('--help')) {
    for (const [name, args] of Object.entries(COMMANDS)) {
      if (!cmd || name === cmd) console.log(`story-cli ${name} ${args} [--project-root <根>] [--json]`);
    }
    return 0;
  }
  if (!Object.hasOwn(COMMANDS, cmd)) {
    return fail(RETIRED_COMMANDS.has(cmd) ? 'retired_command' : 'unknown_command', `不支持命令 ${cmd}，请按当前原生请求续办`);
  }
  const strange = unknown.filter(a => !(cmd === 'usage' && FORBIDDEN_USAGE_FLAGS.has(a.split('=', 1)[0])));
  if (strange.length) return fail('unknown_flag', `不支持参数 ${strange.join('、')}，用法：story-cli ${cmd} ${COMMANDS[cmd]}`);
  if (cmd === 'feedback') {
    const text = values.has('--text') ? values.get('--text') : fs.readFileSync(0, 'utf8');
    return resolveFeedbackHandoff(projectRoot, text);
  }
  if (cmd === 'usage') {
    for (const rawArg of process.argv.slice(2)) {
      if (FORBIDDEN_USAGE_FLAGS.has(rawArg.split('=', 1)[0])) {
        return fail('forbidden_usage_flag', `usage --finalize 不接收手工参数 ${rawArg}：只从真实原件与配对事件结算`);
      }
    }
    if (!flags.has('--finalize')) {
      return fail('missing_finalize', 'usage 子命令目前仅支持 --finalize 结算入口');
    }
    const candidates = values.has('--candidate')
      ? String(values.get('--candidate')).split(',').map(s => s.trim()).filter(Boolean)
      : [];
    const actor = (values.has('--agent') || values.has('--model'))
      ? { agent: values.get('--agent') || null, model: values.get('--model') || null }
      : null;
    return finalizeUsage(projectRoot, {
      feature: values.get('--feature') || null,
      runId: values.get('--run-id') || null,
      requestFile: values.get('--request-file') || null,
      direct: flags.has('--direct'),
      evidencePath: values.get('--evidence') || null,
      candidates,
      actor,
    });
  }
  if (cmd === 'import' && values.has('--preview')) {
    return previewSource(path.resolve(projectRoot, values.get('--preview')));
  }
  if (!feature) return fail('missing_feature', '请指定 --feature 或取件目录');
  if (cmd !== 'init' && !isValidFeatureId(feature)) {
    return fail('invalid_feature_id', `无效需求编号：${feature}`);
  }
  if (cmd === 'init') return handleInit(projectRoot, feature, values, jsonMode);
  const requestFile = values.get('--request-file') || null, storyPath = path.join(resolveProjectPaths(projectRoot, feature).storyPath);
  const isArchive = cmd === 'publish' && flags.has('--archive');
  // 只整理材料、没给原请求时不查宿主
  const ctx = cmd === 'import' && !requestFile ? { ok: true, output_root: null }
    : resolveStoryContext(projectRoot, { feature, requestFile, storyPath, publishing: cmd === 'publish' });
  if (!ctx.ok) {
    // 核原操作和恢复按归档号找，不靠原请求
    const readable = !requestFile && ctx.reason === 'ambiguous_request' && (['status', 'update'].includes(cmd) || (cmd === 'publish' && (!isArchive || values.has('--archive-id'))));
    if (!readable) return fail(ctx.reason, ctx.message, requestFile ?? '', { ...(ctx.candidates ? { candidates: ctx.candidates } : {}) });
  }
  const paths = resolveProjectPaths(projectRoot, feature, ctx.output_root ? { outputRoot: ctx.output_root } : {});
  if (fs.existsSync(paths.legacyFlowPath)) {
    return fail('legacy_2x_flow_unsupported', `${paths.legacyFlowRel} 属于旧运行，请在原版本收口或另行取件`, paths.legacyFlowRel);
  }
  if (cmd === 'import') return handleImport(projectRoot, feature, paths, flags, values, jsonMode);
  if (cmd === 'status') return handleStatus(projectRoot, feature, paths, values, ctx);
  if (cmd === 'check') {
    const { drifts, ...res } = checkFile(paths, values.has('--acceptance') ? readJsonArg(values.get('--acceptance'), projectRoot) : [], requestScope(ctx));
    const drift = syncCommands(feature, values, drifts);
    if (drift.length) res.figure_drift = drift;
    return {
      ...res, check_scope: 'local_structure_only', request_file: ctx.request_file, subject_id: ctx.subject_id,
      story_sha256: sha256Hex(fs.readFileSync(paths.storyPath)), conclusions: publicationView(ctx.delivery), ...queryNote(ctx), ...relatedNote(ctx),
      unverified_scope: ['本地结构检查不替代独立业务语义与视觉实看', ...(ctx.query ? ['请求归属未核'] : ctx.request_file ? [] : ['没有原请求管着这份稿：未核成文决定、独立审读与正式接收'])],
    };
  }
  if (cmd === 'view') {
    if (flags.has('--id') || values.get('--id') === '') return fail('invalid_figure_id', '缺图号，请先查 view --mode status');
    const mode = values.get('--mode') ?? 'status', given = values.get('--candidate') || null, candidate = given && candidateTarget(paths, given);
    if (given && !candidate) return fail('invalid_candidate', `--candidate 只认已经开过的那一轮的候选正文（AR/story-src/updates/<编号>/candidates/story.md），看现稿时不带它`, given);
    if (!candidate) {
      if (ctx.query) return fail('owner_unverified', `原请求查不清（${ctx.query.reason}），没有读图，也没有改显示方式`, '', queryNote(ctx));
      // 除了只看，都会写现稿：和 update 用同一个归属判断
      const owner = mode === 'status' ? null : findDraftOwner(projectRoot, { feature, storyPath: paths.storyPath, requestFile });
      if (owner && owner.result !== 'free') return { ok: false, status: 'not_changed', ...(owner.result === 'request' ? handBack(owner) : notVerified(owner)) };
    }
    const storyRel = candidate?.rel ?? 'AR/story.md', storyFile = path.join(paths.featureRoot, storyRel);
    const read = figureReader(paths.featureRoot, storyRel, limited(paths, { scope: requestScope(ctx) }, candidate?.targets));
    const result = mode === 'status'
      ? readingWork(paths.featureRoot, storyRel, read)
      : switchView(paths.featureRoot, storyRel, read, mode, {
          id: values.get('--id'),
          recoverFromMirror: flags.has('--recover-mirror'),
          syncFrom: values.get('--sync') || null,
          expectedStorySha: values.get('--expected-story-sha') || null,
          expectedMirrorSha: values.get('--expected-mirror-sha') || null,
        });
    const drift = syncCommands(feature, values, fs.existsSync(storyFile) ? figureDrift(fs.readFileSync(storyFile, 'utf8'), read) : [], candidate?.rel);
    return { feature_dir: paths.featureRel, ...result, ...(drift.length ? { figure_drift: drift } : {}) };
  }
  if (cmd === 'update') return handleUpdate(projectRoot, feature, paths, values, flags, ctx);
  if (flags.has('--status')) return await publicationStatus(paths, values, flags, ctx);
  return publish(paths, flags, values, ctx);
}

try {
  const result = await run();
  if (typeof result === 'number') process.exitCode = result;
  else {
    console.log(JSON.stringify(result));
    if (result.ok === false || result.problems?.length) process.exitCode = 1;
  }
} catch (error) {
  console.log(JSON.stringify(fail('operation_failed', error.message, '', error.reason ? { reason: error.reason } : {})));
  process.exitCode = 1;
}
