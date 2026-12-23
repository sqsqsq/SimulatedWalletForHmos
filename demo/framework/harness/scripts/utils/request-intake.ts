import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import { execFileSync } from 'child_process';
import { diffChangedFilesWithStatus } from './git-diff';
import { resolveDeliveryPolicy, type DeliveryFacts, type DeliveryPolicy, type DeliveryScale } from './execution-scope';
import { realProjectPath, isInsideProjectRoot } from './project-relative-path';
import { loadFrameworkConfig, featuresDirPath, relFeaturesDir } from '../../config';
import { readProjectStructure } from './project-structure';
import { featureRelativePath } from './feature-identity';

interface NativeMessage { id: string; role: string; text: string; at?: string; line: number; origin?: { store?: string; parentId?: string } }
interface NativeRead { path: string; content: string; complete: boolean; exact?: boolean }
interface NativeOrigin { store?: string; parentId?: string; partId?: string; callId?: string; callSeq?: number; resultSeq?: number }
interface NativeTool { name: string; input: unknown; output: string; line: number; resultLine?: number; error?: boolean; completed?: boolean; startedTime?: number; completionTime?: number; read?: NativeRead; readExact?(): NativeRead | undefined; origin?: NativeOrigin }
interface NativeAssociation { line: number; origin?: NativeOrigin; detail: string }
interface NativeSession { file: string; sessionId: string; cwd: string; request: NativeMessage; messages: NativeMessage[]; tools: NativeTool[]; associations?: NativeAssociation[]; userControlVerified?: boolean; gaps?: string[]; origin?: { store?: string } }
const native = require('../../../agents/shared/native-request.cjs') as {
  currentNativeSession(env?: NodeJS.ProcessEnv, projectRoot?: string): { file?: string; cwd?: string; gap?: string };
  samePath(left: string, right: string): boolean;
  toolSucceeded(tool: NativeTool): boolean;
  toolCompletedBefore(tool: NativeTool, message: NativeMessage | number): boolean;
  readNativeSession(reference: string, projectRoot: string): NativeSession;
  userControl(message: string): { exempt: boolean; session: boolean; revoke: boolean; fixed?: string; excluded: string[]; included: string[];
    transport?: 'attended' | 'unattended'; fullDiffAttribution?: boolean };
  editedPaths(tools: NativeTool[], candidates?: boolean): string[];
  toolInput(tool: NativeTool): string;
  productTarget(root: string, frameworkRoot: string, file: string, known?: boolean): boolean;
};

export interface RequestIntake {
  user_control_verified?: false;
  session_ref: string;
  session_id: string;
  user: { id: string; text: string; at?: string; line: number };
  user_messages?: Array<{ id: string; text: string; at?: string; line: number }>;
  design_intent?: AcceptedDesignIntent;
  boundary: { origin_user_id: string; explanation: string; source_line: number };
  /** Readable on old carriers. Ordinary intake no longer collects a read inventory. */
  front_door_loaded?: boolean;
  source_reads?: string[];
  control: { exempt: boolean; scope: 'request' | 'session'; fixed?: DeliveryScale; excluded: string[]; sources: string[]; full_diff_attribution?: boolean;
    transport?: { mode: 'attended' | 'unattended'; source: string } };
  facts: DeliveryFacts;
  policy: DeliveryPolicy;
  baseline: { base?: string; head: 'WORKTREE'; source: 'captured' | 'reflog' | 'unknown'; detail: string; initial_dirty: string[] | 'unknown'; preimages?: Record<string, { content: string; source_line: number }>; initially_absent?: string[]; dirty_digests?: Record<string, string | null>; dirty_digests_at?: 'prepare' };
  explicit_targets?: string[];
  targets: string[];
  attribution_unknown: string[];
  attribution_disclosures?: Array<{ path: string; reason: string }>;
  source_results?: Array<{ detail: string; paths: string[] }>;
  content_fingerprint: string;
  gaps: string[];
}

export interface DesignIntentProposal {
  user_id: string;
  session_ref?: string;
  source?: { plugin_id?: string; locator: string };
  publication: 'unspecified' | 'none' | 'local' | 'archive';
  review_required?: true;
  archive_locator?: string;
  archive_override?: { revision: string; sha256: string };
  design_only?: true;
  source_only?: true;
  construction_waits_for_approval?: boolean;
}

export interface AcceptedDesignIntent extends Omit<DesignIntentProposal, 'user_id' | 'session_ref' | 'source' | 'archive_locator' | 'construction_waits_for_approval'> {
  blueprint_id: string;
  source?: { plugin_id: string; locator: string };
  construction_waits_for_approval?: true;
  evidence: { session_ref: string; user_id: string; quote: string };
  archive_evidence?: AcceptedDesignIntent['evidence'];
  review_evidence?: AcceptedDesignIntent['evidence'];
}

const designPluginId = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const nonblank = (value: unknown): value is string => typeof value === 'string' && !!value.trim();

export function parseDesignIntent(value: unknown): DesignIntentProposal | undefined {
  if (value === undefined) return undefined;
  const input = (typeof value === 'string' ? JSON.parse(value) : value) as DesignIntentProposal;
  if (!input || typeof input !== 'object' || !nonblank(input.user_id) || /[#\r\n\0]/.test(input.user_id)
    || input.session_ref !== undefined && (!nonblank(input.session_ref) || !input.session_ref.includes('#'))
    || !['unspecified', 'none', 'local', 'archive'].includes(input.publication)
    || (input.publication === 'archive' ? !nonblank(input.archive_locator) : input.archive_locator !== undefined)
    || input.archive_override !== undefined && (input.publication !== 'archive' || !input.archive_override
      || !nonblank(input.archive_override.revision) || /[\r\n\0]/.test(input.archive_override.revision)
      || typeof input.archive_override.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(input.archive_override.sha256))
    || input.source !== undefined && (!input.source || !nonblank(input.source.locator) || input.source.locator !== input.source.locator.trim()
      || /[\r\n\0]/.test(input.source.locator) || input.source.plugin_id !== undefined && (!nonblank(input.source.plugin_id) || !designPluginId.test(input.source.plugin_id)))
    || input.design_only !== undefined && input.design_only !== true
    || input.review_required !== undefined && input.review_required !== true
    || input.source_only !== undefined && (input.source_only !== true || input.publication !== 'unspecified' || input.design_only || input.construction_waits_for_approval || input.review_required)
    || input.construction_waits_for_approval !== undefined && typeof input.construction_waits_for_approval !== 'boolean') {
    throw new Error('--design-intent 需要原生 user_id、publication 及本单的合法来源指认。');
  }
  return input;
}

const designQuoteEnds: Record<string, string> = { '“': '”', '‘': '’', '「': '」', '『': '』', '«': '»', '＂': '＂', '"': '"', "'": "'" };
const designQuotedSpans = /(?<backticks>`+)[\s\S]*?\k<backticks>|“[^”]*(?:”|$)|‘[^’]*(?:’|$)|「[^」]*(?:」|$)|『[^』]*(?:』|$)|«[^»]*(?:»|$)|＂[^＂]*(?:＂|$)|"(?:\\.|[^"\\\r\n])*(?:"|$)|(?<![A-Za-z])'(?:\\.|[^'\\\r\n])*(?:'|$)/gmu;
// For locator evidence, a longer run inside a code span cannot close the span.
const designLocatorQuotedSpans = new RegExp(
  /(?<!`)(`+)(?!`)[\s\S]*?(?<!`)\1(?!`)|/.source + designQuotedSpans.source, designQuotedSpans.flags);

function authoredMarkdownProse(text: string): string {
  return text.replace(/^ {0,3}(`{3,}|~{3,})[^\r\n]*(?:\r?\n|$)[\s\S]*?(?:^ {0,3}\1[`~]*[ \t]*$|(?![\s\S]))/gm, '\n')
    .replace(/^[\x20\t]*(?:>|&gt;).*|^(?: {4}|\t).*/gm, '\n');
}

export function unquotedDesignText(text: string, locator?: string): string {
  const prose = authoredMarkdownProse(text);
  if (locator === undefined) return prose.replace(designQuotedSpans, '\n');
  return prose.replace(designLocatorQuotedSpans, (span: string, backticks?: string) => {
    const open = backticks ?? span[0];
    const close = backticks ?? designQuoteEnds[open];
    return close && span === `${open}${locator}${close}` ? span : '\n';
  });
}

function hasExactDesignToken(text: string, token: string): boolean {
  const escaped = token.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`(?<![A-Za-z0-9_-])(?<![A-Za-z0-9_-]\\.)${escaped}(?![A-Za-z0-9_-]|\\.[A-Za-z0-9_-])`, 'u').test(text);
}

export function designIntentHasUnquotedToken(text: string, token: string): boolean {
  return hasExactDesignToken(unquotedDesignText(text), token);
}

export function designIntentHasToken(text: string, locator: string): boolean {
  return hasExactDesignToken(unquotedDesignText(text, locator), locator);
}

function designIntentUser(session: NativeSession, origin: NativeMessage, userId: string): NativeMessage | undefined {
  if (session.userControlVerified === false || session.gaps?.some(gap => gap.includes('history_base'))) return undefined;
  const matches = session.messages.filter(message => message.role === 'user' && message.id === userId && message.line >= origin.line);
  return matches.length === 1 ? matches[0] : undefined;
}

function validateDesignIntentQuote(proposal: DesignIntentProposal, quote: string, locator?: string, blueprintId?: string): void {
  if (locator && !designIntentHasToken(quote, locator)) {
    throw new Error('已核用户原话未在正文逐字写出同一单号，无法指向本单。请沿原请求在真实用户正文中直接写出单号，或用成对的行内引号或反引号只包住单号。');
  }
  if (!locator && blueprintId && !designIntentHasUnquotedToken(quote, blueprintId)) {
    throw new Error('已核用户原话未逐字、未引用地指向本单。请沿原请求使用在正文直接写出同一蓝图 ID 的真实用户消息。');
  }
  const prose = unquotedDesignText(quote);
  if (proposal.publication === 'archive' && (!/归档|送审/.test(prose) || withdrawsArchive(prose))) {
    throw new Error('归档指认缺少未引用的用户原话“归档”或“送审”。');
  }
  if (proposal.archive_override) {
    const approval = /(?:同意|确认|授权)[^。！？!?；;]*覆盖|覆盖[^。！？!?；;]*(?:同意|确认|授权)/.test(prose);
    const refusal = /(?:不(?:再|予)?\s*(?:同意|确认|授权)|拒绝|不要|不得|禁止|未经同意)[^。！？!?；;]*覆盖|覆盖[^。！？!?；;]*(?:不同意|拒绝)/.test(prose);
    if (!approval || refusal || !hasExactDesignToken(quote, proposal.archive_override.revision)
      || !hasExactDesignToken(quote, proposal.archive_override.sha256)) {
      throw new Error('覆盖冲突须在真实用户原话核对明确同意、远端版本和摘要。');
    }
  }
}

function withdrawsArchive(text: string): boolean {
  return /(?:不(?:再|用|必|需要|要)?|无需|撤回|取消|禁止|拒绝|停止)\s*(?:本单|本次|此次|继续|重新|再|进行|执行|对外|远端|平台)?\s*(?:归档|送审|上传|回传)|(?:归档|送审|上传|回传)[^。！？!?；;]{0,8}(?:取消|撤回)/u.test(text);
}

function requestsStoryReview(text: string): boolean {
  const prose = unquotedDesignText(text);
  return /(?:独审|独立(?:审稿|审读|审阅|检视|评审|复核|审查)|independent (?:review|reader))/iu.test(prose)
    && !/(?:无需|不用|不需要|不必|取消|撤回|不要)\s*(?:本单)?\s*(?:独审|独立(?:审稿|审读|审阅|检视|评审|复核|审查))/u.test(prose);
}

function declinesStory(text: string): boolean {
  const prose = unquotedDesignText(text);
  return /(?:不(?:再|用|必|需要|要)?|无需|别|取消|撤回|拒绝)\s*(?:本单|本次|此次|额外)?\s*(?:生成|交付|输出|编写|撰写|写|产出|做|制作|形成)?\s*(?:本地|业务)?\s*(?:Story|story|文稿|稿件|文档|文案|稿)|(?:Story|story|业务稿|文稿|稿件)[^。！？!?；;]{0,6}(?:不要|不用|不需要|取消|免交)/u.test(prose);
}

function designIntentMessage(root: string, originSession: NativeSession, origin: NativeMessage, userId: string, reference?: string) {
  const session = reference ? native.readNativeSession(reference, root) : originSession;
  const sameSession = session.sessionId === originSession.sessionId && native.samePath(session.file, originSession.file);
  const user = designIntentUser(session, sameSession ? origin : session.request, userId);
  if (!user || reference && session.request.id !== user.id
    || !sameSession && !(Date.parse(user.at ?? '') > Date.parse(origin.at ?? ''))) {
    throw new Error('未核到本次原请求的真实用户消息指认。');
  }
  return { session, user, reference: `${session.file}#${user.id}` };
}

function readAcceptedDesignIntent(root: string, session: NativeSession, origin: NativeMessage, accepted: AcceptedDesignIntent): AcceptedDesignIntent {
  if (session.userControlVerified === false || !nonblank(accepted.blueprint_id) || !accepted.evidence
    || accepted.source && (!nonblank(accepted.source.plugin_id) || !designPluginId.test(accepted.source.plugin_id))) {
    throw new Error('本单已受理意图缺少可核原生用户证据。');
  }
  const proposal = parseDesignIntent({ ...accepted, user_id: accepted.evidence.user_id, session_ref: accepted.evidence.session_ref,
    ...(accepted.publication === 'archive' ? { archive_locator: accepted.source?.locator } : {}) })!;
  const evidence = designIntentMessage(root, session, origin, proposal.user_id, proposal.session_ref);
  if (evidence.reference !== accepted.evidence.session_ref || evidence.user.text !== accepted.evidence.quote) {
    throw new Error('本单已受理意图的原生用户证据与原话不一致。');
  }
  const correction = evidence.reference !== `${session.file}#${origin.id}`;
  if (accepted.review_required) {
    const review = accepted.review_evidence ?? accepted.evidence;
    const verified = designIntentMessage(root, session, origin, review.user_id, review.session_ref);
    if (verified.reference !== review.session_ref || verified.user.text !== review.quote || !requestsStoryReview(review.quote)) {
      throw new Error('本单独审要求缺少明确真实用户原话。');
    }
  }
  const archive = accepted.archive_evidence;
  if (archive) {
    if (accepted.publication !== 'archive') throw new Error('非归档意图不得保留外写授权。');
    const prior = designIntentMessage(root, session, origin, archive.user_id, archive.session_ref);
    if (prior.reference !== archive.session_ref || prior.user.text !== archive.quote || withdrawsArchive(unquotedDesignText(evidence.user.text))) {
      throw new Error('本单归档授权已经变化或不可核实。');
    }
    validateDesignIntentQuote(proposal, archive.quote, accepted.source?.locator);
    validateDesignIntentQuote({ ...proposal, publication: 'unspecified', archive_locator: undefined, archive_override: undefined }, evidence.user.text, accepted.source?.locator, correction ? accepted.blueprint_id : undefined);
  } else validateDesignIntentQuote(proposal, evidence.user.text, accepted.source?.locator, correction ? accepted.blueprint_id : undefined);
  return accepted;
}

/** Only the independent request entry calls this. The proposal supplies an interpretation, never the evidence. */
export function acceptDesignIntent(input: { projectRoot: string; blueprintId: string; intake: RequestIntake; proposal: DesignIntentProposal;
  hasPreparedOriginal?: boolean; resolveSource: (quote: string) => AcceptedDesignIntent['source']; }): AcceptedDesignIntent {
  const { projectRoot, blueprintId, intake, proposal } = input;
  const session = native.readNativeSession(intake.session_ref, projectRoot);
  const prior = intake.design_intent;
  if (prior && prior.blueprint_id !== blueprintId) throw new Error('设计意图已经受理到其它蓝图，须回到原请求。');
  const evidence = designIntentMessage(projectRoot, session, session.request, proposal.user_id, proposal.session_ref);
  const { user } = evidence;
  const proposedPublication = proposal.publication === 'none' && !declinesStory(user.text) ? 'unspecified' : proposal.publication;
  if (proposal.review_required && !prior?.review_required && !requestsStoryReview(user.text)) throw new Error('本单独审要求缺少明确真实用户原话。');
  const retainedArchive = prior?.publication === 'archive' && !withdrawsArchive(unquotedDesignText(user.text))
    && !/归档|送审/.test(unquotedDesignText(user.text)) && !proposal.source_only && !proposal.archive_override
    && (proposedPublication === 'unspecified' || proposedPublication === 'archive');
  const validation = retainedArchive ? { ...proposal, publication: 'unspecified' as const, archive_override: undefined, archive_locator: undefined } : proposal;
  if (!prior && evidence.reference !== intake.session_ref) {
    if (!input.hasPreparedOriginal || user.id !== evidence.session.messages.filter(message => message.role === 'user').at(-1)?.id) {
      throw new Error('未核到本次原请求的真实用户消息指认。');
    }
    validateDesignIntentQuote(validation, user.text, proposal.source?.locator, blueprintId);
  }
  if (prior && prior.evidence.session_ref !== evidence.reference) {
    const old = designIntentMessage(projectRoot, session, session.request, prior.evidence.user_id, prior.evidence.session_ref);
    const after = native.samePath(evidence.session.file, old.session.file) ? user.line > old.user.line
      : Date.parse(user.at ?? '') > Date.parse(old.user.at ?? '');
    if (!after || user.id !== evidence.session.messages.filter(message => message.role === 'user').at(-1)?.id) {
      throw new Error('设计意图更正须指向原请求之后最新的真实用户消息。');
    }
    validateDesignIntentQuote(validation, user.text, prior.source?.locator, blueprintId);
  }
  validateDesignIntentQuote(validation, user.text, proposal.source?.locator ?? prior?.source?.locator);
  const source = input.resolveSource(user.text);
  if (retainedArchive && (source?.locator !== prior.source?.locator || source?.plugin_id !== prior.source?.plugin_id)) {
    throw new Error('原归档授权不能用于其他单据。');
  }
  if (proposal.publication === 'archive' && proposal.archive_locator !== source?.locator) throw new Error('归档指认与本请求选用的单号不一致。');
  if (proposal.archive_override && (!prior?.source || prior.source.locator !== source?.locator || prior.source.plugin_id !== source.plugin_id
    || prior.evidence.session_ref === evidence.reference && !prior.archive_override)) throw new Error('覆盖确认须沿已受理的同一外部单提交较新的真实用户原话。');
  validateDesignIntentQuote(validation, user.text, source?.locator);
  if (proposal.source_only && !source) throw new Error('仅取材须明确指认外部单。');
  const publication = retainedArchive ? 'archive' : proposedPublication === 'unspecified' && !proposal.source_only
    && prior && prior.publication !== 'archive' ? prior.publication : proposedPublication;
  const accepted: AcceptedDesignIntent = { blueprint_id: blueprintId, publication,
    ...(source ? { source } : {}), ...(!proposal.source_only && (proposal.design_only ?? prior?.design_only) ? { design_only: true } : {}),
    ...(proposal.source_only ? { source_only: true } : {}),
    ...(!proposal.source_only && (proposal.review_required || prior?.review_required) ? { review_required: true,
      ...(prior?.review_required && (prior.review_evidence || prior.evidence.session_ref !== evidence.reference)
        ? { review_evidence: prior.review_evidence ?? prior.evidence } : {}) } : {}),
    ...(retainedArchive ? { archive_evidence: prior.archive_evidence ?? prior.evidence, ...(prior.archive_override ? { archive_override: prior.archive_override } : {}) }
      : proposal.archive_override ? { archive_override: proposal.archive_override } : {}),
    ...(!proposal.source_only && (proposal.construction_waits_for_approval ?? prior?.construction_waits_for_approval) ? { construction_waits_for_approval: true } : {}),
    evidence: { session_ref: evidence.reference, user_id: user.id, quote: user.text } };
  if (prior?.evidence.session_ref === evidence.reference && JSON.stringify(prior) !== JSON.stringify(accepted)) {
    throw new Error('该原生用户消息已经受理，请用新的同单原话更正。');
  }
  return accepted;
}
const scales: Record<string, DeliveryScale> = { 特别简单: 'trivial', 小型: 'small', 中型: 'medium', 复杂: 'complex' };
export function nativeFixedScale(value?: string): DeliveryScale | undefined { return value ? scales[value] : undefined; }
const labels: Record<keyof DeliveryFacts, string> = { design_tradeoff: 'Q1', unclosed_impact: 'Q2', irreversible_data: 'Q3', dependent_results: '依赖结果', cross_component: '跨部件', expectations_clear: '预期明确', unique_approach: '做法唯一' };
function git(root: string, args: string[]): string { return execFileSync('git', args, { windowsHide: true, cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim(); }
function nativePath(root: string, file: string): string {
  return realProjectPath(root, path.relative(root, path.resolve(root, file)).replace(/\\/g, '/'), 'native source');
}

function toolLocation(tool: NativeTool): string {
  const start = tool.origin?.callSeq !== undefined ? `seq=${tool.origin.callSeq}` : tool.origin?.partId ? `part=${tool.origin.partId}` : `行 ${tool.line}`;
  const end = tool.origin?.resultSeq !== undefined ? `，结果 seq=${tool.origin.resultSeq}` : tool.resultLine ? `，结果行 ${tool.resultLine}` : '';
  return `${tool.name} ${start}${tool.origin?.callId ? ` ID=${tool.origin.callId}` : ''}${end}`;
}

/** A caller that asks about many files reads the structure once and passes it in. */
export function isProductTarget(root: string, frameworkRoot: string, file: string, explicit: string[] = [],
  structure = readProjectStructure(root, { frameworkRoot })): boolean {
  const abs = realProjectPath(root, file, 'product target');
  const rel = path.relative(root, abs).replace(/\\/g, '/');
  if (isInsideProjectRoot(frameworkRoot, abs) || isInsideProjectRoot(path.join(root, '.git'), abs)
    || isInsideProjectRoot(featuresDirPath(root), abs) || /^(?:\.cursor|\.codex|\.claude|\.cac|\.opencode)\//.test(rel)) return false;
  if (/^doc\/(?:reports|runs)\//.test(rel)) return false;
  return native.productTarget(root, frameworkRoot, file, explicit.includes(rel) || structure.holds(rel));
}

/** Reconstruct only from this worktree's complete raw HEAD reflog. */
export function requestStartFromReflog(root: string, at: string): string | undefined {
  const second = Math.floor(Date.parse(at) / 1000);
  if (!Number.isFinite(second)) return;
  try {
    const file = git(root, ['rev-parse', '--git-path', 'logs/HEAD']);
    const rows = fs.readFileSync(path.resolve(root, file), 'utf8').trim().split('\n').map(line => {
      const match = /^([a-f0-9]{40}) ([a-f0-9]{40}) .+ <[^<>]*> (\d+) [+-]\d{4}(?:\t.*)?$/.exec(line.replace(/\r$/, ''));
      return match ? { old: match[1], head: match[2], at: Number(match[3]) } : undefined;
    });
    if (!rows.length || rows.some(row => !row)) return;
    const valid = rows as Array<{ old: string; head: string; at: number }>;
    const before = valid.filter(row => row.at <= second);
    if (!before.length || valid.some(row => row.at === second)) return;
    const chosen = before.at(-1)!;
    const tail = valid.slice(valid.indexOf(chosen));
    if (tail.some((row, i) => i > 0 && (row.old !== tail[i - 1].head || row.at < tail[i - 1].at))
      || tail.at(-1)!.head !== git(root, ['rev-parse', 'HEAD'])) return;
    return git(root, ['rev-parse', '--verify', `${chosen.head}^{commit}`]);
  } catch { return; }
}

const referencePattern = /(?:[A-Za-z]:[\\/]|\.{1,2}[\\/]|\/)?[\p{L}\p{N}_@.\-/\\]+\.[a-zA-Z0-9]+/gu;

function references(text: string): string[] {
  return [...new Set([
    ...[...text.matchAll(/`([^`\r\n]+\.[\p{L}\p{N}]+)`/gu)].map(match => match[1]),
    ...[...text.matchAll(referencePattern)].map(match => match[0]),
  ])];
}

function projectReferences(root: string, text: string): string[] {
  return [...new Set(references(text).flatMap(file => {
    try { return [path.relative(root, nativePath(root, file)).replace(/\\/g, '/')]; } catch { return []; }
  }))];
}

function readableReferences(root: string, text: string): string[] {
  return projectReferences(root, text).filter(file => {
    try {
      const absolute = nativePath(root, file);
      fs.accessSync(absolute, fs.constants.R_OK);
      return fs.statSync(absolute).isFile();
    } catch { return false; }
  });
}

/** Only an actual user reference that disambiguates this request can extend it. */
function refersToRequest(message: NativeMessage, origin: NativeMessage, earlier: NativeMessage[], root: string, targets: string[]): boolean {
  if (!/(?:纠正|更正|继续|刚才|原请求|原任务|原验收|仍然|仍未|还是|接着|补跑|补验|恢复|correction|continue|still)/i.test(message.text)
    || /(?:另外|另一个|新请求|新任务|separate request|new task)/i.test(message.text)) return false;
  if (message.text.includes(origin.id) && !/(?:引用|举例|example|quote)/i.test(message.text)) return true;
  const candidates = new Set([...projectReferences(root, origin.text), ...targets]);
  if (projectReferences(root, message.text).some(file => candidates.has(file)
    && !earlier.some(other => other.id !== origin.id && projectReferences(root, other.text).includes(file)))) return true;
  const text = origin.text + ' ' + targets.join(' ');
  const businessPhrases = message.text.replace(/刚才|原请求|原任务|原验收|继续|纠正|更正|还是|仍然|还是|还有/g, ' ')
    .match(/[\p{Script=Han}]{4,}|\bAC-\d+\b/gu) ?? [];
  return businessPhrases.some(phrase => {
    const anchors = phrase.startsWith('AC-') ? [phrase] : Array.from({ length: phrase.length - 3 }, (_, index) => phrase.slice(index, index + 4));
    return anchors.some(anchor => text.includes(anchor)
      && !earlier.some(other => other.id !== origin.id && other.text.includes(anchor)));
  });
}

function compareFullAttribution(root: string, frameworkRoot: string, origin: NativeMessage, tools: NativeTool[], targets: string[]) {
  const permittedGit = (tool: NativeTool, command: RegExp) => {
    const input = tool.input as { cwd?: string; workdir?: string };
    return native.toolSucceeded(tool) && native.samePath(input?.cwd ?? input?.workdir ?? root, root) && command.test(native.toolInput(tool).trim());
  };
  const capture = tools.find(tool => permittedGit(tool, /^git rev-parse (?:--verify )?HEAD$/) && /^[\da-f]{40}$/i.test(tool.output.trim()));
  const status = tools.find(tool => permittedGit(tool, /^git status(?:\s+(?:--porcelain(?:=v1)?|--short|-s|--untracked-files=all|-uall))+$/));
  const base = capture?.output.trim() ?? (origin.at ? requestStartFromReflog(root, origin.at) : undefined);
  if (!base || !status) return { unresolved: [], gaps: ['完整 diff 归属缺少可信的开工提交、状态或作者原件'] };
  const diff = diffChangedFilesWithStatus({ projectRoot: root, baseRef: base });
  if (!diff.executed) return { unresolved: [], gaps: [`完整 diff 归属缺少可核比较范围：${diff.error}`] };
  const disclosures: NonNullable<RequestIntake['attribution_disclosures']> = [];
  const structure = readProjectStructure(root, { frameworkRoot });
  const unresolved = diff.entries.filter(entry => {
    const file = entry.path;
    try {
      if (!isProductTarget(root, frameworkRoot, file, targets, structure)) return false;
      const writes = tools.filter(tool => native.editedPaths([tool], true).some(candidate => {
        try { return nativePath(root, candidate) === nativePath(root, file); } catch { return false; }
      }));
      const write = writes.at(-1);
      if (!write || !native.toolSucceeded(write) || !native.toolCompletedBefore(status, write.line)
        || capture && !native.toolCompletedBefore(capture, write.line) || entry.oldPath) return true;
      const openingStatus = status.output.split(/\r?\n/).filter(Boolean);
      if (openingStatus.some(row => row.slice(3).replace(/\\/g, '/').includes(file))) return true;
      const input = write.input as { content?: string };
      if (!/^write$/i.test(write.name) || typeof input?.content !== 'string'
        || !fs.readFileSync(nativePath(root, file)).equals(Buffer.from(input.content))) return true;
      disclosures.push({ path: file, reason: `开工比较 ${base}，${toolLocation(write)} 成功写入的字节与现文件一致` });
      return false;
    } catch { return true; }
  }).map(entry => entry.path);
  return { unresolved, disclosures, gaps: unresolved.length ? [`完整 diff 归属缺少可信的开工状态与作者原件：${unresolved.join('、')}`] : [] };
}

export function resolveRequestSessionReference(requested?: string, projectRoot?: string): { sessionRef?: string; gap?: string } {
  if (requested) return { sessionRef: requested };
  const located = native.currentNativeSession(process.env, projectRoot);
  if (located.file && located.cwd && projectRoot) {
    if (!native.samePath(located.cwd, projectRoot)) return { gap: '当前精确原生线程不属于本项目目录或目录无法核实；仅可核本次显式局部目标' };
  }
  return located.file ? { sessionRef: located.file } : { gap: located.gap };
}

/** Only the publication status reader uses this scope. It has no effect on request acceptance or execution. */
export interface PublicationReviewReadScope {
  omittedRelated: boolean;
  sourceGaps: string[];
}

export function readRequestIntake(options: { projectRoot: string; frameworkRoot: string; sessionRef?: string; explicitTargets?: string[]; previous?: RequestIntake;
  relatedUserAllowed?: (session: { id: string; file: string }, user: { id: string; text: string }) => boolean;
  publicationReviewScope?: PublicationReviewReadScope }): RequestIntake {
  const root = fs.realpathSync(options.projectRoot);
  if (options.publicationReviewScope && (!options.previous?.session_ref || !options.previous.user)) throw new Error('本单尚无可核的已受理原生用户定位。');
  const location = resolveRequestSessionReference(options.sessionRef ?? options.previous?.session_ref, root);
  if (!location.sessionRef) throw new Error(location.gap);
  const session = native.readNativeSession(location.sessionRef, root);
  const allUsers = session.messages.filter(message => message.role === 'user');
  const selected = session.request;
  const priorUsers = allUsers.filter(user => user.line < selected.line);
  const previousReferences = location.sessionRef.includes('#') ? [] : priorUsers.filter(user => refersToRequest(selected, user, priorUsers, root, []));
  const origin = previousReferences.length === 1 ? previousReferences[0] : selected;
  if (options.previous && (options.previous.session_id !== session.sessionId || options.previous.user.id !== origin.id || options.previous.user.text !== origin.text)) {
    throw new Error('原request不属于本次定位的真实用户请求');
  }
  const explicit = [...new Set((options.explicitTargets ?? options.previous?.explicit_targets ?? []).map(file =>
    path.relative(root, realProjectPath(root, file, 'target')).replace(/\\/g, '/')))].sort();
  const relatedUsers = new Set([origin.id]);
  const acceptedUserIds = new Set<string>();
  const acceptedIntentIds = new Set<string>();
  if (options.publicationReviewScope) {
    const previous = options.previous!;
    for (const message of [previous.user, ...previous.user_messages ?? []]) {
      const actual = allUsers.filter(user => user.id === message.id);
      if (actual.length !== 1 || actual[0].line < origin.line || actual[0].text !== message.text) {
        throw new Error('本单已受理的原生用户原件缺失或内容不一致。');
      }
      acceptedUserIds.add(message.id);
    }
    for (const evidence of [previous.design_intent?.evidence, previous.design_intent?.archive_evidence, previous.design_intent?.review_evidence]) {
      if (!evidence || evidence.session_ref !== `${session.file}#${evidence.user_id}`) continue;
      const actual = allUsers.filter(user => user.id === evidence.user_id);
      if (actual.length !== 1 || actual[0].text !== evidence.quote) throw new Error('本单已受理意图依据的原生用户原件不可核。');
      acceptedIntentIds.add(evidence.user_id);
    }
  }
  for (const user of allUsers) {
    if (user.line <= origin.line) continue;
    const related = refersToRequest(user, origin, allUsers.filter(other => other.line < user.line && !relatedUsers.has(other.id)), root, explicit);
    const goalAllowed = (related || acceptedUserIds.has(user.id)) && (!options.relatedUserAllowed || options.relatedUserAllowed({ id: session.sessionId, file: session.file }, user));
    if (!options.publicationReviewScope) {
      if (goalAllowed) relatedUsers.add(user.id);
      continue;
    }
    if (goalAllowed && (acceptedUserIds.has(user.id) || related && acceptedIntentIds.has(user.id))) relatedUsers.add(user.id);
    else if (related && !acceptedIntentIds.has(user.id)) options.publicationReviewScope.omittedRelated = true;
  }
  const belongs = (record: NativeMessage | NativeTool | NativeAssociation): boolean => relatedUsers.has(record.origin?.store === 'opencode'
    ? record.origin.parentId ?? ('id' in record ? record.id : '') : allUsers.filter(user => user.line <= record.line).at(-1)?.id ?? '');
  const messages = session.messages.filter(message => message.line >= origin.line && belongs(message));
  const tools = session.tools.filter(tool => tool.line >= origin.line && belongs(tool));
  const facts = {} as DeliveryFacts;
  const factKeys = Object.keys(labels) as Array<keyof DeliveryFacts>;
  for (const key of factKeys) facts[key] = { value: 'unknown', reason: `${labels[key]}尚无带来源的调研判断`, sources: [] };
  const factLabel = new RegExp(`(${Object.values(labels).join('|')})\\s*[=:：]\\s*(是|否|未知|true|false|unknown)`, 'gi');
  for (const message of messages.filter(message => message.role === 'assistant')) {
    const matches = [...message.text.matchAll(factLabel)];
    if (!matches.length) continue;
    // A cited path in a judgment belongs to that judgment. A shared basis before
    // the labels or introduced explicitly after them can support the other labels.
    const last = matches.at(-1)!;
    const lastEnd = last.index! + last[0].length;
    const sharedStart = /[。；;\n]\s*[*_]*\s*(?:判(?:断|档)依据|共同依据|依据|来源)(?:[（(][^）)]*[）)])?\s*[:：]?/.exec(message.text.slice(lastEnd));
    const common = message.text.slice(0, matches[0].index) + (sharedStart ? message.text.slice(lastEnd + sharedStart.index) : '');
    const sharedSources = sharedStart ? readableReferences(root, common) : [];
    for (const [index, match] of matches.entries()) {
      const key = factKeys.find(id => labels[id].toLowerCase() === match[1].toLowerCase())!;
      const end = matches[index + 1]?.index ?? (sharedStart ? lastEnd + sharedStart.index : message.text.length);
      const line = message.text.slice(match.index, end);
      const cited = references(line);
      let sources = readableReferences(root, line);
      if (!cited.length) sources = readableReferences(root, references(common).length ? common : message.text);
      else if (!sources.length && cited.every(ref => sharedSources.some(file => path.posix.basename(file) === ref))) {
        sources = sharedSources.filter(file => cited.includes(path.posix.basename(file)));
      }
      const raw = match[2].toLowerCase();
      const value = !sources.length || raw === '未知' || raw === 'unknown' ? 'unknown' : raw === '是' || raw === 'true';
      const previous = facts[key];
      if (previous.value !== 'unknown' && previous.value !== value && value !== 'unknown'
        && !sources.some(file => !previous.sources.includes(file)) && !/(?:纠正|更正|原(?:判断|事实).{0,8}(?:错误|有误))/.test(message.text)) continue;
      facts[key] = { value, reason: line.trim(), sources };
    }
  }
  const boundary = { origin_user_id: origin.id, explanation: '已定位原始真实用户请求及其明确指向的补充', source_line: origin.line };
  let control: RequestIntake['control'] = { exempt: false, scope: 'request', excluded: [], sources: [] };
  for (const message of allUsers.filter(message => session.userControlVerified !== false
    && (!options.relatedUserAllowed && !options.publicationReviewScope || message.line <= origin.line || relatedUsers.has(message.id)))) {
    const change = native.userControl(message.text);
    const current = relatedUsers.has(message.id);
    if (current && change.transport) control.transport = { mode: change.transport, source: `${session.file}#${message.id}` };
    if (current && change.fullDiffAttribution !== undefined) control.full_diff_attribution = change.fullDiffAttribution;
    if (change.revoke && (current || control.scope === 'session')) control = { ...control, exempt: false, sources: [...control.sources, `${session.file}#${message.id}`] };
    if (change.exempt && (change.session || current)) control = { ...control, exempt: true, scope: change.session ? 'session' : 'request', sources: [...control.sources, `${session.file}#${message.id}`] };
    if (current && (change.fixed || change.excluded.length)) control = { ...control, ...(change.fixed ? { fixed: scales[change.fixed] } : {}), excluded: [...new Set([...control.excluded, ...change.excluded])], sources: [...control.sources, `${session.file}#${message.id}`] };
    if (current && change.included.length) control = { ...control, excluded: control.excluded.filter(family => !change.included.includes(family)), sources: [...control.sources, `${session.file}#${message.id}`] };
  }
  const legacyBaseline = options.previous?.baseline;
  const baseline: RequestIntake['baseline'] = {
    head: 'WORKTREE', source: legacyBaseline?.source ?? 'unknown',
    ...(legacyBaseline?.base ? { base: legacyBaseline.base } : {}),
    detail: '内容影响另用当前 HEAD 比较；保留原请求已记录的身份', initial_dirty: 'unknown',
  };
  const userWritePaths = requestWritePaths(root, allUsers.filter(user => relatedUsers.has(user.id)));
  const writeExclusions = [...userWritePaths].filter(([, write]) => write === 'excluded').map(([file]) => file);
  const comparable = (file: string) => process.platform === 'win32' ? file.toLowerCase() : file;
  const structure = readProjectStructure(root, { frameworkRoot: options.frameworkRoot });
  const targets = [...new Set([...explicit, ...projectReferences(root, origin.text).filter(file => {
    const value = comparable(file);
    if (writeExclusions.some(excluded => value === comparable(excluded) || value.startsWith(comparable(excluded) + '/'))) return false;
    try { return isProductTarget(root, options.frameworkRoot, file, [], structure) && fs.statSync(nativePath(root, file)).isFile(); } catch { return false; }
  })])].sort();
  const rejectedAssociations = (session.associations ?? []).filter(record => record.line >= origin.line && belongs(record));
  const source_results = [
    ...tools.filter(tool => !native.toolSucceeded(tool)).map(tool => ({
      detail: `${toolLocation(tool)} ${tool.error ? '执行失败' : '工具结果尚未配对'}`,
      paths: [...new Set([...projectReferences(root, native.toolInput(tool)), ...native.editedPaths([tool], true).flatMap(file => projectReferences(root, file))])],
    })),
    ...rejectedAssociations.map(record => ({ detail: record.detail, paths: [] })),
    ...(session.gaps ?? []).map(detail => ({ detail, paths: [] })),
  ];
  const { unresolved: attribution_unknown, disclosures, gaps } = control.full_diff_attribution
    ? compareFullAttribution(root, options.frameworkRoot, origin, tools, targets) : { unresolved: [], disclosures: undefined, gaps: [] };
  const accepted = options.previous?.design_intent;
  const designIntent = accepted && readAcceptedDesignIntent(root, session, origin, accepted);
  return { session_ref: `${session.file}#${origin.id}`, session_id: session.sessionId,
    ...(session.userControlVerified === false ? { user_control_verified: false as const } : {}),
    user: { id: origin.id, text: origin.text, at: origin.at, line: origin.line },
    user_messages: allUsers.filter(message => relatedUsers.has(message.id)).map(message => ({ id: message.id, text: message.text, at: message.at, line: message.line })), boundary,
    ...(designIntent ? { design_intent: designIntent } : {}),
    control, facts, policy: resolveDeliveryPolicy(facts, control.fixed), baseline, explicit_targets: explicit, targets, attribution_unknown,
    ...(disclosures?.length ? { attribution_disclosures: disclosures } : {}),
    ...(source_results.length ? { source_results } : {}), content_fingerprint: requestTargetFingerprint(root, targets), gaps };
}

export function requestTargetFingerprint(root: string, targets: readonly string[]): string {
  return crypto.createHash('sha256').update(JSON.stringify([...new Set(targets)].sort().map(file => {
    const absolute = nativePath(root, file);
    return [file, fs.existsSync(absolute) && fs.statSync(absolute).isFile()
      ? crypto.createHash('sha256').update(fs.readFileSync(absolute)).digest('hex') : null];
  }))).digest('hex');
}

export function intakeIdentity(intake: RequestIntake): string {
  return crypto.createHash('sha256').update(`${intake.session_id}\n${intake.user.id}`).digest('hex').slice(0, 16);
}

export const REQUIREMENT_DOC_MAX_BYTES = 256 * 1024;

/**
 * 需求文本解引用：requirement 中出现的相对路径 token（存在、≤256KB、限 doc/ 与
 * features_dir 前缀）读入合并。事故对位：runner 只对 manifest 摘要做意图检测，
 * SSOT 文档从未被读过。
 */
export function dereferenceRequirementDocs(
  projectRoot: string,
  requirement: string | null | undefined,
  opts?: { featuresDirRel?: string; excludePrefixes?: string[] },
): { combined: string; resolvedPaths: string[] } {
  const base = typeof requirement === 'string' ? requirement : '';
  if (!base.trim()) return { combined: base, resolvedPaths: [] };
  const featuresDirRel = (opts?.featuresDirRel ?? 'doc/features').replace(/\\/g, '/');
  const allowedPrefixes = ['doc/', featuresDirRel.endsWith('/') ? featuresDirRel : `${featuresDirRel}/`];
  const excludedPrefixes = (opts?.excludePrefixes ?? []).map((p) => p.replace(/\\/g, '/'));
  const seen = new Set<string>();
  const parts = [base];
  const resolvedPaths: string[] = [];
  for (const [rel, { file: abs, role }] of namedRequestPaths(projectRoot, base)) {
    if (role === 'excluded' || !/\.(?:md|txt|yaml)$/iu.test(rel)) continue;
    if (seen.has(rel)) continue;
    seen.add(rel);
    if (!allowedPrefixes.some((p) => rel.startsWith(p))) continue;
    if (excludedPrefixes.some((p) => rel.startsWith(p))) continue;
    try {
      if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) continue;
      if (fs.statSync(abs).size > REQUIREMENT_DOC_MAX_BYTES) continue;
      parts.push(fs.readFileSync(abs, 'utf-8'));
      resolvedPaths.push(rel);
    } catch {
      /* 不可读跳过 */
    }
  }
  return { combined: parts.join('\n\n'), resolvedPaths };
}

/**
 * 需求引文去除空白后须非空，并逐字出现在同样去除空白的需求原文中。
 */
export function checkRequirementQuote(quote: unknown, requirementText: string): 'ok' | 'missing' | 'not_verbatim' {
  const q = typeof quote === 'string' ? quote.replace(/\s+/g, '') : '';
  if (!q) return 'missing';
  return requirementText.replace(/\s+/g, '').includes(q) ? 'ok' : 'not_verbatim';
}

const REFERENCE_IMAGE_EXTENSIONS = new Set(['.png', '.jpg', '.jpeg', '.webp']);
export function isRequirementReferenceImage(file: string): boolean {
  return REFERENCE_IMAGE_EXTENSIONS.has(path.extname(file).toLowerCase());
}

/** Same anchored extraction, with the match position for callers that also read the surrounding clause. */
export function requirementPathRefMatches(requirement: string, projectRoot: string): Array<{ index: number; text: string; file: string }> {
  const anchor = relFeaturesDir(projectRoot).replace(/\\/g, '/');
  if (!anchor) return [];
  const escapedAnchor = anchor.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const re = new RegExp(`${escapedAnchor}(?:[\\\\/][\\w.\\u4e00-\\u9fa5-]+)*`, 'g');
  const resolved: Array<{ index: number; text: string; file: string }> = [];
  for (const m of requirement.matchAll(re)) {
    const segments = m[0].split(/[\\/]/).filter(Boolean);
    for (let end = segments.length; end >= 1; end--) {
      const candidate = segments.slice(0, end).join('/');
      const abs = path.resolve(projectRoot, candidate);
      if (fs.existsSync(abs)) {
        resolved.push({ index: m.index, text: m[0], file: abs });
        break; // 取最长存在前缀，命中即停，不再回缩更短的
      }
    }
  }
  return resolved;
}

/** Finds project images named by the request and images next to a readable named source. */
export function resolveRequirementReferenceImages(
  projectRoot: string,
  requirement: string | undefined,
  opts?: { requirementSourceFiles?: string[]; explicitSourcePaths?: string[] },
): string[] {
  const found = new Set<string>();
  const isImagePath = isRequirementReferenceImage;
  const addImage = (file: string) => {
    try {
      const actual = resolveRequestSourceFile(projectRoot, file);
      if (isImagePath(file) && fs.statSync(actual).isFile()) found.add(actual);
    } catch { /* Other originals are still available. */ }
  };
  const scanDirectory = (file: string) => {
    try {
      const directory = resolveRequestSourceFile(projectRoot, file);
      for (const name of fs.readdirSync(directory)) addImage(path.join(directory, name));
    } catch { /* No readable sibling images. */ }
  };
  const named = opts?.explicitSourcePaths ?? [...namedRequestPaths(projectRoot, requirement ?? '').values()]
    .filter(({ role }) => role !== 'excluded').map(({ file }) => file);
  for (const file of named) {
    if (isImagePath(file)) addImage(file);
    else scanDirectory(file);
  }
  for (const file of opts?.requirementSourceFiles ?? []) {
    try {
      const source = resolveRequestSourceFile(projectRoot, file);
      if (fs.statSync(source).isFile()) scanDirectory(path.dirname(source));
    } catch { /* No source directory to inspect. */ }
  }
  return [...found].sort();
}

type NamedPathRole = 'source' | 'excluded' | 'mentioned';

export interface InstalledVerificationTarget { bundle: string; device?: string; excludedDevices?: string[] }
export type SourceInstallTarget = InstalledVerificationTarget & { device: string; testModulesAuthorized?: true };

const applicationScopeLabel = String.raw`(?:(?:bundle(?:[ _-]?(?:id|name))?|package[ _-]?(?:id|name))|应用包名|包名|应用标识)\s*[:=：]`;
const deviceScopeLabel = String.raw`(?:(?:device(?:[ _-]?(?:sn|serial|id))?|serial)|设备(?:序列号|标识|编号)?|序列号)\s*[:=：]`;
const preserveInstallation = /设备核验授权\s*[:：]\s*保留现有安装|保留(?:当前|现有|已装)安装|保留.{0,14}(?:已装(?:包|的|应用)|已安装(?:包|的|应用))|(?:只|仅)(?:验|核验|测试|验证)\s*(?:已装(?:包|应用|对象)|已经?安装的)/iu;
const installationDenial = new RegExp(String.raw`${preserveInstallation.source}|(?:禁止|不得|请勿|不要|不允许|不许|不)\s*(?:覆盖安装|重新安装|重装|装机|安装|替换|换包)(?!\s*(?:UT|测试|其他|其它))|(?:禁止|不得|请勿|不要|不允许|不许|不)\s*(?:操作|动|碰|连接)\s*(?:真机|设备|测试机)`, 'iu');
const packageInstallationAction = /覆盖安装|重新安装|替换安装|重装|装机/u;
const installationAction = new RegExp(String.raw`${packageInstallationAction.source}|(?:动|操作|使用)\s*(?:真机|设备|测试机)`, 'u');
const retainDeliveryInstallation = /设备核验授权\s*[:：]\s*保留现有安装|(?:保留|保持)(?:当前|现有|已装)安装|(?:保留|保持).{0,14}(?:已装包|已安装的?(?:应用(?:包)?|包)|(?:真机|设备)上已装的那份)|(?:只|仅)(?:验|核验|测试|验证)\s*已装(?:包|应用|对象)/iu;
const deliveryDeviceAction = /(?:动|操作|使用|碰|连接)\s*(?:真机|测试机|设备(?=\s*(?:$|[，,]|等(?:待)?\s*(?:我|用户|人工))))(?!(?:上|里|中)的)/u;
const deliveryInstallationDenial = new RegExp(String.raw`^(?:(?:本请求|本次|本轮|这次|但(?:是)?|请)\s*)*(?:禁止|不得|请勿|不要|不允许|不许|不)\s*(?:${packageInstallationAction.source}|${deliveryDeviceAction.source}|(?:在|向)(?:当前|指定|这台)?(?:真机|设备|测试机)上?(?:安装|换包)|(?:安装|替换)\s*(?:(?:当前|现有|已安装的?|任何|这|该)\s*)?(?:应用(?:包)?|主包|HAP|包)(?=$|\s|(?:到|至|在)(?:真机|测试机|设备))|换包\s*$)(?!(?:上|里|中)的)`, 'iu');
export function deliveryToolExclusions(requirement: string, intake: Pick<RequestIntake, 'control' | 'user' | 'user_control_verified'> | undefined,
  buildsCandidate: boolean): string[] {
  const excluded = [...intake && intake.user_control_verified !== false ? intake.control.excluded : native.userControl(requirement).excluded];
  const clauses = buildsCandidate ? deviceAuthorityClauses(intake?.user.text ?? requirement) : [];
  if (clauses.some(({ clause, affirmative, pending }) => pending && (packageInstallationAction.test(clause) || deliveryDeviceAction.test(clause))
    || affirmative && clause.split(/[,，]/u).some(part => retainDeliveryInstallation.test(part) || deliveryInstallationDenial.test(part.trim())))) {
    excluded.push('testing');
  }
  return excluded;
}
const deferredApproval = /(?:等(?:待)?|待|未|没(?:有)?|(?:须|需|要)\s*(?:先)?(?:得到|获得|拿到|收到|经|由))\s*(?:得到|获得|拿到|收到|有了|另行)?\s*(?:我(?:的)?|用户(?:的)?|人工)?\s*(?:审批|批准|确认|授权|同意)|(?:审批|批准|确认|授权|同意)(?:通过)?(?:之后|以后|后再)|(?:另行|再次)\s*(?:审批|批准|确认|授权|同意)/u;
const deviceUt = /(?:(?:设备|真机)\s*(?:UT|单测)|安装\s*测试\s*(?:HAP|包|模块))/iu;
const deviceUtDenial = /(?:只|仅)(?:许可|允许|准许|准)?\s*(?:装|安装)?\s*主\s*(?:包|应用|HAP)|(?:禁止|不得|请勿|不要|不允许|不许|无需|不必|不)\s*(?:(?:执行|运行|补跑|跑|做)\s*(?:(?:现有|任何)\s*)?(?:(?:设备|真机)\s*(?:UT|单测)|UT)|(?:安装|加装|附装)\s*(?:UT|测试\s*(?:HAP|包|模块)))/iu;

function deviceAuthorityClauses(original: string) {
  const prose = authoredMarkdownProse(original);
  const valueLabel = new RegExp(String.raw`(?:${applicationScopeLabel}|${deviceScopeLabel})\s*$`, 'iu');
  let text = '', previous = 0;
  for (const quote of prose.matchAll(designLocatorQuotedSpans)) {
    const open = quote[1] ?? quote.groups?.backticks ?? quote[0][0];
    const close = open.startsWith('`') ? open : designQuoteEnds[open];
    const value = close && quote[0].endsWith(close) ? quote[0].slice(open.length, -close.length) : '';
    const before = prose.slice(previous, quote.index);
    // A direct scope declaration may format its identifier. A quoted declaration contributes nothing.
    text += before + (valueLabel.test(before) && /^[A-Za-z0-9][\w.:-]*$/u.test(value) ? value : '…');
    previous = quote.index + quote[0].length;
  }
  text += prose.slice(previous);
  return [...text.matchAll(/([^。！？?!；;\r\n]+)([。！？?!；;\r\n]|$)/gu)].map(([, statement, ending]) => {
    const clause = statement.trim().replace(/^[-*]\s+/u, '');
    const pending = deferredApproval.test(clause);
    const affirmative = !/[?？]/u.test(ending) && !/^(?:请问)|(?:^|[，,]\s*)(?:但(?:是)?\s*)?(?:如果|假如|若|倘若)|(?:是否|能否|可否|能不能|可不可以|[吗么]$)/u.test(clause) && !pending;
    return { clause, affirmative, pending };
  });
}

function sourceInstallationScope(clauses: ReturnType<typeof deviceAuthorityClauses>) {
  const scope = new RegExp(String.raw`^(?:请\s*)?(?:${applicationScopeLabel}|${deviceScopeLabel}|(?:禁止|不得|不允许|不要|排除)\s*(?:使用|用|连接|在)?\s*(?:${applicationScopeLabel}|${deviceScopeLabel}|(?:设备|device)\s+)|(?:在|只允许|只使用|仅允许|仅使用|on\s+)\s*(?:设备|device)\s+)`, 'iu');
  const deviceLabel = new RegExp(String.raw`^(?:请\s*)?${deviceScopeLabel}`, 'iu');
  const namedDevice = new RegExp(String.raw`^(?:请\s*)?${deviceScopeLabel}\s*[A-Za-z0-9][\w.:-]*\s*$`, 'iu');
  const parts = clauses.flatMap(({ clause, affirmative }) => clause.split(/[,，]/u).map(part => ({ part: part.trim(), affirmative })));
  if (parts.some(({ part, affirmative }) => deviceLabel.test(part) && (!affirmative || !namedDevice.test(part)))) return;
  return readInstalledVerificationTarget(parts.filter(({ part, affirmative }) => affirmative && scope.test(part)).map(({ part }) => part));
}

/** A device install grant is read from the actual original user message, without quoted or fenced examples. */
export function readBuiltCandidateInstallationGrant(original: string, requestedPhases: readonly string[], request?: string) {
  const clauses = deviceAuthorityClauses(original);
  const limits = request && request !== original ? [...clauses, ...deviceAuthorityClauses(request)] : clauses;
  const grantsBoth = clauses.some(({ clause, affirmative }) => affirmative
    && (/^设备核验授权\s*[:：]\s*构建并覆盖安装当前候选$/u.test(clause)
      || /^(?:(?:我|你|您|本次)?\s*(?:明确授权|授权|允许|可以)\s*(?:你|您)?|请)?\s*(?:先)?(?:重新)?(?:编译|构建|打包)(?:当前(?:源码)?候选|本次候选|本次应用)?\s*[,，]?\s*(?:并且?|然后|再)\s*(?:(?:同意|允许|授权|可以)\s*)?(?:(?:把|将)(?:这个包|该包|它|当前候选|本次构建产物)\s*)?(?:覆盖安装|重新安装)/u.test(clause)));
  const grantsBuild = clauses.some(({ clause, affirmative }) => {
    // Permission to build can precede a separate question about installing that build.
    const build = /^([^,，]+)[,，]\s*(?:是否|能否|可否).*(?:覆盖安装|重新安装)/u.exec(clause)?.[1];
    return (affirmative || build !== undefined) && (/^设备核验授权\s*[:：]\s*仅构建当前候选$/u.test(clause)
      || /^(?:(?:只|仅)(?:允许)?|(?:我|你|您|本次)?\s*(?:明确授权|授权|允许|可以)|请)\s*(?:先)?(?:重新)?(?:编译|构建|打包)(?:当前(?:源码)?候选|本次候选|本次应用)?(?:[，,\s]|$)/u.test(build ?? clause));
  });
  const permitsBuild = (grantsBoth || grantsBuild) && !limits.some(({ clause }) => /(?:禁止|不得|请勿|不要|不允许)\s*(?:重新)?(?:构建|编译|打包)/u.test(clause));
  const preservesInstall = limits.some(({ clause }) => installationDenial.test(clause));
  const waitsToInstall = limits.some(({ clause, pending }) => pending && !deviceUt.test(clause)
    && (installationAction.test(clause) || /^(?:但(?:是)?|另外)?\s*(?:请)?\s*(?:必须|得先|等|待|尚未|还没|暂未|未)/u.test(clause)));
  const target = permitsBuild && grantsBoth && !preservesInstall && !waitsToInstall ? sourceInstallationScope(clauses) : undefined;
  const requestsDeviceUt = clauses.some(({ clause, affirmative }) => affirmative && clause.split(/[,，]/u).some(part =>
    /^(?:请\s*)?(?:也|同时|并且?|然后|构建后)?\s*(?:请|还)?\s*(?:仅|只)?\s*(?:(?:要求|需要|执行|运行|补跑|跑|做)\s*(?:现有\s*)?(?:设备|真机)\s*(?:UT|单测)|设备\s*UT\s*[:：]\s*执行)/iu.test(part.trim())));
  const testModulesAuthorized = !!target && requestedPhases.includes('ut') && requestsDeviceUt
    && !limits.some(({ clause, pending }) => deviceUtDenial.test(clause) || pending && deviceUt.test(clause));
  return { permitsBuild, target, testModulesAuthorized,
    detail: preservesInstall ? '原用户要求保留现有安装，本次不能构建后替换。'
      : !grantsBoth || !permitsBuild || waitsToInstall ? '原用户未明确允许构建当前候选并覆盖安装。'
        : !target ? '覆盖安装授权缺少可唯一核实的应用包，或指定设备无法确认。' : undefined };
}

/** Resolve the installed object only from positive, unambiguous user scope declarations. */
export function readInstalledVerificationTarget(sources: readonly string[]): InstalledVerificationTarget | undefined {
  const bundle = String.raw`([A-Za-z][\w-]*(?:\.[A-Za-z][\w-]*)+)(?![\w.-])`;
  const serial = String.raw`([A-Za-z0-9][\w.:-]*)(?![\w.:-])`;
  const packageGrant = new RegExp(String.raw`(?:\b(?:bundle(?:[ _-]?(?:id|name))?|package[ _-]?(?:id|name))\s*[:=：]|(?:应用包名|包名|应用标识)\s*[:=：]|^(?:请\s*)?(?:(?:只|仅)(?:允许|核验|验证|测试|观察|操作)|(?:only\s+)?(?:verify|test|observe)(?:\s+only)?)(?:\s*(?:已(?:经)?安装(?:的)?(?:对象|应用|包)?|(?:the\s+)?installed(?:\s+(?:object|app|package))?))?)\s*["'\x60]?${bundle}`, 'iu');
  const deviceGrant = new RegExp(String.raw`(?:\b(?:device(?:[ _-]?(?:sn|serial|id))?|serial)\s*[:=：]|(?:设备(?:序列号|标识|编号)?|序列号)\s*[:=：]|(?:只(?:允许|使用)|仅(?:允许|使用)|在|on\s+)\s*(?:设备|device)\s+)["'\x60]?${serial}`, 'iu');
  const exclusion = /(?:禁止|不得|不允许|不要|排除)|\b(?:do not|never|exclude|don['’]t)\b/iu;
  const bundles = new Set<string>(), devices = new Set<string>();
  const deniedBundles = new Set<string>(), deniedDevices = new Set<string>();
  for (const source of sources) for (const raw of source.split(/[,，。;；\n]/u)) {
    const clause = raw.trim().replace(/^[-*]\s+/u, '');
    if (exclusion.test(clause)) {
      for (const match of clause.matchAll(new RegExp(bundle, 'gu'))) deniedBundles.add(match[1]);
      const device = deviceGrant.exec(clause)?.[1] ?? new RegExp(String.raw`(?:设备|device)\s+["'\x60]?${serial}`, 'iu').exec(clause)?.[1];
      if (device) deniedDevices.add(device);
      continue;
    }
    const name = packageGrant.exec(clause)?.[1];
    const device = deviceGrant.exec(clause)?.[1];
    if (name) bundles.add(name);
    if (device) devices.add(device);
  }
  const [name] = bundles, [device] = devices;
  if (bundles.size !== 1 || devices.size > 1 || deniedBundles.has(name) || device && deniedDevices.has(device)) return;
  return { bundle: name, ...(device ? { device } : {}), ...(deniedDevices.size ? { excludedDevices: [...deniedDevices].sort() } : {}) };
}

/** Read roles from the actual user clause. A path can name a source, an output, or neither. */
export function namedRequestPaths(projectRoot: string, text: string, options?: { preserveInputPath?: boolean }) {
  const paths = new Map<string, { file: string; role: NamedPathRole; write?: 'excluded' | 'only'; writeTarget?: true; explicitReference?: true }>();
  const token = /(?<![\p{L}\p{N}\p{M}_.:\\/-])(?:(?:[\p{L}\p{N}\p{M}_.-]+[\\/])+[\p{L}\p{N}\p{M}_.-]*|[\p{L}\p{N}\p{M}_.-]*\.[a-z][a-z0-9]*)(?![\p{L}\p{N}\p{M}_.\\/-])/giu;
  for (const clause of text.split(/[。！？；，!?;,\r\n]/u)) {
    let role: NamedPathRole = 'mentioned';
    let write: 'excluded' | 'only' | undefined;
    let writeTarget = false;
    let explicitReference = false;
    let lastPathEnd = 0;
    // Prose glued to an anchored features path ("请按doc/features/…") introduces the path; it is not a segment.
    const anchored = requirementPathRefMatches(clause, projectRoot);
    for (const match of clause.matchAll(token)) {
      const end = match.index + match[0].length;
      const anchor = anchored.find(row => row.index >= match.index && row.index < end);
      const attachedWrite = /^(?:(?:请勿|不要|不得|禁止|不能|不可|不许|不允许|无需|不需要|不必|不用)(?:修改|编辑|写入|改动|更改|替换|改|动)|(?:只|仅)(?:修改|编辑|写入|改动|改))/u.exec(match[0]);
      const start = anchor?.index ?? match.index + (attachedWrite?.[0].length ?? 0);
      const named = clause.slice(start, end);
      const introduction = clause.slice(lastPathEnd, start).replace(/[\s`"“]+$/u, '');
      const parallel = lastPathEnd > 0 && /^(?:[\s`"'“”‘’]|、|和|与|及|以及|或|或者|\band\b|\bor\b)*$/iu.test(introduction);
      lastPathEnd = end;
      // Only the exact publication-image projection narrows inherited roles.
      // Ordinary authorization parsing retains the existing clause-wide write restrictions.
      if (options?.preserveInputPath && !parallel) {
        role = 'mentioned';
        write = undefined;
        writeTarget = false;
        explicitReference = false;
      }
      const writeDenied = /(?:请勿|不要|不得|禁止|不能|不可|不许|不允许)(?:修改|编辑|写入|改动|更改|替换|改|动)$|\b(?:(?:do not|don't|don’t|must not|cannot) (?:edit|modify|change|replace|write to)|exclude)$/iu.test(introduction);
      const writeUnneeded = /(?:无需|不需要|不必|不用)(?:修改|编辑|写入|改动|更改|替换|改|动)$|\b(?:do not need to|don't need to|need not) (?:edit|modify|change|replace|write to)$/iu.test(introduction);
      if (writeDenied) write = 'excluded';
      else if (/(?:只|仅)(?:修改|编辑|写入|改动|改)$|\b(?:only edit|only change|only write to)$/iu.test(introduction)) write = 'only';
      if (/(?:请勿|不要|不得)(?:把|将|使用|参考|依据)?$|(?:输出|写入|保存|归档)(?:到|至|为)?$|\b(?:do not use|write to|save to|output to)$/iu.test(introduction)) role = 'excluded';
      else if (/(?:按(?:照)?|根据|参考|依据|参照)$|\b(?:according to|based on|refer to)$/iu.test(introduction)
        || introduction.endsWith('以') && clause.indexOf('为准', lastPathEnd) >= 0) role = 'source';
      explicitReference ||= role === 'source' || /(?:参考图[：:]?|布局参见|像素级还原)$|\bto match$/iu.test(introduction);
      if (options?.preserveInputPath) {
        if (explicitReference || write === 'excluded' || writeUnneeded) writeTarget = false;
        else if (write === 'only' || /(?:修改|编辑|写入|改动|更改|替换|改)$|\b(?:edit|modify|change|replace)$/iu.test(introduction)) writeTarget = true;
      }
      try {
        const exact = realProjectPath(projectRoot, named, '原请求指定来源');
        // Like the shared extraction, glued trailing prose backs off to the real path; a named file keeps its own path.
        const file = anchor && !fs.existsSync(exact) && !/\.[a-z][a-z0-9]*$/i.test(named) ? anchor.file : options?.preserveInputPath ? path.resolve(projectRoot, named) : exact;
        const ref = path.relative(projectRoot, file).split(path.sep).join('/');
        const prior = paths.get(ref);
        paths.set(ref, { file, role: role === 'mentioned' ? prior?.role ?? role : role, ...(write || prior?.write ? { write: prior?.write === 'excluded' || write === 'excluded' ? 'excluded' : write ?? prior?.write } : {}),
          ...(writeTarget ? { writeTarget: true as const } : {}),
          ...(options?.preserveInputPath && role !== 'excluded' && (explicitReference || prior?.explicitReference) ? { explicitReference: true as const } : {}) });
      } catch { /* This is not a safe project path. */ }
    }
  }
  return paths;
}

/** Merge already accepted user messages. A later explicit file selection may
 * correct an older denial; mere reference to a file within a writable directory cannot. */
export function requestWritePaths(projectRoot: string, messages: readonly { text: string }[]): Map<string, 'excluded' | 'only'> {
  const paths = new Map<string, 'excluded' | 'only'>();
  for (const message of messages) {
    let exact: ReturnType<typeof namedRequestPaths> | undefined;
    for (const [file, item] of namedRequestPaths(projectRoot, message.text)) {
      if (!item.write) continue;
      if (item.write === 'only' && paths.get(file) === 'excluded') {
        exact ??= namedRequestPaths(projectRoot, message.text, { preserveInputPath: true });
        if (exact.get(file)?.write !== 'only') continue;
      }
      paths.set(file, item.write);
    }
  }
  return paths;
}

/** Current run source is the original request owned by that run. */
export function resolveCurrentRequirementSource(projectRoot: string, feature: string, featuresDirRel = 'doc/features',
  runIdOverride?: string): { kind: 'run'; runId: string; requirement: string; sourceFiles: string[] } | null {
  const runId = (runIdOverride ?? process.env.MAISON_GOAL_RUN_ID)?.trim();
  if (!runId) return null;
  const { listAuthoritativeGoalRuns } = require('./goal-runner-phase') as typeof import('./goal-runner-phase');
  if (!listAuthoritativeGoalRuns(projectRoot, feature, featuresDirRel).runs.includes(runId)) return null;
  try {
    const manifest = JSON.parse(fs.readFileSync(path.join(projectRoot, featuresDirRel, featureRelativePath(feature), 'goal-runs', runId, 'manifest.json'), 'utf8')) as {
      requirement?: unknown; requirement_source_files?: unknown;
    };
    return { kind: 'run', runId, requirement: typeof manifest.requirement === 'string' ? manifest.requirement : '',
      sourceFiles: Array.isArray(manifest.requirement_source_files) ? manifest.requirement_source_files.filter((file): file is string => typeof file === 'string') : [] };
  } catch { return null; }
}

export function resolveRequestSourceFile(projectRoot: string, file: string): string {
  const relative = path.relative(projectRoot, path.resolve(projectRoot, file.split('#', 1)[0]));
  return realProjectPath(projectRoot, relative, '用户需求来源');
}

export function collectCurrentRequirementText(projectRoot: string, feature: string, featuresDirRel = 'doc/features', runIdOverride?: string): string {
  const source = resolveCurrentRequirementSource(projectRoot, feature, featuresDirRel, runIdOverride);
  if (!source) return '';
  const files = source.sourceFiles.flatMap(file => {
    try {
      const absolute = resolveRequestSourceFile(projectRoot, file);
      if (/\.(?:md|txt|ya?ml|json|rst|adoc)$/iu.test(absolute) && fs.statSync(absolute).size <= REQUIREMENT_DOC_MAX_BYTES) {
        return [fs.readFileSync(absolute, 'utf8').replace(/^\uFEFF/u, '').trim()];
      }
    } catch { /* Missing sources are presented by the request reader. */ }
    return [];
  });
  const named = dereferenceRequirementDocs(projectRoot, source.requirement, {
    featuresDirRel, excludePrefixes: [`${featuresDirRel}/${featureRelativePath(feature)}/`],
  }).combined;
  return [named, ...files].filter(Boolean).join('\n\n');
}

export function collectRequirementSsotPaths(projectRoot: string, feature: string, featuresDirRel = 'doc/features',
  current?: { runId?: string; requirement?: string; requirementSourceFiles?: string[] }): string[] {
  const source = resolveCurrentRequirementSource(projectRoot, feature, featuresDirRel, current?.runId);
  const raw = current?.requirement ?? source?.requirement ?? '';
  const named = [...namedRequestPaths(projectRoot, raw)].filter(([relative, { role }]) => role !== 'excluded'
    && !relative.startsWith(`${featuresDirRel}/${featureRelativePath(feature)}/`));
  const direct = (current?.requirementSourceFiles ?? source?.sourceFiles ?? []).flatMap(file => {
    try { return [resolveRequestSourceFile(projectRoot, file)]; }
    catch { return []; }
  });
  const images = resolveRequirementReferenceImages(projectRoot, raw, {
    explicitSourcePaths: named.map(([, { file }]) => file), requirementSourceFiles: direct,
  });
  return [...new Set([...direct, ...named.filter(([, { role, file }]) => role === 'source' && fs.statSync(file, { throwIfNoEntry: false })?.isFile()).map(([, { file }]) => file), ...images]
    .map(file => path.relative(projectRoot, file).split(path.sep).join('/'))) ].sort();
}

export function computeRunRequirementSha(projectRoot: string, feature: string, runId: string | undefined,
  featuresDirRel = 'doc/features'): string | null {
  if (!runId) return null;
  const source = resolveCurrentRequirementSource(projectRoot, feature, featuresDirRel, runId);
  return source ? computeRequirementShaFromText(projectRoot, feature, source.requirement, featuresDirRel) : null;
}

export function computeRequirementShaFromText(projectRoot: string, feature: string, requirement: string,
  featuresDirRel = 'doc/features'): string {
  const { resolvedPaths } = dereferenceRequirementDocs(projectRoot, requirement, {
    featuresDirRel, excludePrefixes: [`${featuresDirRel}/${featureRelativePath(feature)}/`],
  });
  const parts = [`inline:${requirement}`, ...resolvedPaths.sort().flatMap(file => {
    try { return [`${file}:${fs.readFileSync(realProjectPath(projectRoot, file, '用户需求来源'), 'utf8')}`]; }
    catch { return []; }
  })];
  return crypto.createHash('sha256').update(parts.join('\n'), 'utf8').digest('hex');
}

const UI_RELEVANT_PATTERNS: readonly RegExp[] = [
  /页面/, /界面/, /截图/, /参考图/, /设计稿/, /视觉/, /还原/, /布局/, /组件/,
  /交互稿/, /原型图/, /配色/, /样式/, /图标/, /\bUI\b/i, /\bUX\b/i, /figma/i, /icon/i,
];

export function detectUiRelevantRequirement(text: string | null | undefined): boolean {
  if (typeof text !== 'string' || !text.trim()) return false;
  return UI_RELEVANT_PATTERNS.some(re => re.test(text));
}
