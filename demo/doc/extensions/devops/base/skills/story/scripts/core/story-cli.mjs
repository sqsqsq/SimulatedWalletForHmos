#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { extensionRoot, isSystemRequirement, isValidFeatureId, resolveAuthorizedPath, relDisplay, sha256Hex } from '../../../../hooks/shared/paths.mjs';
import { resolveInitTarget, resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import {
  findManagedDesignRequests, readBlueprint, readManagedDesignRequest, readPublicPublicationStatus, resolveStoryContext,
} from '../../../../hooks/shared/framework-access.mjs';
import { MaterialError, inspectInboxInventory } from './material-inventory.mjs';
import { acquire, findMatchingBatchReceipts, parseSessionUserId, readVerifiedBatchReceipt } from './material-batch.mjs';
import { resolveAdoptedMaterials } from './material-adoption.mjs';
import { importSources, previewSource, applyMeetingCorrections, retireSource, materializeScope } from './materials.mjs';
import { checkFile } from './story-check.mjs';
import { figureAssets, readingWork, switchView, structureSource } from './figures.mjs';
import { buildStoryEdition, snapshotProcessedMaterials } from './update-comparison.mjs';
import { publicationStatus, publish } from './publish.mjs';
import { recordUsage, finalizeUsage } from './usage.mjs';
import { updateInputs, updateRecord, updatePrepare, updateFeedback, updateApply, updateClose, updateRestore, updateStatusInventory } from './update.mjs';

const COMMANDS = {
  init: '<编号或目录> [--source-dir <目录>] [--out <批次目录>] [--session-ref <起始引用>]',
  status: '--feature <编号> [--request-file <原请求>] [--session-ref <起始引用>] [--receipt <回执路径>]（只读，含真实输出根、盘点与本轮确认定位）',
  import: '--feature <编号> [--session-ref <起始引用>] [--receipt <回执路径>] [--request-file <原请求>] [--data <盘点或确认JSON/文件> | --retire <相对键> | --meeting-corrections --meeting <路径> | --preview <文件> | --scope <已导入范围物化JSON>]（五类子操作互斥，--scope 仅物化已导入项，不确认选材）',
  check: '--feature <编号> [--request-file <原请求>] [--acceptance <JSON>]',
  view: '--feature <编号> [--request-file <原请求>] --mode status|prepare|mermaid|svg|toggle [--id <图号>] [--candidate <候选正文>] [--sync story|mirror]',
  update: '--feature <编号> [--request-file <原请求>] [--update-id <本轮编号>] --action status|inputs|prepare|feedback|apply|close|restore [--session-ref <起始引用>] [--receipt <回执路径>] [--renumber] [--candidate <候选路径>] [--request <原话>] [--data <JSON或文件>]',
  feedback: '--text <原话> 或标准输入（无需单号，定位目标仓反馈 Skill）',
  publish: '--feature <编号> --status|--archive [--request-file <原请求>] [--sha256 <摘要>] [--selection-sha256 <集合摘要>] [--confirm-remote <JSON>]|--restore [--request-file <原请求>] [--archive-id <归档号>] [--cancel-conflict <版本>]',
  usage: '--finalize (--feature <编号> --run-id <运行号> | --request-file <原请求> | --direct (--request-file <原请求>|--feature <编号>) --evidence <检查结果>) [--candidate <路径>]',
};

const VALUE_FLAGS = new Set([
  '--project-root', '--feature', '--source-dir', '--out', '--session-ref', '--receipt',
  '--preview', '--meeting', '--retire', '--scope', '--blueprint', '--component',
  '--acceptance', '--mode', '--id', '--sync', '--expected-story-sha', '--expected-mirror-sha', '--update-id', '--action', '--request', '--data',
  '--text', '--sha256', '--selection-sha256', '--confirm-remote', '--archive-id', '--cancel-conflict', '--request-file',
  '--run-id', '--evidence', '--candidate', '--agent', '--model',
]);

const FORBIDDEN_USAGE_FLAGS = new Set([
  '--spent', '--duration', '--seconds', '--success', '--author', '--committer', '--steps', '--elapsed',
]);

const VALID_CLASSES = ['RR', 'SR', 'AR', 'UX', 'IMAGES', 'MEETING'];
const IMPORT_ALLOWED_FLAGS = new Set([
  '--feature', '--project-root', '--request-file', '--session-ref', '--receipt',
  '--data', '--preview', '--retire', '--scope', '--blueprint', '--component',
  '--meeting-corrections', '--meeting', '--json', '--help',
]);
const ALLOWED_SRC_JSON = new Set(['materials.json', 'publish.json', 'usage-pending.json', 'usage-settlements.json', 'fetched.json']);

function findUnsupportedSrcState(paths) {
  if (!fs.existsSync(paths.srcDir)) return null;
  for (const ent of fs.readdirSync(paths.srcDir, { withFileTypes: true })) {
    if (!ent.isFile() || !ent.name.endsWith('.json') || ALLOWED_SRC_JSON.has(ent.name)) continue;
    try {
      const doc = JSON.parse(fs.readFileSync(path.join(paths.srcDir, ent.name), 'utf8').replace(/^\uFEFF/, ''));
      if (doc && typeof doc === 'object' && !Array.isArray(doc)
        && Number.isInteger(doc.schema) && (typeof doc.status === 'string' || Array.isArray(doc.rounds))) {
        return `${paths.featureRel}/AR/story-src/${ent.name}`;
      }
    } catch {}
  }
  return null;
}

function fail(rule, observed, file = '', extra = {}) {
  return { ok: false, error: { rule, observed, path: file }, deliverable: false, problems: [observed], ...extra };
}

function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === '-h' || a === '--help') {
      flags.add('--help');
    } else if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (VALUE_FLAGS.has(a)) {
        if (next !== undefined && (a === '--text' || !next.startsWith('--'))) {
          values.set(a, next);
          i += 1;
        } else {
          flags.add(a);
        }
      } else {
        flags.add(a);
      }
    } else {
      positionals.push(a);
    }
  }
  return { cmd: positionals[0] || null, positionals, flags, values };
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
  if (res.remote_baseline) lines.push(`远端基线 ${res.remote_baseline.revision} sha256=${res.remote_baseline.sha256}`);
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

function readRequestJsonSafe(projectRoot, requestFile) {
  const raw = String(requestFile ?? '').trim();
  if (!raw) return null;
  try {
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], raw);
    if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) return null;
    return JSON.parse(fs.readFileSync(abs, 'utf8'));
  } catch {
    return null;
  }
}

function readRequestOriginContext(projectRoot, requestFile) {
  const doc = readRequestJsonSafe(projectRoot, requestFile);
  if (!doc) return null;
  const intake = doc.intake_context ?? {};
  const sessionRef = intake.session_ref ?? intake.design_intent?.evidence?.session_ref ?? null;
  const userId = intake.user?.id ?? intake.design_intent?.evidence?.user_id ?? null;
  const userText = typeof intake.user?.text === 'string' && intake.user.text.trim() ? intake.user.text.trim() : null;
  const locator = doc.external_source?.locator ?? intake.design_intent?.source?.locator ?? null;
  return {
    sessionRef: typeof sessionRef === 'string' && sessionRef.trim() ? sessionRef.trim() : null,
    userId: typeof userId === 'string' && userId.trim() ? userId.trim() : null,
    userText,
    locator: typeof locator === 'string' && locator.trim() ? locator.trim() : null,
  };
}

function readRequestSessionRef(projectRoot, requestFile) {
  return readRequestOriginContext(projectRoot, requestFile)?.sessionRef ?? null;
}

function readRequestSourceLocator(projectRoot, requestFile) {
  return readRequestOriginContext(projectRoot, requestFile)?.locator ?? null;
}

function buildConfirmationHandoff(projectRoot, feature, paths, {
  sessionRef = null, explicitReceipt = null, requestFile = null, inventory = null, initMissing = [], mode = 'dev',
} = {}) {
  let receiptInfo = null;
  let receiptError = null;
  let receiptCandidates = null;
  if (explicitReceipt) {
    const checked = readVerifiedBatchReceipt(projectRoot, paths.featureRoot, feature, explicitReceipt, { expectedSessionRef: sessionRef || null });
    if (checked.ok) receiptInfo = checked.receipt;
    else receiptError = checked.error;
  } else if (sessionRef) {
    const found = findMatchingBatchReceipts(projectRoot, paths.featureRoot, feature, sessionRef);
    if (found.matches.length === 1) receiptInfo = found.matches[0];
    else if (found.matches.length > 1) receiptCandidates = found.matches.map(m => m.project_path);
    else if (found.invalid.length) receiptError = found.invalid.map(i => `${i.path}（${i.reason}）`).join('；');
  }
  const inv = inventory ?? inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot, receipt: receiptInfo });
  const directItems = Array.isArray(inv.direct_items) ? inv.direct_items : [];
  const inboxItems = Array.isArray(inv.items) ? inv.items : [];
  const arrivedSystem = (receiptInfo?.items ?? []).map(it => ({
    origin: it.origin, role: it.role, ticket: it.ticket, revision: it.revision, sha256: it.original_sha256, status: it.status,
  }));
  const pending = [...inboxItems.filter(it => it.state === 'pending'), ...directItems.filter(it => it.state === 'pending')];
  const excluded = [...inboxItems.filter(it => it.state === 'excluded'), ...directItems.filter(it => it.state === 'excluded')];
  const receiptMissing = receiptInfo?.missing ?? initMissing ?? [];
  const absentOrFailed = receiptInfo?.absent_or_failed ?? [];
  const missing = [...receiptMissing, ...inv.missing, ...inv.gaps];

  const inboxRel = `${paths.featureRel}/inbox`;
  const isUpdate = mode === 'update';
  const opt1 = `材料已放进 ${inboxRel}/，请导入`;
  const opt2 = isUpdate ? '现有材料就是全部，开始对比与修订' : '现有材料就是全部，开始需求分析';
  const options = [
    { number: 1, key: 'added', label: opt1 },
    { number: 2, key: 'no_supplement', label: opt2 },
  ];

  const usableDirect = directItems.filter(it => it.state !== 'excluded' && it.state !== 'unknown');
  const usableInbox = inboxItems.filter(it => it.state !== 'excluded' && it.state !== 'unknown');
  const unknownItems = [...inboxItems, ...directItems].filter(it => it.state === 'unknown');
  const hasGaps = missing.length > 0 || absentOrFailed.length > 0 || unknownItems.length > 0 || Boolean(receiptError);
  const totalUsable = arrivedSystem.length + usableDirect.length + usableInbox.length;
  const needSupplement = hasGaps || totalUsable === 0;
  const gapSummaryParts = [];
  if (totalUsable === 0) gapSummaryParts.push('当前尚无可用业务原件');
  if (absentOrFailed.length) gapSummaryParts.push(`系统缺项 ${absentOrFailed.map(x => x.role || x.origin).filter(Boolean).join('、')}`);
  if (receiptMissing.length) gapSummaryParts.push(`取材缺口 ${receiptMissing.length} 项`);
  if (inv.missing.length) gapSummaryParts.push(`已登记原件缺失 ${inv.missing.length} 项`);
  if (inv.gaps.length || unknownItems.length) gapSummaryParts.push(`待核不可读或异常件 ${Math.max(inv.gaps.length, unknownItems.length)} 项`);
  if (receiptError) gapSummaryParts.push('系统回执待核');

  const recommend = needSupplement
    ? { number: 1, key: 'added', reason: gapSummaryParts.join('，') || '存在材料缺口，建议补充后导入' }
    : { number: 2, key: 'no_supplement', reason: pending.length ? '现有材料已齐备，导入待处理件后即可直接进入下一步' : '现有材料已齐备且无缺口，可直接进入下一步' };

  const arrivedParts = [];
  if (arrivedSystem.length) arrivedParts.push(`系统件 ${arrivedSystem.length} 份（${arrivedSystem.map(x => x.origin).join('、')}）`);
  if (usableDirect.length) arrivedParts.push(`本地直放原稿 ${usableDirect.length} 份（${usableDirect.map(x => x.path).join('、')}）`);
  if (usableInbox.length) {
    const inboxPend = usableInbox.filter(x => x.state === 'pending').length;
    arrivedParts.push(`收件箱 ${usableInbox.length} 份${inboxPend ? `（含待导入 ${inboxPend} 份）` : ''}`);
  }
  const summaryLine = `${feature} 材料盘点：${arrivedParts.length ? `已发现${arrivedParts.join('，')}` : '当前未发现可用业务材料'}；${hasGaps ? `缺口：${gapSummaryParts.join('；')}。` : '当前未见阻断缺口。'}`;
  const userPrompt = `${summaryLine}\n\n1. ${opt1}\n2. ${opt2}\n\n推荐：${recommend.number}（${recommend.reason}）`;

  const nextArgs = ['import', '--feature', feature];
  if (requestFile) nextArgs.push('--request-file', requestFile);
  if (sessionRef) nextArgs.push('--session-ref', sessionRef);
  if (receiptInfo?.project_path) nextArgs.push('--receipt', receiptInfo.project_path);
  nextArgs.push('--json');

  return {
    session_ref: sessionRef,
    user_id: sessionRef ? parseSessionUserId(sessionRef) : null,
    inbox_rel: inboxRel,
    receipt_path: receiptInfo?.project_path ?? null,
    ...(receiptCandidates ? { receipt_ambiguous: receiptCandidates } : {}),
    ...(receiptError ? { receipt_error: receiptError } : {}),
    arrived_system: arrivedSystem,
    direct_items: directItems,
    inbox_items: inboxItems,
    pending,
    excluded,
    missing,
    options,
    recommend,
    user_prompt: userPrompt,
    next_import_args: nextArgs,
  };
}

function handleInit(projectRoot, feature, values, jsonMode) {
  const target = resolveInitTarget(projectRoot, {
    locator: feature,
    sourceDir: values.get('--source-dir') || null,
    outDir: values.get('--out') || null,
  });
  const sessionRef = values.get('--session-ref') || null;
  const res = acquire(
    {
      projectRoot,
      feature: target.feature,
      locator: target.locator,
      kind: target.kind,
      ...(target.sourceDir ? { sourceDir: target.sourceDir } : {}),
    },
    target.destDir,
    { allowedRoots: [projectRoot], saveBatchReceipt: target.kind !== 'local', sessionRef },
  );
  let payload = res;
  if (sessionRef && target.feature) {
    const paths = resolveProjectPaths(projectRoot, target.feature);
    const inventory = inspectInboxInventory(projectRoot, target.feature, { featureDir: paths.featureRoot });
    payload = {
      ...res,
      inventory,
      confirmation_handoff: buildConfirmationHandoff(projectRoot, target.feature, paths, {
        sessionRef,
        explicitReceipt: res.batch_receipt_path || null,
        inventory,
        initMissing: res.missing ?? [],
      }),
    };
  }
  emit(payload, jsonMode, formatInitText(res, target.feature ?? target.locator));
  return res.ok ? 0 : 1;
}

const INVENTORY_ALLOWED_KEYS = new Set(['operation', 'mode', 'locator', 'session_ref', 'receipt']);

function handleInventoryOperation(projectRoot, feature, paths, { data, flags, values, explicitRequest }) {
  if (flags.has('--meeting-corrections') || values.has('--retire') || values.has('--scope') || values.has('--preview')) {
    return fail('conflicting_import_operation', 'operation:"inventory" 不可与 --preview / --retire / --meeting-corrections / --scope 同时使用');
  }
  const extraKeys = Object.keys(data).filter(k => !INVENTORY_ALLOWED_KEYS.has(k));
  if (extraKeys.length) {
    return fail('conflicting_import_operation', `operation:"inventory" 仅执行盘点，不得携带选用或确认字段：${extraKeys.join('、')}`);
  }
  const mode = data.mode ?? 'dev';
  if (mode !== 'dev' && mode !== 'update') {
    return fail('invalid_import_operation', `operation:"inventory" 的 mode 仅支持 dev 或 update，收到：${mode}`);
  }
  const reqSessionRef = explicitRequest ? readRequestSessionRef(projectRoot, explicitRequest) : null;
  const cliSessionRef = values.get('--session-ref') || (typeof data.session_ref === 'string' && data.session_ref.trim() ? data.session_ref.trim() : null);
  if (reqSessionRef && cliSessionRef && reqSessionRef !== cliSessionRef) {
    return fail('session_ref_mismatch', `--session-ref（${cliSessionRef}）与原请求起始引用（${reqSessionRef}）不一致`);
  }
  const sessionRef = reqSessionRef || cliSessionRef || null;
  if (sessionRef && !parseSessionUserId(sessionRef)) {
    return fail('invalid_session_ref', `起始引用格式无效（须含 #<消息ID>）：${sessionRef}`);
  }
  let explicitReceipt = values.get('--receipt') || (typeof data.receipt === 'string' && data.receipt.trim() ? data.receipt.trim() : null);
  let verifiedReceipt = null;
  let acqMissing = [];
  const reqLocator = explicitRequest ? readRequestSourceLocator(projectRoot, explicitRequest) : null;
  const dataLocator = typeof data.locator === 'string' && data.locator.trim() ? data.locator.trim() : null;
  const isLocalLocator = Boolean(
    (reqLocator && reqLocator.startsWith('local:'))
    || (dataLocator && dataLocator.startsWith('local:')),
  );

  if (!isLocalLocator && isSystemRequirement(feature)) {
    if (explicitReceipt) {
      const checked = readVerifiedBatchReceipt(projectRoot, paths.featureRoot, feature, explicitReceipt, { expectedSessionRef: sessionRef });
      if (!checked.ok) return fail('invalid_receipt', checked.error, explicitReceipt);
      verifiedReceipt = checked.receipt;
    } else if (sessionRef) {
      const found = findMatchingBatchReceipts(projectRoot, paths.featureRoot, feature, sessionRef);
      if (found.invalid.length) {
        return fail('invalid_receipt', `匹配的系统回执不可用：${found.invalid.map(i => `${i.path}（${i.reason}）`).join('；')}`);
      }
      if (found.matches.length === 1) {
        verifiedReceipt = found.matches[0];
        explicitReceipt = verifiedReceipt.project_path;
      } else if (found.matches.length > 1) {
        return fail('receipt_ambiguous', `当前会话存在多份本单系统回执（${found.matches.map(m => m.project_path).join('、')}），请显式传 --receipt 指定`);
      } else {
        const stamp = new Date().toISOString().replace(/[:.]/g, '-');
        const destAbs = resolveAuthorizedPath(projectRoot, [projectRoot], path.join(paths.featureRoot, 'materials', `batch-${stamp}`));
        const acqRes = acquire(
          { projectRoot, feature, locator: feature, kind: 'system' },
          destAbs,
          { allowedRoots: [projectRoot], saveBatchReceipt: true, sessionRef },
        );
        acqMissing = acqRes.missing ?? [];
        if (acqRes.batch_receipt_path) {
          explicitReceipt = acqRes.batch_receipt_path;
          const checked = readVerifiedBatchReceipt(projectRoot, paths.featureRoot, feature, explicitReceipt, { expectedSessionRef: sessionRef });
          if (checked.ok) verifiedReceipt = checked.receipt;
        } else if (!acqRes.ok) {
          return fail(acqRes.reason || 'source_fetch_failed', acqRes.unlock_condition || '外部取材失败', '', {
            operation: 'inventory',
            feature,
            reason: acqRes.reason || 'source_fetch_failed',
            unlock_condition: acqRes.unlock_condition || '外部取材失败',
          });
        }
      }
    }
  }

  const inventory = inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot, receipt: verifiedReceipt });
  const confirmation_handoff = buildConfirmationHandoff(projectRoot, feature, paths, {
    sessionRef,
    explicitReceipt,
    requestFile: explicitRequest,
    inventory,
    initMissing: acqMissing,
    mode,
  });
  return { ok: true, operation: 'inventory', feature, inventory, confirmation_handoff };
}

const IMPORT_EXCLUSIVE_OPTS = ['--preview', '--data', '--meeting-corrections', '--retire', '--scope'];

function checkImportOpConflict(flags, values) {
  const active = IMPORT_EXCLUSIVE_OPTS.filter(opt => values.has(opt) || flags.has(opt));
  if (active.length > 1) {
    return fail('conflicting_import_operation', `import 子操作互斥，不可同时传入：${active.join(' 与 ')}`);
  }
  for (const valOpt of ['--preview', '--data', '--retire', '--scope']) {
    if (flags.has(valOpt) && !values.has(valOpt)) {
      return fail('missing_option_value', `${valOpt} 缺少参数值`);
    }
  }
  return null;
}

function handleImport(projectRoot, feature, paths, flags, values, jsonMode, explicitRequest = null) {
  const unknownImportOpt = [...flags, ...values.keys()].find(opt => !IMPORT_ALLOWED_FLAGS.has(opt));
  if (unknownImportOpt) {
    return fail('unknown_option', `import 不支持参数 ${unknownImportOpt}，请按 import --help 用法传参`);
  }
  const conflict = checkImportOpConflict(flags, values);
  if (conflict) return conflict;
  const selectionData = values.has('--data') ? readJsonArg(values.get('--data'), projectRoot) : null;
  if (selectionData !== null && (typeof selectionData !== 'object' || Array.isArray(selectionData))) {
    return fail('invalid_data', '--data 参数必须是 JSON 对象');
  }
  if (selectionData && Object.hasOwn(selectionData, 'operation')) {
    if (selectionData.operation !== 'inventory') {
      return fail('invalid_import_operation', `不支持的 import operation：${selectionData.operation}`);
    }
    return handleInventoryOperation(projectRoot, feature, paths, { data: selectionData, flags, values, explicitRequest });
  }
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
  const reqOrigin = explicitRequest ? readRequestOriginContext(projectRoot, explicitRequest) : null;
  const reqSessionRef = reqOrigin?.sessionRef ?? null;
  const cliSessionRef = values.get('--session-ref') || null;
  const dataSessionRef = typeof selectionData?.session_ref === 'string' && selectionData.session_ref.trim() ? selectionData.session_ref.trim() : null;
  if (reqSessionRef && cliSessionRef && reqSessionRef !== cliSessionRef) {
    return fail('session_ref_mismatch', `--session-ref（${cliSessionRef}）与原请求起始引用（${reqSessionRef}）不一致`);
  }
  if (reqSessionRef && dataSessionRef && reqSessionRef !== dataSessionRef) {
    return fail('session_ref_mismatch', `--data.session_ref（${dataSessionRef}）与原请求起始引用（${reqSessionRef}）不一致`);
  }
  const sessionRef = cliSessionRef || reqSessionRef;
  const receiptPath = values.get('--receipt') || null;
  try {
    return importSources(projectRoot, feature, {
      selectionData,
      sessionRef,
      receiptPath,
      originText: reqOrigin?.userText ?? null,
      expectedUserId: reqOrigin?.userId ?? null,
    });
  } catch (error) {
    if (error instanceof MaterialError && error.details?.rule === 'import_classification_required') {
      const classifyPath = relDisplay(projectRoot, path.join(paths.featureRoot, 'inbox', '.classify.json'));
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

function handleStatus(projectRoot, feature, paths, values, ctx = null) {
  const storyExists = fs.existsSync(paths.storyPath);
  const status = {
    ok: true,
    feature,
    source: paths.source,
    output_root: paths.featureRel,
    story_path: relDisplay(projectRoot, paths.storyPath),
    story: storyExists,
    ...(storyExists ? { story_sha256: sha256Hex(fs.readFileSync(paths.storyPath)) } : {}),
  };
  if (ctx?.reason === 'ambiguous_request') {
    status.ambiguous = true;
    status.candidates = ctx.candidates;
  } else {
    status.inventory = inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot });
    const reqSessionRef = values?.get('--session-ref')
      || (values?.get('--request-file') ? readRequestSessionRef(projectRoot, values.get('--request-file')) : null)
      || (ctx?.detail?.request_file ? readRequestSessionRef(projectRoot, ctx.detail.request_file) : null);
    const explicitReceipt = values?.get('--receipt') || null;
    if (reqSessionRef || explicitReceipt) {
      status.confirmation_handoff = buildConfirmationHandoff(projectRoot, feature, paths, {
        sessionRef: reqSessionRef,
        explicitReceipt,
        inventory: status.inventory,
      });
    }
  }
  const explicitRequest = values?.get('--request-file') || null;
  const hasFramework = fs.existsSync(path.join(projectRoot, 'framework', 'harness', 'package.json'));

  // 1) 受管状态先认已解析的同一原生请求与实际准入，避免按 feature 重查另一主体
  const formatManagedEntry = (row, detail) => ({
    request_file: detail.request_file,
    subject_id: row.subject_id,
    locator: row.locator,
    origin_request: row.origin_request ?? null,
    design_intent: detail.design_intent ?? null,
    policy: detail.policy ?? null,
    output_root: detail.output_root,
    document_path: detail.document_path,
    external_source: detail.external_source,
    source_refs: detail.source_refs,
    material_sources: detail.material_sources,
    publication_sources: detail.external_source?.publication_sources ?? [],
    publication: detail.publication,
    completion: detail.completion,
    archive_pending: detail.archive_pending,
    origin_gap: detail.origin_gap,
  });
  if (ctx?.managed && ctx.row && ctx.detail) {
    status.managed = { requests: [formatManagedEntry(ctx.row, ctx.detail)] };
  } else if (hasFramework) {
    try {
      const reqs = findManagedDesignRequests(projectRoot, { feature, requestFile: explicitRequest });
      if (reqs.length) {
        status.managed = {
          requests: reqs.map(row => {
            const bpId = row.subject_id || row.locator || feature;
            try {
              const detail = readManagedDesignRequest(projectRoot, { blueprintId: bpId, requestFile: row.request_file });
              return formatManagedEntry(row, detail);
            } catch (e) {
              return { request_file: row.request_file, subject_id: row.subject_id, locator: row.locator, error: String(e?.message ?? e) };
            }
          }),
        };
      }
    } catch (e) {
      status.managed_error = String(e?.message ?? e);
    }
  }

  const bpReqFile = ctx?.row?.request_file ?? status.managed?.requests?.[0]?.request_file ?? explicitRequest ?? null;
  const designRead = hasFramework && fs.existsSync(paths.blueprintPath)
    ? readBlueprint(projectRoot, feature, 'draft', null, bpReqFile ? { requestFile: bpReqFile } : null)
    : null;
  if (designRead) status.design_admitted = designRead.status === 'ok' ? designRead.admitted : false;
  const statusEdition = attachStoryEdition(paths, storyExists, buildBasisIdentity(paths, { reqFile: bpReqFile, designRead }));
  if (statusEdition) {
    status.edition_id = statusEdition.edition_id;
    status.edition = statusEdition;
  }

  // 2) 独立导入索引仅在存在 AR/story-src/materials.json 时读取，与受管状态严格分开
  if (!fs.existsSync(paths.materialsPath)) return status;
  const storyText = storyExists ? fs.readFileSync(paths.storyPath, 'utf8') : null;
  const { meetings, adopted_gaps, conflictFiles } = resolveAdoptedMaterials(projectRoot, feature, { designRead, storyText, featureRoot: paths.featureRoot });
  return { ...status, meetings, adopted_gaps, conflictFiles, design_admitted: designRead ? (designRead.status === 'ok' ? designRead.admitted : false) : false };
}

function buildBasisIdentity(paths, { reqFile = null, designRead = null, materials = null } = {}) {
  const basis = {};
  if (reqFile) basis.request_file = reqFile;
  if (designRead?.blueprint_ref?.artifact_sha256) basis.blueprint_sha256 = designRead.blueprint_ref.artifact_sha256;
  const mat = materials ?? snapshotProcessedMaterials(paths);
  if (mat?.digest) basis.materials_digest = mat.digest;
  return Object.keys(basis).length ? basis : { local_story_only: true };
}

function attachStoryEdition(paths, storyExists, basisIdentity) {
  if (!storyExists || !fs.existsSync(paths.storyPath)) return null;
  try {
    const storyBytes = fs.readFileSync(paths.storyPath);
    const assets = figureAssets(paths.featureRoot, storyBytes.toString('utf8'));
    return buildStoryEdition({ storyBytes, figureAssets: assets, basisIdentity });
  } catch {
    return null;
  }
}

function readUpdateHostBundle(projectRoot, feature, paths, ctx, { queryPublicationStatus = false } = {}) {
  const detail = ctx?.detail ?? null;
  const reqFile = ctx?.row?.request_file ?? detail?.request_file ?? null;
  let designRead = null;
  if (fs.existsSync(path.join(projectRoot, 'framework', 'harness', 'package.json'))) {
    try { designRead = readBlueprint(projectRoot, feature, 'draft', null, reqFile ? { requestFile: reqFile } : null); } catch { designRead = null; }
  }
  const pub = detail?.publication ?? null;
  const comp = detail?.completion ?? null;
  const pubDoc = detail?.publication_doc ?? null;
  const recordedDocSha = pubDoc?.draft?.document?.sha256 ?? null;
  const diskStorySha = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const draftMatches = recordedDocSha && diskStorySha ? diskStorySha === recordedDocSha : null;
  const subjectId = ctx?.row?.subject_id ?? ctx?.subject_id ?? feature;
  const pubQuery = (queryPublicationStatus && reqFile && detail)
    ? readPublicPublicationStatus(projectRoot, { requestFile: reqFile, blueprintId: ctx?.row?.subject_id ?? null })
    : null;
  const reviewRequired = pubQuery
    ? (pubQuery.ok ? pubQuery.publication.review.required : null)
    : (typeof pub?.review_required === 'boolean' ? pub.review_required : null);
  const reviewStatus = pubQuery
    ? (pubQuery.ok ? pubQuery.publication.review.verdict : null)
    : (pubDoc?.review?.verdict?.status ?? null);
  const sameEditionVerified = pubQuery
    ? Boolean(pubQuery.ok && pubQuery.publication.review.required === true && pubQuery.publication.review.current === true)
    : Boolean(pub?.review_required === true && comp?.complete === true && draftMatches === true && reviewStatus === 'ready');
  const hostContext = {
    request_file: reqFile,
    subject_id: subjectId,
    ambiguous_request: ctx?.ok === false && ctx?.reason === 'ambiguous_request',
    candidates: ctx?.candidates ?? null,
    design_status: designRead?.status ?? 'absent',
    design_admitted: designRead?.status === 'ok' ? designRead.admitted : null,
    canonical_cu_ids: Array.isArray(designRead?.units) ? designRead.units.map(u => u.id ?? u.change_unit_id).filter(Boolean) : [],
    origin_request: detail?.origin_request ?? ctx?.row?.origin_request ?? null,
    publication_mode: pub?.mode ?? null,
    publication_required: pubQuery
      ? (pubQuery.ok ? pubQuery.publication.required : null)
      : (typeof pub?.required === 'boolean' ? pub.required : null),
    host_review_required: reviewRequired,
    host_review_status: reviewStatus,
    host_review_verified: reqFile && detail ? sameEditionVerified : null,
    ...(pubQuery ? { publication_status_query: pubQuery } : {}),
    recorded_draft_sha256: recordedDocSha,
    draft_sha256_matches: draftMatches,
  };
  return { hostContext, designRead };
}

function handleUpdate(projectRoot, feature, paths, values, flags, ctx = null) {
  const id = values.get('--update-id');
  const action = values.get('--action');
  const receiptPath = values.get('--receipt') || null;
  const sessionRef = values.get('--session-ref') || null;
  const renumber = Boolean(flags?.has('--renumber'));
  const candidatePath = values.get('--candidate') || null;
  const data = values.has('--data') ? readJsonArg(values.get('--data'), projectRoot) : {};
  switch (action) {
    case 'inputs': {
      const { hostContext, designRead } = readUpdateHostBundle(projectRoot, feature, paths, ctx);
      const inventory = inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot });
      const basisIdentity = buildBasisIdentity(paths, { reqFile: hostContext.request_file, designRead });
      return updateInputs(paths, id, values.get('--request'), data, { hostContext, inventory, receiptPath, sessionRef, basisIdentity });
    }
    case 'prepare': {
      const { hostContext, designRead } = readUpdateHostBundle(projectRoot, feature, paths, ctx);
      const inventory = inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot });
      const basisIdentity = buildBasisIdentity(paths, { reqFile: hostContext.request_file, designRead });
      return updatePrepare(paths, updateRecord(paths, id).record, { receiptPath, sessionRef, renumber, candidatePath, inventory, basisIdentity });
    }
    case 'status': {
      const inventory = inspectInboxInventory(projectRoot, feature, { featureDir: paths.featureRoot });
      if (id) {
        const { hostContext, designRead } = readUpdateHostBundle(projectRoot, feature, paths, ctx);
        const basisIdentity = buildBasisIdentity(paths, { reqFile: hostContext.request_file, designRead });
        return updatePrepare(paths, updateRecord(paths, id).record, { receiptPath, sessionRef, inventory, basisIdentity });
      }
      const { hostContext, designRead } = readUpdateHostBundle(projectRoot, feature, paths, ctx, { queryPublicationStatus: true });
      let adoptedMaterials = null;
      if (fs.existsSync(paths.materialsPath)) {
        const storyText = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath, 'utf8') : null;
        try { adoptedMaterials = resolveAdoptedMaterials(projectRoot, feature, { designRead, storyText, featureRoot: paths.featureRoot }); } catch { adoptedMaterials = null; }
      }
      const needConfirmHandoff = Boolean(
        sessionRef
        || receiptPath
        || (inventory?.items ?? []).some(it => it?.state === 'pending')
        || (inventory?.direct_items ?? []).some(it => it?.state === 'pending'),
      );
      const confirmationHandoff = needConfirmHandoff
        ? buildConfirmationHandoff(projectRoot, feature, paths, {
          sessionRef, explicitReceipt: receiptPath, requestFile: values.get('--request-file') || null, inventory, mode: 'update',
        })
        : null;
      const basisIdentity = buildBasisIdentity(paths, { reqFile: hostContext.request_file, designRead });
      return updateStatusInventory(paths, { inventory, hostContext, adoptedMaterials, receiptPath, sessionRef, confirmationHandoff, basisIdentity });
    }
    case 'feedback': return updateFeedback(paths, id, data);
    case 'apply': {
      const { hostContext } = readUpdateHostBundle(projectRoot, feature, paths, ctx);
      return updateApply(paths, id, {
        candidatePath: candidatePath || data.author_candidate || null,
        baseSha: data.base_sha256 || null,
        hostContext,
      });
    }
    case 'restore': return updateRestore(paths, id);
    case 'close': {
      const { hostContext, designRead } = readUpdateHostBundle(projectRoot, feature, paths, ctx, { queryPublicationStatus: true });
      const basisIdentity = buildBasisIdentity(paths, { reqFile: hostContext.request_file, designRead });
      const result = updateClose(paths, id, data, { basisIdentity });
      const hasEffectiveBehaviorChange = (result.opinions ?? []).some(o =>
        o.kind === 'behavior' && (o.decision?.outcome === 'accepted' || o.pending || Boolean(o.conflict && o.decision?.outcome !== 'retained' && o.decision?.outcome !== 'equivalent')));
      const storyModified = Boolean(result.ownedAfter && Object.hasOwn(result.ownedAfter, 'AR/story.md'));
      const figuresModified = Object.keys(result.ownedAfter ?? {}).some(k => k !== 'AR/story.md');
      const reviewChecks = {
        needs_engineering_recheck: hasEffectiveBehaviorChange,
        needs_story_recheck: Boolean((storyModified || figuresModified) && hostContext.host_review_verified !== true),
        local_closed_not_platform_accepted: true,
        outcome_category: result.status !== 'closed'
          ? 'open_pending'
          : hasEffectiveBehaviorChange
            ? 'behavior_updated_recheck_required'
            : (!storyModified && !figuresModified)
              ? 'no_draft_edit_retained'
              : hostContext.host_review_required === true
                ? 'local_updated_review_required'
                : 'local_wording_updated',
      };
      if (result.status !== 'closed') return { ...result, host_context: hostContext, review_checks: reviewChecks };
      try {
        return { ...result, host_context: hostContext, review_checks: reviewChecks, usage: recordUsage(paths, 'story update', result) };
      } catch (error) {
        return {
          ...result,
          host_context: hostContext,
          review_checks: reviewChecks,
          usage: { recorded: false, reason: error.message, action: '修复账本后用同一编号 close 只补记录，不重做业务' },
        };
      }
    }
    default: return fail('invalid_update', '请指定本次更新动作');
  }
}

async function run() {
  const { cmd, positionals, flags, values } = parseArgs(process.argv.slice(2));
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
    return fail('unknown_command', `不支持命令 ${cmd}，请按 --help 用法或原生请求入口办理`);
  }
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
  if (cmd === 'import' && (values.has('--preview') || flags.has('--preview'))) {
    const conflict = checkImportOpConflict(flags, values);
    if (conflict) return conflict;
    return previewSource(path.resolve(projectRoot, values.get('--preview')));
  }
  if (!feature) return fail('missing_feature', '请指定 --feature 或取件目录');
  if (cmd !== 'init' && !isValidFeatureId(feature)) {
    return fail('invalid_feature_id', `无效需求编号：${feature}`);
  }
  if (cmd === 'init') return handleInit(projectRoot, feature, values, jsonMode);
  if (cmd === 'import') {
    const explicitRequest = values.get('--request-file') || null;
    let outputRoot = null;
    if (explicitRequest) {
      const impCtx = resolveStoryContext(projectRoot, { feature, requestFile: explicitRequest });
      if (!impCtx.ok) return fail(impCtx.reason, impCtx.message, explicitRequest, { ...(impCtx.candidates ? { candidates: impCtx.candidates } : {}) });
      outputRoot = impCtx.output_root;
    }
    const paths = resolveProjectPaths(projectRoot, feature, outputRoot ? { outputRoot } : {});
    const badStateRel = findUnsupportedSrcState(paths);
    if (badStateRel) {
      return fail('unsupported_src_state', `${badStateRel} 不在当前 AR/story-src 允许的状态文件合同内，原文件保持不变`, badStateRel);
    }
    return handleImport(projectRoot, feature, paths, flags, values, jsonMode, explicitRequest);
  }

  const explicitRequest = values.get('--request-file') || null;
  const isPublishArchive = cmd === 'publish' && flags.has('--archive');
  const ctx = resolveStoryContext(projectRoot, {
    feature,
    locator: isPublishArchive && explicitRequest ? feature : null,
    requestFile: explicitRequest,
    requireExternalLocator: Boolean(isPublishArchive && explicitRequest),
  });
  if (!ctx.ok) {
    if (cmd === 'status' && !explicitRequest && ctx.reason === 'ambiguous_request') {
      const defPaths = resolveProjectPaths(projectRoot, feature);
      return handleStatus(projectRoot, feature, defPaths, values, ctx);
    }
    if (cmd === 'update' && values.get('--action') === 'status' && !values.get('--update-id') && !explicitRequest && ctx.reason === 'ambiguous_request') {
      const defPaths = resolveProjectPaths(projectRoot, feature);
      return handleUpdate(projectRoot, feature, defPaths, values, flags, ctx);
    }
    if (cmd === 'publish' && flags.has('--status') && !explicitRequest && ctx.reason === 'ambiguous_request') {
      const defPaths = resolveProjectPaths(projectRoot, feature);
      return await publicationStatus(defPaths, values);
    }
    return fail(ctx.reason, ctx.message, explicitRequest ?? '', {
      ...(ctx.candidates ? { candidates: ctx.candidates } : {}),
    });
  }
  const paths = resolveProjectPaths(projectRoot, feature, { outputRoot: ctx.output_root });
  const badStateRel = findUnsupportedSrcState(paths);
  if (badStateRel) {
    return fail('unsupported_src_state', `${badStateRel} 不在当前 AR/story-src 允许的状态文件合同内，原文件保持不变`, badStateRel);
  }
  if (cmd === 'status') return handleStatus(projectRoot, feature, paths, values, ctx);
  if (cmd === 'check') {
    const res = checkFile(paths, values.has('--acceptance') ? readJsonArg(values.get('--acceptance'), projectRoot) : [], structureSource);
    const reqFile = ctx.row?.request_file ?? ctx.detail?.request_file ?? null;
    const detail = ctx.detail ?? null;
    const diskStorySha = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
    const pub = detail?.publication ?? null;
    const comp = detail?.completion ?? null;
    const pubDoc = detail?.publication_doc ?? null;
    const recordedDraft = pubDoc?.draft ?? null;
    const recordedDocSha = recordedDraft?.document?.sha256 ?? null;
    const recordedDocPath = recordedDraft?.document?.path ?? null;
    const draftShaMatches = recordedDocSha && diskStorySha ? (diskStorySha === recordedDocSha) : null;
    const pubQuery = (reqFile && detail)
      ? readPublicPublicationStatus(projectRoot, { requestFile: reqFile, blueprintId: ctx.row?.subject_id ?? null })
      : null;
    const hostReviewRequired = pubQuery
      ? (pubQuery.ok ? pubQuery.publication.review.required : null)
      : (typeof pub?.review_required === 'boolean' ? pub.review_required : null);
    const reviewVerdictStatus = pubQuery
      ? (pubQuery.ok ? pubQuery.publication.review.verdict : null)
      : (pubDoc?.review?.verdict?.status ?? null);
    const sameEditionVerified = Boolean(
      pubQuery?.ok === true
      && pubQuery.publication.review.required === true
      && pubQuery.publication.review.current === true,
    );
    const hostAccepted = pubQuery
      ? Boolean(pubQuery.ok && pubQuery.publication.complete && (!pubQuery.publication.review.required || pubQuery.publication.review.current))
      : null;
    const unverifiedScope = ['本地结构检查不替代独立业务语义与视觉实看'];
    if (!reqFile || !detail) {
      unverifiedScope.push('未关联受管原请求：未核宿主成文决定、独立审读与正式接收');
    } else {
      if (detail.origin_gap) unverifiedScope.push(`原请求存在来源缺口：${detail.origin_gap}`);
      if (pubQuery && !pubQuery.ok) {
        unverifiedScope.push(`宿主公开出版状态查询未通过：${pubQuery.error}`);
      }
      if (!recordedDocPath) {
        unverifiedScope.push('已找到原请求但尚未形成宿主已签发草稿（请求存在不等于正式签发）');
      } else if (draftShaMatches === false) {
        unverifiedScope.push('当前磁盘正文摘要与宿主已记录草稿不一致（正文已换版，既有审读与接收不再适用）');
      }
      if (hostReviewRequired === true && !sameEditionVerified) {
        unverifiedScope.push(pubQuery?.publication?.review?.reason
          ? `本单要求独立审读，当前同版审读未通过（${pubQuery.publication.review.reason}）`
          : (reviewVerdictStatus
            ? `本单要求独立审读，当前同版审读未通过（记录结论：${reviewVerdictStatus}）`
            : '本单要求独立审读，尚未取得同版独立通过判词'));
      }
    }
    const context = {
      check_scope: 'local_structure_only',
      request_file: reqFile,
      request_present: Boolean(reqFile),
      request_signed: Boolean(reqFile && recordedDocPath),
      subject_id: ctx.row?.subject_id ?? ctx.subject_id ?? feature,
      publication_mode: pub?.mode ?? null,
      publication_required: pubQuery
        ? (pubQuery.ok ? pubQuery.publication.required : null)
        : (typeof pub?.required === 'boolean' ? pub.required : null),
      publication_issued: Boolean(recordedDocPath),
      story_sha256: diskStorySha,
      recorded_draft_sha256: recordedDocSha,
      draft_sha256_matches: draftShaMatches,
      host_review_required: hostReviewRequired,
      host_review_status: reviewVerdictStatus,
      host_review_verified: reqFile && detail ? sameEditionVerified : null,
      host_accepted: reqFile && detail ? hostAccepted : null,
      ...(pubQuery ? { publication_status_query: pubQuery } : {}),
      host_receipt: comp?.result?.receipt ?? null,
      unverified_scope: unverifiedScope,
    };
    return { ...res, ...context };
  }
  if (cmd === 'view') {
    if (flags.has('--id') || values.get('--id') === '') return fail('invalid_figure_id', '缺图号，请先查 view --mode status');
    const mode = values.get('--mode') ?? 'status';
    const storyRel = values.get('--candidate') || 'AR/story.md';
    const result = mode === 'status'
      ? readingWork(paths.featureRoot, undefined, { storyRel })
      : switchView(paths.featureRoot, mode, {
          id: values.get('--id'),
          recoverFromMirror: flags.has('--recover-mirror'),
          syncFrom: values.get('--sync') || null,
          expectedStorySha: values.get('--expected-story-sha') || null,
          expectedMirrorSha: values.get('--expected-mirror-sha') || null,
          storyRel,
        });
    return { feature_dir: paths.featureRel, ...result };
  }
  if (cmd === 'update') return handleUpdate(projectRoot, feature, paths, values, flags, ctx);
  if (flags.has('--status')) return await publicationStatus(paths, values);
  return publish(paths, flags, values);
}

try {
  const result = await run();
  if (typeof result === 'number') process.exitCode = result;
  else {
    console.log(JSON.stringify(result));
    if (result.ok === false || result.problems?.length) process.exitCode = 1;
  }
} catch (error) {
  console.log(JSON.stringify(fail('operation_failed', error.message)));
  process.exitCode = 1;
}
