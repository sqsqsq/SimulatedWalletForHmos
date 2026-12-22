import * as path from 'path';
import { createHash } from 'crypto';
import { dshModelHome, dshRouteIdentity, dshSourceMetadata, parseAdapterModelBinding } from './adapter-model';
import { parseEnvelopeLine } from './claude-envelope';
import { asRecord, asRecords } from './component-blueprint-model';
import { extractProviderSessionId } from './codex-terminal-events';
import { sha256File } from './evidence-bytes';
import type { SessionExecutionRequest, HandoffReference } from './session-execution-handoff';
import { realProjectPath } from './project-relative-path';

type Capability = 'text-only' | 'image' | 'unknown';
type ImageAccess = HandoffReference & { read: 'success' | 'failure'; source: 'native-read' | 'native-input' };

/** Invocation facts, not the independent party's findings or another grant of read authority. */
export interface StoryReviewAccess {
  capability: Capability;
  signedImages: HandoffReference[];
  images: ImageAccess[];
}

const dshNative = require('../../../agents/shared/dsh-native-session.cjs') as {
  locateDshSession(sessionId: string, env: NodeJS.ProcessEnv): { file: string };
  readDshSession(file: string, options: { sessionId: string; projectRoot: string; allowIncompleteTail: boolean }): { rows: unknown[] };
};

/** Only explicit input modalities of the very route frozen by this DSH request are authoritative. */
export function storyReviewCapability(adapter: string, binding?: string): Capability {
  if (adapter !== 'deepseek-harness') return 'unknown';
  try {
    const pin = parseAdapterModelBinding(adapter, binding);
    if (!pin?.config_source || !pin.route_identity) return 'unknown';
    dshModelHome(pin);
    const source = dshSourceMetadata(pin.config_source, pin);
    if (source.builtin || dshRouteIdentity(source.provider, source.model) !== pin.route_identity) return 'unknown';
    const input: unknown = source.model.input;
    if (!Array.isArray(input) || !input.length || !input.every(mode => typeof mode === 'string')) return 'unknown';
    if (input.includes('image')) return 'image';
    if (input.every(mode => mode === 'text')) return 'text-only';
  } catch { /* Unavailable or changed declarations do not establish a current capability. */ }
  return 'unknown';
}

const samePath = (a: string, b: string) => path.relative(a, b) === '';

function signedImage(context: SessionExecutionRequest['context'], refs: readonly HandoffReference[], file: unknown) {
  if (typeof file !== 'string') return undefined;
  return refs.find(ref => samePath(path.resolve(context.projectRoot, ref.path), path.resolve(context.projectRoot, file)));
}

function currentImage(context: SessionExecutionRequest['context'], ref: HandoffReference): boolean {
  try {
    const file = realProjectPath(context.projectRoot, ref.path, 'Story 独立查看原件');
    return samePath(file, path.resolve(context.projectRoot, ref.path)) && sha256File(file) === ref.sha256;
  } catch { return false; }
}

function dshNativeRows(context: SessionExecutionRequest['context'], sessionId: string) {
  try {
    const pin = parseAdapterModelBinding(context.adapter, context.adapterModel);
    if (!pin?.config_source) return [];
    const { file } = dshNative.locateDshSession(sessionId, { DSH_HOME: dshModelHome(pin) });
    return asRecords(dshNative.readDshSession(file, { sessionId, projectRoot: context.projectRoot, allowIncompleteTail: true }).rows);
  } catch { return []; }
}

/** DSH stdout proves the invocation and current call; original native tool results identify actual image attachments. */
function dshReads(context: SessionExecutionRequest['context'], refs: readonly HandoffReference[], sessionId: string,
  records: Record<string, unknown>[], record: (ref: HandoffReference, read: ImageAccess['read']) => void) {
  let turn: unknown;
  const calls = new Map<string, { ref: HandoffReference; turn: unknown }>();
  let nativeRows: ReturnType<typeof dshNativeRows> | undefined;
  for (const row of records) {
    if (row.type === 'status' && row.phase === 'turn_start') turn = row.turn;
    if (row.type === 'tool_call' && row.tool === 'read_image' && typeof row.callId === 'string') {
      const ref = signedImage(context, refs, asRecord(row.input)?.file_path);
      if (ref) calls.set(row.callId, { ref, turn });
    }
    if (row.type !== 'tool_result' || typeof row.callId !== 'string') continue;
    const call = calls.get(row.callId);
    if (!call) continue;
    calls.delete(row.callId);
    if (row.status === 'error' || row.error) { record(call.ref, 'failure'); continue; }
    if (row.status !== 'completed') continue;
    nativeRows ??= dshNativeRows(context, sessionId);
    const matches = nativeRows.filter(original => {
      const data = asRecord(original.data);
      return original.type === 'tool/call' && data?.name === 'read_image' && data.callId === row.callId
        && (call.turn === undefined || data.turn === call.turn);
    });
    if (matches.length !== 1 || typeof matches[0].seq !== 'number') continue;
    const seq = matches[0].seq;
    let argumentsFile: unknown;
    try { argumentsFile = asRecord(JSON.parse(String(asRecord(matches[0].data)?.arguments)))?.file_path; }
    catch { continue; }
    if (signedImage(context, [call.ref], argumentsFile) !== call.ref) continue;
    const returned = nativeRows.filter(original => {
      const message = asRecord(asRecord(original.data)?.message);
      const source = asRecord(message?.source);
      return original.type === 'tool/result' && Array.isArray(original.sourceEventSeqs) && original.sourceEventSeqs.includes(seq)
        && message?.toolCallId === row.callId && source?.kind === 'tool' && source.callId === row.callId;
    });
    if (returned.length !== 1) continue;
    const data = asRecord(returned[0].data);
    const message = asRecord(data?.message);
    if (message?.isError === true || data?.error) { record(call.ref, 'failure'); continue; }
    const observedPath = asRecord(data?.meta)?.path;
    if (typeof observedPath === 'string' && signedImage(context, [call.ref], observedPath) !== call.ref) {
      record(call.ref, 'failure');
      continue;
    }
    if (!currentImage(context, call.ref)) continue;
    const attachments = asRecords(message?.content).filter(part => part.type === 'image')
      .map(part => asRecord(part.attachment)?.attachmentId);
    if (attachments.includes('sha256:' + call.ref.sha256)) record(call.ref, 'success');
    else if (refs.some(other => other.sha256 !== call.ref.sha256 && attachments.includes('sha256:' + other.sha256))) record(call.ref, 'failure');
    // An actual native reader can downscale the checked input. Without exact attachment identity this remains an independent report, not byte-matched native evidence.
  }
}

/** Claude's existing read tool can return a real image or an explicit failure in the same structured turn. */
function claudeReads(context: SessionExecutionRequest['context'], refs: readonly HandoffReference[], records: Record<string, unknown>[],
  record: (ref: HandoffReference, read: ImageAccess['read']) => void) {
  const calls = new Map<string, HandoffReference>();
  for (const row of records) {
    if (row.parent_tool_use_id) continue;
    for (const part of asRecords(asRecord(row.message)?.content)) {
      if (row.type === 'assistant' && part.type === 'tool_use' && part.name === 'Read' && typeof part.id === 'string') {
        const ref = signedImage(context, refs, asRecord(part.input)?.file_path);
        if (ref) calls.set(part.id, ref);
      }
      if (row.type !== 'user' || part.type !== 'tool_result' || typeof part.tool_use_id !== 'string') continue;
      const ref = calls.get(part.tool_use_id);
      if (!ref) continue;
      calls.delete(part.tool_use_id);
      if (part.is_error === true) { record(ref, 'failure'); continue; }
      if (!currentImage(context, ref)) continue;
      const exact = asRecords(part.content).some(content => {
        const source = asRecord(content.source);
        return content.type === 'image' && source?.type === 'base64' && typeof source.data === 'string'
          && createHash('sha256').update(Buffer.from(source.data, 'base64')).digest('hex') === ref.sha256;
      });
      if (exact) record(ref, 'success');
    }
  }
}

/** Called only for the actual Story verifier return. The signed images are available evidence, not proof of viewing. */
export function storyReviewAccessForInvocation(request: SessionExecutionRequest, sessionId: string | undefined, raw: string,
  actualArgv?: readonly string[]): StoryReviewAccess | undefined {
  const { context } = request;
  if (context.phase !== 'design-publication-verifier' || request.write_boundary?.executionRole !== 'verifier') return undefined;
  const signedImages = [...context.workInput?.material.imageInputs ?? []];
  const capability = storyReviewCapability(context.adapter, context.adapterModel);
  const images = new Map<string, ImageAccess>();
  const facts: StoryReviewAccess = { capability, signedImages, images: [] };
  if (!signedImages.length || !sessionId) return facts;
  const records = raw.split(/\r?\n/).flatMap(line => {
    const envelope = parseEnvelopeLine(line);
    return envelope ? [envelope] : [];
  });
  const sessions = new Set(records.flatMap(row => {
    const id = extractProviderSessionId(row, context.adapter);
    return id ? [id] : [];
  }));
  if (sessions.size !== 1 || !sessions.has(sessionId)) return facts;
  const flag = context.adapter === 'codex' ? '--image' : context.adapter === 'opencode' ? '--file' : undefined;
  if (actualArgv && flag) {
    for (const ref of signedImages) {
      if (currentImage(context, ref) && actualArgv.some((arg, index) => arg === flag
        && signedImage(context, [ref], actualArgv[index + 1]) === ref)) {
        images.set(ref.path, { ...ref, read: 'success', source: 'native-input' });
      }
    }
  }
  const record = (ref: HandoffReference, read: ImageAccess['read']) => images.set(ref.path, { ...ref, read, source: 'native-read' });
  if (context.adapter === 'deepseek-harness') dshReads(context, signedImages, sessionId, records, record);
  if (context.adapter === 'claude' || context.adapter === 'codeagent') claudeReads(context, signedImages, records, record);
  return { ...facts, images: [...images.values()] };
}
