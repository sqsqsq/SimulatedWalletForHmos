import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { prepareDesignRequest, type PreparedDesignRequest } from './automatic-request';
import { componentBlueprintPath, loadCanonicalBlueprint, resolveComponentBlueprintRef } from './component-blueprint-path';
import { asRecord } from './component-blueprint-model';
import { isSmallBlueprintRequest, validateComponentBlueprint } from './component-blueprint-validator';
import { currentScopeItems } from './blueprint-requirement-traceability';
import { validateBlueprintReviewPublication } from './blueprint-host-seams';
import { blueprintReviewPath, materializeBlueprintReview } from './blueprint-review-materialization';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { DESIGN_PUBLICATION_TIMING, resolveDesignExtensionBindings, runDesignExtensionAction } from './design-extension-action';
import { releaseLock, tryAcquireLock } from './goal-run-lock';
import { capturePhaseInvocationSnapshot, diffPhaseInvocationSnapshots } from './phase-write-boundary';
import type { DesignRepairInvocationGuard, DesignRepairInvokeOutcome } from './design-repair-unattended';
import { stableStringify } from './evidence-bytes';
import { selectBlueprintRequestContent } from './blueprint-skill-projection';
import type { RequestIntake } from './request-intake';
import type { ExternalDesignSource } from './design-source-acquisition';

export const DESIGN_PUBLICATION_AUTHOR = 'design-publication-author';

type Mode = NonNullable<RequestIntake['design_intent']>['publication'];
type RemoteVersion = { revision: string; sha256: string };
type Document = { path: string; sha256: string };
type Design = { kind: 'compact' | 'full'; revision: number; sha256: string; review_sha256?: string };

export interface DesignPublicationRequest {
  projectRoot: string;
  frameworkRoot: string;
  blueprintId: string;
  requestFile: string;
  sessionRef?: string;
  deadline?: string;
  signal?: AbortSignal;
}

type Author = (instruction: string, guard: DesignRepairInvocationGuard, deadline?: string) => Promise<DesignRepairInvokeOutcome>;
export type DesignPublicationResult = { status: 'skipped' | 'local' | 'archived' | 'released' | 'handoff' | 'waiting';
  document?: string; receipt?: string; reason?: string; unlock_condition?: string; next_command?: string; wait_kind?: 'external' | 'human' };

interface ArchivePayload {
  locator: string;
  blueprint_id: string;
  component_id: string;
  request_file: string;
  design: Design;
  document: Document;
  baseline: RemoteVersion;
}

interface PublicationState {
  draft?: { basis: string; document: Document };
  pending?: { payload: ArchivePayload; receipt: string; plugin: string; correction?: string };
  success?: NonNullable<PublicationState['pending']>;
  applied_correction?: string;
  construction_released?: true;
}

const sha = (data: string | Buffer) => createHash('sha256').update(data).digest('hex');
const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const equal = (a: unknown, b: unknown) => stableStringify(a) === stableStringify(b);
const isHash = (value: unknown): value is string => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const fileData = (file: string) => fs.readFileSync(file);
function remoteVersion(value: unknown): RemoteVersion | undefined {
  const version = asRecord(value);
  if (typeof version?.revision === 'string' && version.revision.trim() && isHash(version.sha256)) {
    return { revision: version.revision, sha256: version.sha256 };
  }
  return undefined;
}

function nextCommand(input: DesignPublicationRequest): string {
  return `npm run check:component-blueprint -- --project-root ${JSON.stringify(input.projectRoot)} --blueprint ${JSON.stringify(input.blueprintId)} --request-file ${JSON.stringify(input.requestFile)} --deliver-publication --json`;
}

function waiting(input: DesignPublicationRequest, reason: string, unlock_condition: string, wait_kind: 'external' | 'human' = 'external'): DesignPublicationResult {
  return { status: 'waiting', reason, unlock_condition, wait_kind, next_command: nextCommand(input) };
}

function readObject(file: string): Record<string, unknown> {
  const record = asRecord(JSON.parse(fs.readFileSync(file, 'utf8')));
  if (!record) throw new Error('本地出版依据格式无效。');
  return record;
}

function publicationRecord(projectRoot: string, requestFile: string): string {
  return realProjectPath(projectRoot, relative(projectRoot, path.join(path.dirname(requestFile), 'publication.json')), '本单出版记录');
}

function readPublicationState(file: string): PublicationState {
  return fs.existsSync(file) ? readObject(file) : {};
}

function readOriginal(input: DesignPublicationRequest) {
  const requestFile = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  if (!fs.existsSync(requestFile)) return undefined;
  const prepared = prepareDesignRequest({ ...input, sessionRef: undefined, userDeadlineAt: input.deadline, readonly: true });
  if (input.sessionRef && input.sessionRef !== prepared.intake?.session_ref) {
    throw new Error('请先沿本单原请求受理真实用户更正，再续办归档。');
  }
  return { requestFile, prepared, source: prepared.externalSource, intent: prepared.intake?.design_intent };
}

function selectBindings(input: DesignPublicationRequest, mode: Mode, source?: ExternalDesignSource) {
  const candidates = resolveDesignExtensionBindings(input.projectRoot, DESIGN_PUBLICATION_TIMING, source?.plugin_id, input.frameworkRoot);
  const enabled = candidates.filter(candidate => candidate.enabled && candidate.absPath);
  const actions = (mode === 'local' ? candidates.filter(candidate => !candidate.issue) : enabled)
    .filter(candidate => candidate.kind === 'action' && candidate.document && enabled.some(binding => binding.ability === candidate.ability && binding.kind === 'knowledge'));
  const action = actions.length === 1 ? actions[0] : undefined;
  const knowledge = action && enabled.filter(candidate => candidate.ability === action.ability && candidate.kind === 'knowledge');
  const ready = !!action && knowledge?.length === 1 && (mode !== 'archive' || !!source?.plugin_id && !!source.locator);
  return { action, knowledge: knowledge?.[0], ready,
    problem: candidates.filter(binding => binding.selected && (!binding.enabled || binding.issue)).map(binding => `${binding.ability}:${binding.id} ${binding.reason ?? '资源不可用'}`).join('；') };
}

export function designPublicationSummary(prepared?: PreparedDesignRequest) {
  const intake = prepared?.intake;
  if (!intake) return undefined;
  const intent = intake.design_intent;
  const mode: Mode = intent?.publication ?? 'none';
  const source = intent?.source;
  const evidence = intent?.evidence ?? { session_ref: intake.session_ref, user_id: intake.user.id, quote: intake.user.text };
  const subject = source ? `本单 ${source.locator}（${source.plugin_id}）` : '本次无选定外部单';
  const decision = mode === 'archive' ? '按请求归档' : mode === 'local' ? '只交付本地 Story' : '当前不归档';
  const endpoint = intent?.source_only ? '取材后结束' : intent?.design_only ? '交付止于设计' : '沿原交付终点';
  const currentText = intake.user_messages?.at(-1)?.text ?? intake.user.text;
  const independent = /(?:施工|开工|实现|开发|编码).{0,12}(?:不用|无需|不必|不需要)等(?:待)?.{0,10}(?:归档|回执|读回)|(?:归档|回执).{0,10}(?:并行|不阻塞|不影响).{0,10}(?:施工|开工|开发)/u.test(currentText);
  return { mode, design_only: intent?.design_only === true, ...(source ? { source } : {}), evidence,
    summary: `${subject}，${decision}，${endpoint}，依据原用户消息「${evidence.quote}」。`,
    ...(intent?.construction_waits_for_approval ? { construction_waits_for_approval: true as const } : {}),
    ...(mode === 'archive' && independent ? { construction_independent_of_publication: true as const } : {}) };
}

export function describeDesignPublication(input: DesignPublicationRequest):
  (NonNullable<ReturnType<typeof designPublicationSummary>> & { bindings_ready: boolean; reason?: string; command?: string }) | undefined {
  const original = readOriginal(input);
  const selected = designPublicationSummary(original?.prepared);
  if (!original || original.prepared.originGap || !selected) return undefined;
  if (selected.mode === 'none') return { ...selected, bindings_ready: true };
  const selection = selectBindings(input, selected.mode, original.source);
  return { ...selected, bindings_ready: selection.ready, command: nextCommand(input),
    ...(!selection.ready ? { reason: selection.problem || '未启用本单所需的同包归档动作和业务写作知识。' } : {}) };
}

export function publicationConstructionReleased(input: DesignPublicationRequest): boolean {
  const file = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  return readPublicationState(publicationRecord(input.projectRoot, file)).construction_released === true;
}

export function compactPublicationBound(input: DesignPublicationRequest): boolean {
  try {
    const original = readOriginal(input);
    return !!original && designBasis(input, original, false).design.kind === 'compact';
  } catch { return false; }
}

export function publicationArchivePending(input: DesignPublicationRequest): boolean {
  const file = realProjectPath(input.projectRoot, input.requestFile, '原设计请求');
  return !!readPublicationState(publicationRecord(input.projectRoot, file)).pending;
}

type Original = NonNullable<ReturnType<typeof readOriginal>>;

function designBasis(input: DesignPublicationRequest, original: Original, writeReview = true) {
  const { projectRoot, blueprintId } = input;
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  const context = { projectRoot, canonicalPath: loaded.canonicalPath, requestIntake: original.prepared.intake,
    requestSourceItems: original.prepared.currentScopeItems, requestExternalSource: Boolean(original.source) };
  if (!original.prepared.intake || original.prepared.originGap) throw new Error('本单真实用户或原始需求尚未核实。');
  const compact = isSmallBlueprintRequest(context);
  const errors = validateComponentBlueprint(loaded.blueprint, context)
    .filter(issue => issue.severity === 'BLOCKER');
  if (errors.length) throw new Error(`当前设计尚未通过：${errors.map(issue => issue.id).join('、')}`);
  const revision = Number(loaded.blueprint.revision);
  const design: Design = { kind: compact ? 'compact' : 'full', revision, sha256: loaded.artifactSha256 };
  let acceptanceIds: string[] | undefined;
  if (compact) {
    const binding = asRecord(readObject(original.requestFile).blueprint);
    const resolved = resolveComponentBlueprintRef(projectRoot, binding?.ref, loaded, context);
    const criteria = asRecord(selectBlueprintRequestContent(loaded.blueprint).acceptance)?.criteria;
    const chosen = binding?.acceptance_ids;
    if (resolved.ref.target.kind !== 'blueprint' || resolved.ref.target.id !== blueprintId || !Array.isArray(chosen) || !chosen.length
      || new Set(chosen).size !== chosen.length || !chosen.every(id => typeof id === 'string' && Array.isArray(criteria)
        && criteria.some(item => asRecord(item)?.id === id))) throw new Error('原请求尚未正式绑定当前短蓝图及适用验收条目。');
    acceptanceIds = chosen;
  } else {
    const summary = asRecord(loaded.blueprint.review_summary);
    if (asRecord(summary?.admission)?.status !== 'pass') {
      throw new Error('当前设计尚未准入。');
    }
    if (!context.requestSourceItems.length || context.requestSourceItems.some(item => !currentScopeItems(loaded.blueprint).some(entry =>
      entry.item_id === item.item_id && entry.source_ref === item.source_ref && entry.source_sha256 === item.source_sha256))) {
      throw new Error('当前完整设计未绑定本单原件。');
    }
  }
  const review = blueprintReviewPath(projectRoot, blueprintId);
  if (writeReview) {
    const rebuilt = materializeBlueprintReview(projectRoot, blueprintId, {}, { requireTrustedSources: true });
    if (rebuilt.status === 'failed') throw new Error('同版评审正文尚不可核实。');
  }
  const reviewBytes = fileData(review);
  if (validateBlueprintReviewPublication(reviewBytes.toString('utf8'), projectRoot, blueprintId).length) {
    throw new Error('评审正文与当前蓝图或有效 CU 不一致。');
  }
  design.review_sha256 = sha(reviewBytes);
  return { design, review, acceptanceIds, componentId: String(loaded.blueprint.component_id), blueprintPath: loaded.canonicalPath };
}

function protectedDocument(input: DesignPublicationRequest, document: string, featureDir: string, otherInputs: string[]): string {
  const root = input.projectRoot;
  const requested = path.resolve(featureDir, document);
  const forbidden = ['blueprint', 'goal-runs', 'context', 'reports', 'sources', 'change-units'];
  const actual = realProjectPath(root, relative(root, requested), '本单 Story 正文');
  const featureRelative = relative(featureDir, requested);
  if (!isInsideProjectRoot(featureDir, actual) || requested !== actual || !featureRelative.toLowerCase().endsWith('.md')
    || forbidden.includes(featureRelative.split('/')[0].toLowerCase())
    || otherInputs.some(file => path.relative(actual, realProjectPath(root, file, 'Story 输入')) === '')) {
    throw new Error('回传绑定的 document 必须是本需求目录内的独立 Story Markdown 正文。');
  }
  return actual;
}

function documentHash(file: string): string | undefined {
  const info = fs.lstatSync(file, { throwIfNoEntry: false });
  if (!info?.isFile() || info.nlink !== 1) return undefined;
  const bytes = fileData(file);
  return bytes.toString('utf8').trim() ? sha(bytes) : undefined;
}

function saveState(file: string, state: PublicationState) {
  const temporary = file + '.' + process.pid + '.tmp';
  try {
    fs.writeFileSync(temporary, JSON.stringify(state, null, 2) + '\n', { flag: 'wx' });
    fs.renameSync(temporary, file);
  } finally { fs.rmSync(temporary, { force: true }); }
}

function readReceipt(root: string, pending: NonNullable<PublicationState['pending']>) {
  try {
    const file = realProjectPath(root, pending.receipt, '本单回传回执');
    if (relative(root, file) !== pending.receipt) return undefined;
    const { readback, ...result } = readObject(file);
    const version = remoteVersion(readback);
    return version?.sha256 === pending.payload.document.sha256 && equal(result, pending.payload) ? version : undefined;
  } catch { return undefined; }
}

function overwriteConfirmation(locator: string, version: RemoteVersion): string {
  return `${locator} 确认归档覆盖远端版本 ${JSON.stringify(version.revision)} SHA-256 ${version.sha256}。`;
}

function revisedBaseline(intent: Original['intent'], baseline: RemoteVersion, consumed?: string): { version: RemoteVersion; correction?: string } {
  if (intent?.archive_override && intent.evidence.user_id !== consumed) {
    return { version: intent.archive_override, correction: intent.evidence.user_id };
  }
  return { version: baseline };
}

export function publicationWriteGuard(input: DesignPublicationRequest, document: string, sources: string[], runtimeDir?: string): DesignRepairInvocationGuard {
  const root = input.projectRoot;
  const write = relative(root, document);
  const resolution = { projectRoot: root, executionRole: 'author' as const,
    protectedRoots: fs.readdirSync(root).filter(name => name !== '.git'), immutableInputPaths: sources,
    domains: [{ owner: DESIGN_PUBLICATION_AUTHOR, kind: 'artifact' as const, match: 'exact' as const, path: write, source: '本单 Story 正文' }] };
  const options = { wholeProject: true, ownedPrefixes: [write], runtimeExcluded: runtimeDir ? [runtimeDir] : [], includeFiles: [write] };
  const pre = capturePhaseInvocationSnapshot(resolution, options);
  return { resolution, options, pre };
}

function checkHandback(outcome: DesignRepairInvokeOutcome, path: string): string | undefined {
  const before = outcome.bindingSnapshot ?? outcome.preSnapshot;
  if (!before || !outcome.postSnapshot) return '缺少写作调用或实际交回的文件依据。';
  const delta = diffPhaseInvocationSnapshots(before, outcome.postSnapshot);
  if (delta.kind === 'unverifiable') return '本次写作范围不可核实。';
  const outside = delta.kind === 'changed' ? delta.changes.filter(change => change.path !== path) : [];
  if (outside.length) return '写作窗口发现本单正文以外的变化：' + outside.map(change => change.path).join('、');
  return undefined;
}

export async function deliverDesignPublication(input: DesignPublicationRequest, authorize: 'construction' | 'closeout' | 'direct', author: Author,
  runtimeDir?: string): Promise<DesignPublicationResult> {
  try {
    const root = fs.realpathSync(input.projectRoot);
    input = { ...input, projectRoot: root };
    const file = realProjectPath(root, input.requestFile, '原设计请求');
    if (!fs.existsSync(file)) return waiting(input, '本单原请求暂不可核实。', '用本单原请求路径继续。', 'human');
    const stateFile = publicationRecord(root, file);
    const lockPath = stateFile + '.lock';
    const lock = tryAcquireLock(lockPath, { run_id: 'publication-' + sha(input.requestFile).slice(0, 16) });
    if (!lock) return waiting(input, '本单已在出版交付中。', '等待本单当前持有者交回后继续。');
    try {
      const state = readPublicationState(stateFile);
      const original = readOriginal(input);
      if (!original?.prepared.intake || original.prepared.originGap) {
        return waiting(input, '本单原请求或真实用户暂不可核实。', '用本单原请求路径及准确原生用户消息继续。', 'human');
      }
      const { intent } = original;
      if (authorize === 'construction' && intent?.construction_waits_for_approval) {
        return { status: 'waiting', reason: '原用户明确要求先满足批准条件再施工。',
          unlock_condition: '待有权人明确批准本单施工后，沿原请求受理该用户消息，显式设置 construction_waits_for_approval:false，再接回原 Goal。', wait_kind: 'human' };
      }
      if (!intent || intent.publication === 'none') return { status: 'skipped', reason: '本单未指示立即归档。' };
      const mode = intent.publication;
      input.deadline = original.prepared.userDeadlineAt;
      const finish = (result: DesignPublicationResult) => {
        if (authorize === 'construction' && (result.status === 'archived' || result.status === 'local')) {
          state.construction_released = true;
          saveState(stateFile, state);
        }
        return result;
      };
      if (authorize === 'construction' && state.construction_released) return { status: 'released' };
      if (input.signal?.aborted || input.deadline && !(Date.parse(input.deadline) > Date.now())) {
        return waiting(input, '已到本请求截止或已取消。', '由原入口按本请求授权接续。', 'human');
      }
      const selection = selectBindings(input, mode, original.source);
      const { action, knowledge } = selection;
      if (!selection.ready || !action || !knowledge?.absPath || !action.document) {
        return waiting(input, selection.problem || '本单出版所需的同包动作或写作知识不可用。', '在宿主安装并启用本单提供方的写作知识与回传绑定。');
      }
      const current = designBasis(input, original);
      const featureDir = path.dirname(path.dirname(componentBlueprintPath(root, input.blueprintId)));
      const requestFile = relative(root, original.requestFile);
      const { source } = original;
      const originalPaths = [requestFile, ...original.prepared.sourceRefs.map(ref => ref.split('#', 1)[0]),
        ...source?.material_sources ?? [], ...(source?.materialization ? [source.materialization] : [])];
      const knowledgePath = relative(root, knowledge.absPath);
      const sources = [...new Set([...originalPaths, relative(root, current.blueprintPath), knowledgePath,
        ...(current.review ? [relative(root, current.review)] : [])])];
      const target = protectedDocument(input, action.document, featureDir, sources);
      const documentPath = relative(root, target);
      const currentBasis = () => {
        const effective = designBasis(input, original);
        return sha(stableStringify({ design: effective.design, acceptance: effective.acceptanceIds,
          design_sources: sources.filter(file => file !== requestFile).map(file => [file, sha(fileData(realProjectPath(root, file, 'Story 输入')))]) }));
      };
      const basis = currentBasis();
      if (mode === 'archive' && (state.pending && (state.pending.plugin !== action.ability || state.pending.payload.locator !== source?.locator)
        || state.success && (state.success.plugin !== action.ability || state.success.payload.locator !== source?.locator))) {
        return waiting(input, '本单归档目标与已记录的归档不同。', '沿新目标的真实取材与授权发起独立归档。', 'human');
      }
      let lastReadback = mode === 'archive' && state.success ? readReceipt(root, state.success) : undefined;
      if (mode === 'archive' && state.success && !lastReadback) {
        return waiting(input, '上次归档读回原件不完整。', '恢复本单已核实的远端读回回执后继续。');
      }

      const runPending = async (pending: NonNullable<PublicationState['pending']>, recoverOnly: boolean) => {
        let verified = readReceipt(root, pending);
        if (!verified) {
          const revised = readOriginal(input);
          if (!revised || revised.prepared.originGap || revised.intent?.publication !== 'archive' || revised.source?.plugin_id !== action.ability
            || revised.source.locator !== pending.payload.locator || revised.requestFile !== original.requestFile) {
            return waiting(input, '本单当前原话或目标不再授权回传。', '由真实用户确认本单目标及归档意图。', 'human');
          }
          if (input.signal?.aborted || input.deadline && Date.parse(input.deadline) <= Date.now()) {
            return waiting(input, '已到本请求截止或已取消。', '由原入口按本请求授权接续。', 'human');
          }
          const currentBinding = selectBindings(input, revised.intent.publication, revised.source);
          if (!currentBinding.ready || currentBinding.action?.absPath !== action.absPath || currentBinding.action?.document !== action.document) {
            return waiting(input, '本单回传绑定已变化。', '核实当前已启用的发布动作后继续。');
          }
          const knownRemote = lastReadback ?? remoteVersion(revised.source.remote_baseline);
          if (!recoverOnly && (documentHash(target) !== pending.payload.document.sha256 || currentBasis() !== basis || !knownRemote
            || !equal(revisedBaseline(revised.intent, knownRemote, state.applied_correction).version, pending.payload.baseline))) {
            return waiting(input, '成文或设计输入已改变。', '重读当前正式设计后继续本单归档。');
          }
          const response = await runDesignExtensionAction(root, action, { ...pending.payload, project_root: root,
            feature_dir: relative(root, featureDir), receipt_path: pending.receipt, recover_only: recoverOnly },
          { deadline: input.deadline, signal: input.signal, frameworkRoot: input.frameworkRoot });
          if (response.status !== 'success') {
            if (response.reason === 'not_written' && recoverOnly) { delete state.pending; saveState(stateFile, state); return undefined; }
            const remote = response.reason === 'version_conflict' ? remoteVersion(response.remote_version) : undefined;
            const unlock = remote
              ? `请核对当前远端版本。确需覆盖时，请将下面一行作为真实用户消息回复，再沿本单原入口受理更正。\n${overwriteConfirmation(pending.payload.locator, remote)}`
              : response.unlock_condition;
            return waiting(input, response.reason, unlock, response.reason === 'version_conflict' ? 'human' : 'external');
          }
          verified = response.receipt === pending.receipt ? readReceipt(root, pending) : undefined;
          if (!verified) return waiting(input, '宿主回执未证明本次目标、版本和正文均已读回。', '由宿主适配方按本单实际写入结果恢复脱敏读回回执。');
        }
        state.success = pending;
        lastReadback = verified;
        if (pending.correction) state.applied_correction = pending.correction;
        delete state.pending;
        saveState(stateFile, state);
        return { status: 'archived' as const, document: pending.payload.document.path, receipt: pending.receipt };
      };

      if (mode === 'archive' && state.pending) {
        const pending = state.pending;
        const same = equal(pending.payload.design, current.design) && state.draft?.basis === basis
          && pending.payload.document.path === documentPath && documentHash(target) === pending.payload.document.sha256;
        const knownRemote = lastReadback ?? remoteVersion(source?.remote_baseline) ?? pending.payload.baseline;
        const authorizedBaseline = revisedBaseline(intent, knownRemote, state.applied_correction).version;
        const carried = await runPending(pending, !same || !equal(authorizedBaseline, pending.payload.baseline));
        if (carried?.status === 'waiting') return carried;
        if (carried && same && equal(authorizedBaseline, pending.payload.baseline)) return finish(carried);
      }

      if (state.draft?.basis !== basis || state.draft.document.path !== documentPath || documentHash(target) !== state.draft.document.sha256) {
        const guard = publicationWriteGuard(input, target, [...sources, relative(root, stateFile)], runtimeDir);
        if (guard.pre.failureReason) return waiting(input, '写作前的授权文件范围不可核实。', '恢复本单材料的可读性后重试。');
        const instruction = [`你是本单独立业务 Story 写作者。唯一可写文件：${documentPath}。正式输入摘要：${basis}。`,
          `先完整读取包的业务写作指引：${knowledgePath}。使用其模板和文体。`,
          `原请求、设计及已核实材料：\n${sources.filter(file => file !== knowledgePath).map(file => '- ' + file).join('\n')}`,
          ...(current.acceptanceIds ? ['本单正式绑定的验收编号：' + current.acceptanceIds.join('、')] : []),
          '以该正式设计与原请求写清业务目标、场景条件、用户可见结果、异常、恢复、验收和必要上线约束。按引用事实保留验收编号。未核完整的信息照实说明。',
          '只交回该 Markdown 正文。不可调用外部平台、归档脚本、目标施工或其它委派，不读取凭据，不改设计、来源、配置和回执。'].join('\n\n');
        fs.mkdirSync(path.dirname(target), { recursive: true });
        const outcome = await author(instruction, guard, input.deadline);
        if (outcome.handoff) return { status: 'handoff' };
        if (!outcome.ok) return waiting(input, '本单专用写作尚未交回。', '恢复同一写作运输后继续本单交付。');
        const violation = checkHandback(outcome, documentPath);
        if (violation) return waiting(input, violation, '保全现场，由实际写入方恢复本单正文以外的越界写入。', 'human');
        const sha256 = documentHash(target);
        if (!sha256 || outcome.postSnapshot?.entries.find(entry => entry.path === documentPath)?.sha256 !== sha256 || currentBasis() !== basis) {
          return waiting(input, '正文缺失或成文期间正式输入变化。', '按当前正式设计重新完成本单写作。');
        }
        state.draft = { basis, document: { path: documentPath, sha256 } };
        saveState(stateFile, state);
      }
      const { document } = state.draft;
      if (mode === 'local') return finish({ status: 'local', document: documentPath });
      if (state.success && equal(state.success.payload.document, document)
        && (authorize === 'closeout' || state.construction_released || equal(state.success.payload.design, current.design))) {
        return finish({ status: 'archived', document: documentPath, receipt: state.success.receipt });
      }
      const previous = lastReadback ?? remoteVersion(source?.remote_baseline);
      if (!previous || !source?.locator) return waiting(input, '本单取材时的远端版本及字节摘要尚未核实。', '由本单取材或有权人提供获准覆盖的准确远端版本。', 'human');
      const authority = revisedBaseline(intent, previous, state.applied_correction);
      const payload: ArchivePayload = { locator: source.locator, blueprint_id: input.blueprintId, component_id: current.componentId,
        request_file: requestFile, design: current.design, document, baseline: authority.version };
      const receipt = relative(root, path.join(original.prepared.reportDir, 'publication-' + sha(stableStringify(payload)).slice(0, 24) + '.receipt.json'));
      state.pending = { payload, receipt, plugin: action.ability, ...(authority.correction ? { correction: authority.correction } : {}) };
      saveState(stateFile, state);
      const result = await runPending(state.pending, false);
      return result ? finish(result) : waiting(input, '回传未完成。', '恢复宿主平台，然后继续本单归档。');
    } finally { releaseLock(lockPath, lock.ownerId); }
  } catch (error) {
    return waiting(input, (error as Error).message, '核实本单原请求、设计终点和宿主绑定后继续。');
  }
}
