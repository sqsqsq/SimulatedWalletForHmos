import * as path from 'node:path';
import { stableStringify } from '../../../harness/scripts/utils/evidence-bytes';
import type { StepResultV1 } from '../../../harness/scripts/utils/hylyre-result-protocol';
import { normalizePlannedStep } from '../../../harness/scripts/utils/planned-step-normalizer';

// These are the serialized echo rules in Hylyre 0.6.2 scenario/results.py. A redacted
// echo cannot distinguish private values. The v1 selector request retains public identity.
const structuredFields = new Set(['by_id', 'by_key', 'id', 'key', 'selected_id', 'bounds', 'fragment_bounds']);
const maskedFields = new Set(['text', 'value', 'instruction', 'answer', 'expected', 'actual']);
const privateField = /password|passwd|secret|token|account|amount|phone|card|id_number|expected_text|actual_text|event_text|input_value|by_text|by_value|error|notes/u;
const privateText = [
  /(?:account|账号|amount|金额|余额|phone|手机号|card|卡号|token|secret|password)\s*[:=：]\s*[^,;，；\s)]+/giu,
  /(?:by_text|text|value|instruction|expected|actual)\s*[:=：]\s*(['"])(.*?)\1/giu,
  /(['"])(?:by_text|text|value|instruction|expected|actual)\1\s*:\s*(['"])(.*?)\2/giu,
  /(?<![\p{L}\p{N}_])[¥￥$]\s*[0-9][0-9,]*(?:\.[0-9]+)?/gu,
  /(?<![\p{L}\p{N}_])[0-9][0-9,]{5,}(?![\p{L}\p{N}_])/gu,
];

const isRecord = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value);
const redactText = (text: string) => privateText.reduce((safe, rule) => safe.replace(rule, '[REDACTED]'), text);

function redactStepEcho(value: unknown, key = ''): unknown {
  const field = key.toLowerCase();
  const structured = structuredFields.has(field);
  if (structured && (value === null || typeof value === 'string')) return value;
  if (maskedFields.has(field) || privateField.test(field)) return '[REDACTED]';
  if (Array.isArray(value)) return value.map(item => redactStepEcho(item, structured ? '' : key));
  if (isRecord(value)) return Object.fromEntries(Object.entries(value).map(([name, item]) => [name, redactStepEcho(item, name)]));
  return typeof value === 'string' ? redactText(value) : value;
}

const assertions: Record<string, string> = { wait_for: 'presence', wait_gone: 'absence', assert_toast: 'toast' };
const screenActions = new Set(['touch', 'input', 'clear_text', 'set_checked', 'move_cursor', 'back', 'home',
  'swipe', 'scroll', 'scroll_to', 'drag', 'slide', 'fling', 'pinch_in', 'pinch_out', 'two_finger_swipe',
  'multi_finger_touch', 'gesture', 'press_key', 'press_combination_key', 'stop_app', 'clear_app']);
const selectorKeys = ['by_id', 'by_key', 'by_text', 'by_type'];
const selectorConstraints = ['scope', 'within', 'below', 'above', 'after', 'before', 'all', 'index', 'visible', 'clickable', 'enabled', 'scrollable', 'checked', 'checkable', 'focused'];
const predicateKeys = [...selectorKeys, ...selectorConstraints];
const directSelectors = new Set(['touch', 'wait_for', 'wait_gone', 'scroll_to']);
const nestedSelectors: Record<string, string[]> = {
  swipe: ['area'], scroll: ['at'], drag: ['area', 'start', 'end'], slide: ['area', 'start', 'end'],
  two_finger_swipe: ['area', 'start1', 'end1', 'start2', 'end2'],
  get_component_property: ['target'], clear_text: ['target'], set_checked: ['target'],
};

function observedSelectorInput(kind: string, body: Record<string, unknown>) {
  if (directSelectors.has(kind)) return body;
  if (kind === 'input') return isRecord(body.into) ? body.into : body;
  const targets: unknown[] = (nestedSelectors[kind] ?? ['area']).map(key => body[key]);
  if (kind === 'multi_finger_touch' && Array.isArray(body.points)) targets.push(...body.points);
  if (kind === 'gesture' && Array.isArray(body.fingers)) {
    for (const finger of body.fingers) if (isRecord(finger) && Array.isArray(finger.points)) targets.push(...finger.points);
  }
  // Common operations record the last resolved predicate. Coordinate endpoints have no selector request.
  return targets.filter(isRecord).reverse().find(target => predicateKeys.some(key => target[key] != null));
}

export function lastScreenAction(steps: ReadonlyArray<Record<string, unknown>>) {
  for (let index = steps.length - 1; index >= 0; index--) {
    const { kind, body, selector } = normalizePlannedStep(steps[index]);
    if (!screenActions.has(kind)) continue;
    const target = selector ? `${selector.kind}=${selector.value}`
      : kind === 'touch' && body.x != null && body.y != null ? `(${body.x}, ${body.y})`
        : [body.key, body.key_code, body.direction].filter(value => typeof value === 'string' || typeof value === 'number').join(' ') || undefined;
    return { step: index + 1, operation: kind, ...(target ? { target } : {}) };
  }
}

export function nativeRequestUiTreeUnavailable(step: StepResultV1): boolean {
  const { outcome } = step;
  return step.device_session === true && step.selector === null && outcome.status === 'failed' && !outcome.observation
    && outcome.failure.domain === 'internal' && outcome.failure.code === 'internal.unexpected_exception'
    && outcome.failure.facts?.exception_type === 'HypiumOperationFailError'
    && !!step.diagnostic?.includes('Fail to pull uitree');
}

export function matchesNativeRequestStep(planned: Record<string, unknown>, echo: unknown, step: StepResultV1): boolean {
  const { kind, body, role } = normalizePlannedStep(planned);
  if (!kind || step.kind !== kind || step.role !== role || stableStringify(redactStepEcho(planned)) !== stableStringify(echo)) return false;
  if (step.outcome.status === 'passed') {
    const observed = step.outcome.observation;
    if (role === 'action' ? observed.kind !== 'action' || observed.operation !== kind || observed.performed !== true
      : observed.kind !== 'assertion' || observed.assertion_type !== assertions[kind]) return false;
  }
  const predicate = observedSelectorInput(kind, body);
  if (!predicate || kind === 'touch' && predicate.x != null && predicate.y != null) return true;
  const [primary, ...additional] = selectorKeys.filter(key => predicate[key] != null);
  const constraints = Object.fromEntries(selectorConstraints.filter(key => predicate[key] != null).map(key => [key, predicate[key]]));
  if (!primary && !Object.keys(constraints).length) return true;
  const request = step.selector?.request;
  const noNativeTarget = !request || request.kind === 'composite' && request.value === null && request.match == null
    && !Object.keys(request.constraints ?? {}).length;
  if (noNativeTarget) {
    if (step.outcome.status === 'passed') return false;
    if (nativeRequestUiTreeUnavailable(step)) return true;
    // A non-executed tail row claims no target observation. A failed dispatch can use the signed echo
    // only if its predicate survived redaction. Hylyre's exception adapter may omit a nested predicate.
    if (step.device_session !== true && (step.outcome.status === 'blocked' || step.outcome.status === 'skipped')) return true;
    const plannedTarget = { ...constraints, ...Object.fromEntries([primary, ...additional].filter(Boolean).map(key => [key, predicate[key]])) };
    return stableStringify(plannedTarget) === stableStringify(redactStepEcho(plannedTarget));
  }
  const composite = !primary || additional.length > 0 || Object.keys(constraints).length > 0;
  if (composite && primary) Object.assign(constraints, Object.fromEntries(additional.map(key => [key, predicate[key]])), { primary });
  const value = primary ? String(predicate[primary]) : null;
  const safeValue = primary === 'by_text' && value !== null ? redactText(value) : value;
  const match = (item: unknown) => typeof item === 'string' ? item.trim().toLowerCase() : 'contains';
  return request.kind === (composite ? 'composite' : primary) && request.value === safeValue && match(request.match) === match(predicate.match)
    && stableStringify(request.constraints ?? {}) === stableStringify(redactStepEcho(constraints));
}

/** A copied case still names its original run. Verify that run's command and frozen step input before reuse. */
export function matchesNativeCaseOriginal(reportsBase: string, caseDir: string, planned: readonly unknown[],
  frozenSteps: unknown, meta: Record<string, unknown>, log: string): boolean {
  if (meta.run_mode !== 'steps_file' || typeof meta.steps_file_path !== 'string' || typeof meta.command !== 'string'
    || typeof meta.log_path !== 'string' || stableStringify(frozenSteps) !== stableStringify(planned)) return false;
  const stepsFile = meta.steps_file_path;
  const [stamp, leg, ...relative] = path.relative(reportsBase, stepsFile).split(path.sep);
  if (!path.isAbsolute(stepsFile) || !stamp || stamp === '..' || leg !== 'hylyre' || relative.join('/') !== `${caseDir}/request-steps.json`
    || path.relative(path.dirname(stepsFile), meta.log_path) !== 'device-test-run.log') return false;
  const commandMarker = ' -m hylyre run --steps-file ';
  const commands = log.split(/\r?\n/u).filter(line => line.startsWith('$ ') && line.includes(commandMarker));
  const actualArgs = meta.command.split(commandMarker);
  return commands.length === 1 && commands[0] === '$ ' + meta.command && actualArgs.length === 2
    && actualArgs[1].startsWith(stepsFile + ' --') && !actualArgs[1].slice(stepsFile.length).includes(' --steps-file ');
}
