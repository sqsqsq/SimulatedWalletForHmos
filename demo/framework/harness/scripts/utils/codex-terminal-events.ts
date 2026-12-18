// ============================================================================
// codex-terminal-events.ts — Codex `exec --json` terminal 事件收口（plan e6b3f8d2 t1）
// ----------------------------------------------------------------------------
// 立项事故（宿主 run 20260825T011950Z-eddfb2）：coding i3 于 02:58:52Z 打完终稿并自证
// FAIL，此后 65 分钟零输出，空等到 90min 硬超时——FAIL turn 没有任何收口信号
//（完成探针只识别 PASS 形态闭环证据、codex 长 turn 自然退出不可依赖、watchdog 从未启用）。
//
// 契约边界（六轮评审钉死，实施不得放宽）：
//   · **只有两个契约终态**——`turn.completed` / `turn.failed`。
//     - `turn.completed` → completionObserved（「跑完了」，不含质量判断：完成≠通过）；
//     - `turn.failed`    → terminalFailureObserved（失败语义必须保住：
//       goal-runner-phase.ts `agentFailed = exitCode!==0 && completionObserved!==true`，
//       terminal 若吞并 failed 或 failed 后进程 exit 0 都会把失败洗白）。
//   · **顶层 `error` 事件只是诊断**，不是终态：`error → 重试成功 → turn.completed` 是
//     官方合法序列（本机 0.149.0 实采可见 error 与 turn.failed 成对出现，也可见 turn 内
//     item 级 error 后照常 turn.completed）。因此 error **不得**设 completionObserved、
//     不得触发 settle/kill、不得进 api_disconnected / failure classifier / retry 判据，
//     只登记进 `agent_invoke_end` 的诊断 excerpt。
//   · **item 级错误不是顶层 error**：`{"type":"item.completed","item":{"type":"error",…}}`
//     与 `item.error` 都属 turn 内部事实，本解析器一律归 other（实采样本里这类 item
//     之后 turn 照常 completed——当成错误会误杀正常 turn）。
//
// 解析器契约：只吃结构化 JSONL。JSON.parse 失败的行直接跳过，**不做任何文本正则回退**
//（与 critic 工具事件解析器同一条红线）。跨 chunk 半行由内部缓冲拼接。
// ============================================================================

/** 单行分类结果。'other' = 与终态收口无关（含 item 级错误、thread.started、turn.started…）。 */
import { classifyResultEnvelope, parseEnvelopeLine, extractClaudeFinalResultText, extractCursorFinalResultText } from './claude-envelope';
import { isClaudeKernelAdapter } from './types';
import * as fs from 'fs';

/** Only provider envelopes locate native sessions; model prose is never a session source. */
export function extractProviderSessionId(record: Record<string, unknown>, adapterName?: string): string | undefined {
  const value = adapterName === 'codex' && record.type === 'thread.started' ? record.thread_id
    : (adapterName === 'claude' || adapterName === 'codeagent')
      && (record.type === 'system' && record.subtype === 'init'
        || record.type === 'result' && record.subtype === 'success' && record.is_error !== true) ? record.session_id
      : adapterName === 'cursor' && classifyResultEnvelope(record, true) === 'completed' ? record.session_id
      : adapterName === 'deepseek-harness' && record.type === 'session' ? record.sessionId
        : adapterName === 'opencode' && ['step_start', 'step_finish', 'text', 'tool_use'].includes(String(record.type)) ? record.sessionID : undefined;
  return typeof value === 'string' && value.trim() ? value.trim() : undefined;
}

/** A completed tool envelope is an observation boundary, never a progress or quality verdict. */
export function isProviderToolResult(record: Record<string, unknown>, adapterName?: string, terminalParser: TerminalEventParser = resolveTerminalEventParser(adapterName)): boolean {
  if (adapterName === 'codex' || terminalParser === 'codex_turn_jsonl') {
    const item = record.item as Record<string, unknown> | undefined;
    return record.type === 'item.completed' && typeof item?.type === 'string'
      && ['command_execution', 'mcp_tool_call', 'file_change', 'web_search'].includes(item.type);
  }
  if (adapterName && isClaudeKernelAdapter(adapterName) || terminalParser === 'claude_result_jsonl') {
    const content = (record.message as { content?: unknown } | undefined)?.content;
    return record.type === 'user' && Array.isArray(content)
      && content.some(block => block && typeof block === 'object' && block.type === 'tool_result');
  }
  return (adapterName === 'deepseek-harness' || terminalParser === 'deepseek_run_jsonl') && record.type === 'tool_result'
    && typeof record.callId === 'string' && ['completed', 'error'].includes(String(record.status));
}

/** Recover from this invocation's existing raw stream; conflicting identities cannot be reused. */
export function readProviderSessionId(logPath: string, adapterName?: string): string | undefined {
  if (!fs.existsSync(logPath)) return undefined;
  let id: string | undefined;
  for (const line of fs.readFileSync(logPath, 'utf8').split(/\r?\n/)) {
    const record = parseEnvelopeLine(line);
    const next = record ? extractProviderSessionId(record, adapterName) : undefined;
    if (!next) continue;
    if (id && id !== next) throw new Error(`provider_session_id_conflict: ${adapterName}`);
    id = next;
  }
  return id;
}

export type CodexTerminalLineKind = 'completed' | 'failed' | 'error' | 'other';

export interface CodexTerminalLineClassification {
  kind: CodexTerminalLineKind;
  /** failed / error 行的人读摘要（已截断）；其余为 undefined。 */
  excerpt?: string;
}

export interface CodexTerminalState {
  /** `turn.completed` 出现过——独享 completionObserved 语义。 */
  completionObserved: boolean;
  /** `turn.failed` 出现过——失败终态事实（completionObserved 恒保持 false）。 */
  terminalFailureObserved: boolean;
  /** `turn.failed` 携带的错误摘要（首次命中即锁定）。 */
  failureExcerpt?: string;
  /** 顶层 `error` 事件摘要（纯诊断，按序保留前 N 条）。 */
  errorExcerpts: string[];
}

/** 单条摘要最大字符数——诊断够用即可，不把整段模型输出灌进事件。 */
export const CODEX_TERMINAL_EXCERPT_MAX_CHARS = 500;
/** 顶层 error 摘要最多保留条数（重试风暴时不无限增长）。 */
export const CODEX_TERMINAL_ERROR_EXCERPT_LIMIT = 5;
/**
 * 单行缓冲上限。JSONL 单行可以很长（实采里 mcp_tool_call 结果行数 KB），但没有换行的
 * 无界增长必须挡住——超限即丢弃当前残片（它本就不是可解析的完整行）。
 */
export const CODEX_TERMINAL_LINE_BUFFER_MAX_CHARS = 1_000_000;

function excerptOf(raw: unknown, fallback: string): string {
  const text =
    typeof raw === 'string' && raw.trim()
      ? raw.trim()
      : raw !== undefined && raw !== null
        ? (() => {
            try {
              return JSON.stringify(raw);
            } catch {
              return fallback;
            }
          })()
        : fallback;
  return String(text).slice(0, CODEX_TERMINAL_EXCERPT_MAX_CHARS);
}

function classifyDeepSeekTerminalEnvelope(record: Record<string, unknown> | null): CodexTerminalLineClassification {
  if (record?.type === 'error') return { kind: 'failed', excerpt: excerptOf(record.message, 'DSH error') };
  // DSH can finish several root turns while native subagents are still active.
  if (record?.type !== 'final' || typeof record.sessionId !== 'string' || typeof record.text !== 'string') return { kind: 'other' };
  const reason = record.reason as { kind?: unknown } | undefined;
  if (reason?.kind === 'completed') return { kind: 'completed' };
  if (reason?.kind === 'error') return { kind: 'failed', excerpt: excerptOf(reason, 'DSH run failed') };
  return { kind: 'other' };
}

/**
 * 单行分类（纯函数，供单测按真实落盘样本逐行断言）。
 * 非 JSON / 非对象 / 无 `type` 一律 'other'——解析失败不猜。
 */
export function classifyCodexTerminalLine(line: string): CodexTerminalLineClassification {
  const trimmed = line.trim();
  if (!trimmed.startsWith('{')) return { kind: 'other' };
  let doc: unknown;
  try {
    doc = JSON.parse(trimmed);
  } catch {
    return { kind: 'other' };
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return { kind: 'other' };
  const record = doc as Record<string, unknown>;
  const type = typeof record.type === 'string' ? record.type : '';
  if (type === 'turn.completed') return { kind: 'completed' };
  if (type === 'turn.failed') {
    const err = record.error as Record<string, unknown> | undefined;
    return {
      kind: 'failed',
      excerpt: excerptOf(err && typeof err === 'object' ? err.message ?? err : undefined, 'turn.failed'),
    };
  }
  if (type === 'error') {
    return { kind: 'error', excerpt: excerptOf(record.message, 'codex error event') };
  }
  // item.completed / item.started（含 item.type==='error' 与 item.error）、thread.started、
  // turn.started 等一律 other——turn 内部事实不是 turn 终态。
  return { kind: 'other' };
}

export interface CodexTerminalScannerHandlers {
  /** `turn.completed` 首次命中（至多回调一次）。 */
  onCompleted?: () => void;
  /** `turn.failed` 首次命中（至多回调一次）。 */
  onFailed?: () => void;
  onRecord?: (record: Record<string, unknown>) => void;
}

export interface CodexTerminalScanner {
  /** 喂一段 stdout chunk（可含半行）。 */
  push(chunk: string): void;
  /** 流结束：把缓冲里最后一行不带换行的残片也走一遍分类。 */
  flush(): void;
  /** 当前观测事实快照（拷贝，调用方不可改内部状态）。 */
  state(): CodexTerminalState;
}

/**
 * 创建行缓冲扫描器。**直接消费 stdout chunk**，不要求产出 agent-events.jsonl
 *（那是 critic 工具证据的三文件分流契约，与本条无关）。
 */
export function createCodexTerminalScanner(
  handlers: CodexTerminalScannerHandlers = {},
  parser: TerminalEventParser = 'codex_turn_jsonl',
): CodexTerminalScanner {
  let buffer = '';
  const state: CodexTerminalState = {
    completionObserved: false,
    terminalFailureObserved: false,
    errorExcerpts: [],
  };

  const consumeLine = (line: string): void => {
    if (!line.trim()) return;
    const envelope = parseEnvelopeLine(line);
    if (envelope) handlers.onRecord?.(envelope);
    const c: CodexTerminalLineClassification = parser === 'none' ? { kind: 'other' }
      : parser === 'deepseek_run_jsonl' ? classifyDeepSeekTerminalEnvelope(envelope)
      : parser === 'codex_turn_jsonl' ? classifyCodexTerminalLine(line)
      : envelope ? { kind: classifyResultEnvelope(envelope, parser === 'cursor_result_jsonl'),
        ...(envelope.is_error === true ? { excerpt: excerptOf(envelope.result ?? envelope.errors, 'result failed') } : {}) }
        : { kind: 'other' };
    if (c.kind === 'completed') {
      // 结构化防御：若异常流同时出现两个终态，failed 优先；scanner 自身也不输出双真。
      if (state.completionObserved || state.terminalFailureObserved) return;
      state.completionObserved = true;
      handlers.onCompleted?.();
      return;
    }
    if (c.kind === 'failed') {
      if (state.terminalFailureObserved) return;
      state.terminalFailureObserved = true;
      state.completionObserved = false;
      if (c.excerpt) state.failureExcerpt = c.excerpt;
      handlers.onFailed?.();
      return;
    }
    if (c.kind === 'error') {
      if (c.excerpt && state.errorExcerpts.length < CODEX_TERMINAL_ERROR_EXCERPT_LIMIT) {
        state.errorExcerpts.push(c.excerpt);
      }
    }
  };

  return {
    push(chunk: string): void {
      if (!chunk) return;
      buffer += chunk;
      let nl = buffer.indexOf('\n');
      while (nl >= 0) {
        consumeLine(buffer.slice(0, nl));
        buffer = buffer.slice(nl + 1);
        nl = buffer.indexOf('\n');
      }
      if (buffer.length > CODEX_TERMINAL_LINE_BUFFER_MAX_CHARS) buffer = '';
    },
    flush(): void {
      const rest = buffer;
      buffer = '';
      if (rest) consumeLine(rest);
    },
    state(): CodexTerminalState {
      return { ...state, errorExcerpts: [...state.errorExcerpts] };
    },
  };
}

/**
 * adapter → terminal 解析器选择。Codex 用 turn JSONL，Claude/CodeAgent/Cursor 用各自 result 契约；
 * 其余 adapter 一律 none——无契约的 FAIL 诚实接受 hard timeout 兜底，不造假信号。
 */
export type TerminalEventParser = 'none' | 'codex_turn_jsonl' | 'claude_result_jsonl' | 'cursor_result_jsonl' | 'deepseek_run_jsonl';

export function resolveTerminalEventParser(adapterName?: string): TerminalEventParser {
  if (adapterName === 'codex') return 'codex_turn_jsonl';
  if (adapterName === 'deepseek-harness') return 'deepseek_run_jsonl';
  if (adapterName && isClaudeKernelAdapter(adapterName)) return 'claude_result_jsonl';
  return adapterName === 'cursor' ? 'cursor_result_jsonl' : 'none';
}

function readCodexAgentMessages(raw: string): string[] | null {
  let completed = false;
  const texts: string[] = [];
  for (const line of raw.split(/\r?\n/)) {
    const record = parseEnvelopeLine(line);
    if (record?.type === 'turn.failed') return null;
    if (record?.type === 'turn.completed') completed = true;
    const item = record?.type === 'item.completed' ? record.item as Record<string, unknown> | undefined : undefined;
    if (item?.type === 'agent_message' && typeof item.text === 'string' && item.text.length > 0) texts.push(item.text);
  }
  return completed ? texts : null;
}

/** The canary can distribute assignments over multiple completed assistant messages. */
export function extractCodexAgentMessageText(raw: string): string | null {
  return readCodexAgentMessages(raw)?.join('\n') ?? null;
}

export function extractDshFinalText(raw: string): string | null {
  let final: string | null = null;
  for (const line of raw.split(/\r?\n/)) {
    const record = parseEnvelopeLine(line);
    if (record?.type === 'final') final = typeof record.text === 'string' ? record.text : null;
    else if (!record && line.trimStart().startsWith('{')) final = null;
  }
  return final;
}

/**
 * `events_json` 方言（OpenCode `run --format json`）——形状以宿主锁定版 1.18.14 真实
 * 样本钉死（plan ab072691 tasks 7.7 回填）：NDJSON，每行 `{type, timestamp, sessionID, part}`，
 * 正文在 `type==='text'` 行的 `part.text`，终止锚点是 `type==='step_finish'`。
 *
 * 确定性锚点（缺一即 null，不做「尽力凑一段正文」）：
 *  · 出现任何 `type==='error'` 行 → null（API 401/403 等在这里被挡住）；
 *  · 终态必须**绑定最后一段正文**——`step_finish` 只封它自己那条 message 的稿；
 *  · `part.reason` 必须是 `stop`；`tool-calls` 等中间终态不封稿（后面还有内容要来）；
 *  · finish 之后又出现 `step_start` / 新 `text` ⇒ 此前的封稿**失效**（流还没走完）。
 *
 * 为什么不能用「全流见过任意 finish」这种全局判据（评审意见 1 P0，本轮修复）：
 *   text(m1) / step_finish(m1) / text(m2)   ← m2 还在流，尚未 finish
 * 全局判据会把**未完成的 m2** 当终稿返回。方向上这是 fail-closed 的**危险侧**——
 * 把没写完的半截答案当完整评审采信，比整轮判 invalid 严重得多。
 */
export function extractOpenCodeFinalText(raw: string): string | null {
  /** 当前正在累积的 message 及其正文分片；`finalized` 只在终态绑定成功时才落。 */
  let currentId: string | null = null;
  let currentTexts: string[] = [];
  let finalized: string | null = null;

  const messageIdOf = (part: Record<string, unknown> | null): string | null =>
    part && typeof part.messageID === 'string' && part.messageID.trim() ? part.messageID : null;

  for (const line of raw.split(/\r?\n/)) {
    const doc = parseEnvelopeLine(line);
    if (!doc) continue;
    if (doc.type === 'error') return null;
    const part = doc.part && typeof doc.part === 'object' && !Array.isArray(doc.part)
      ? (doc.part as Record<string, unknown>)
      : null;

    if (doc.type === 'step_start') {
      // 新步骤开始 ⇒ 之前封的稿不再是终稿（后面还有内容）
      finalized = null;
      continue;
    }

    if (doc.type === 'text' && part && typeof part.text === 'string' && part.text.length > 0) {
      const id = messageIdOf(part);
      if (id !== currentId) {
        currentId = id;
        currentTexts = [];
      }
      currentTexts.push(part.text);
      // 又来新正文 ⇒ 此前封稿失效（旧 finish 不能替新 message 背书）
      finalized = null;
      continue;
    }

    if (doc.type === 'step_finish' && part) {
      if (part.reason !== 'stop') continue;            // tool-calls 等中间终态不封稿
      if (currentTexts.length === 0) continue;         // 没有正文可封
      const id = messageIdOf(part);
      // 真实事件两侧都带 messageID 时必须同源；缺失时退回「紧邻顺序」绑定
      if (id !== null && currentId !== null && id !== currentId) continue;
      finalized = currentTexts.join('\n');
    }
  }

  const body = finalized === null ? null : finalized.trim();
  return body !== null && body.length > 0 ? body : null;
}

/** Text projection only; callers retain the shared invocation completion decision. */
export function extractProviderFinalText(
  raw: string,
  adapterName?: string,
  scope: 'final' | 'full-answer' = 'final',
): string | null {
  if (adapterName === 'codex') return scope === 'full-answer' ? extractCodexAgentMessageText(raw)
    : readCodexAgentMessages(raw)?.reverse().find(text => text.trim()) ?? null;
  if (adapterName && isClaudeKernelAdapter(adapterName)) return extractClaudeFinalResultText(raw);
  if (adapterName === 'cursor') return extractCursorFinalResultText(raw);
  if (adapterName === 'deepseek-harness') return extractDshFinalText(raw);
  if (adapterName === 'opencode') return extractOpenCodeFinalText(raw);
  return raw.trim() || null;
}
