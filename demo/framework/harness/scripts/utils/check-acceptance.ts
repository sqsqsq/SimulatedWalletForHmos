// ============================================================================
// check-acceptance.ts — acceptance.yaml 结构级门禁（多阶段复用）
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import type { CheckContext, CheckResult } from './types';
import { ACCEPTANCE_ID_PATTERN, inspectAcceptanceItem, inspectPerformanceItem } from './design-content-checks';
import {
  VALID_UT_LAYERS,
  acceptanceYamlRel,
  acceptanceYamlPath,
  collectDeviceScopeIds,
  hasNonEmptyFocus,
  isDeviceUtLayer,
  isUnitUtLayer,
  legacyDeviceTestingTodoPath,
  legacyTodoFileExists,
  normalizeUtLayer,
} from './acceptance-layering';

/**
 * e9d4b7a3 t2：acceptance 侧 AC/BD id **词法 SSOT**（全匹配=合法 id）——AC-N 与泛化
 * AC-GN 同一词法（BD 同构）。所有"行内 AC 引用解析"的承载点必须以本词法为唯一
 * 依据（p0-semantic-gates 曾自写 `/AC-\d+/gi` 第二套规则 → AC-G* 恒报零覆盖）。
 */
export { ACCEPTANCE_ID_PATTERN } from './design-content-checks';

/**
 * e9d4b7a3 t2：从任意文本做**包含匹配**提取行内 AC/BD 引用（test-plan 用例行/正文），
 * 同一词法归一大写去重。\d 界外不做 \w 粘连判定——AC-G1:138 这类即按 token 提取。
 */
export function extractAcceptanceIdRefs(text: string): string[] {
  const out: string[] = [];
  const re = /(?:AC|BD)-[A-Z]*\d+|NFR-[A-Z0-9]+(?:[-_][A-Z0-9]+)*/gi;
  for (const m of text.matchAll(re)) {
    const token = m[0].toUpperCase();
    if (ACCEPTANCE_ID_PATTERN.test(token) || /^NFR-[A-Z0-9]+(?:[-_][A-Z0-9]+)*$/.test(token)) out.push(token);
  }
  return [...new Set(out)];
}

// 与各 phase checker 的 ruleDesc 签名对齐（section 为 phase-rules YAML 桶名）
type RuleDescFn = (ctx: CheckContext, section: string, id: string) => string;

function nonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.trim().length > 0;
}

export function checkAcceptanceYamlPresent(
  ctx: CheckContext,
  ruleDesc: RuleDescFn,
): CheckResult[] {
  const id = 'acceptance_yaml_present';
  const rel = acceptanceYamlRel(ctx.projectRoot, ctx.feature);
  if (!ctx.featureSpec.acceptance) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'FAIL',
      details: `${rel} 不存在或无法解析。`,
      suggestion: '按 spec §6 从 spec 提取 acceptance.yaml（含 ut_layer / ut_focus / device_focus）。',
    }];
  }
  if (!ctx.resolvedInputs?.artifacts['acceptance@1'] && !fs.existsSync(acceptanceYamlPath(ctx.projectRoot, ctx.feature))) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'FAIL',
      details: `磁盘上缺少 ${rel}。`,
    }];
  }
  return [{
    id,
    category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', id),
    severity: 'BLOCKER',
    status: 'PASS',
    details: `${rel} 已存在。`,
  }];
}

export function checkAcceptanceUtLayerComplete(
  ctx: CheckContext,
  ruleDesc: RuleDescFn,
): CheckResult[] {
  const id = 'acceptance_ut_layer_complete';
  const acceptance = ctx.featureSpec.acceptance;
  if (!acceptance) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'SKIP',
      details: 'acceptance.yaml 不可用。',
    }];
  }

  const issues: string[] = [];
  for (const c of acceptance.criteria ?? []) {
    const layer = normalizeUtLayer(c.ut_layer);
    if (!layer) {
      issues.push(`${c.id}: ut_layer 非法或缺失（允许：${VALID_UT_LAYERS.join(', ')}）`);
    }
  }
  for (const b of acceptance.boundaries ?? []) {
    const layer = normalizeUtLayer(b.ut_layer);
    if (!layer) {
      issues.push(`${b.id}: ut_layer 非法或缺失（允许：${VALID_UT_LAYERS.join(', ')}）`);
    }
  }
  for (const item of acceptance.performance ?? []) {
    if (item.ut_layer !== undefined && !normalizeUtLayer(item.ut_layer)) issues.push(`${item.id}: performance ut_layer 非法`);
    if (isDeviceUtLayer(item.ut_layer) && !nonEmptyString(item.device_focus)) issues.push(`${item.id}: device/both performance 缺 device_focus`);
  }

  if (issues.length > 0) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'FAIL',
      details: `${issues.length} 条 ut_layer 不合规：\n${issues.slice(0, 15).join('\n')}`,
    }];
  }

  return [{
    id,
    category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', id),
    severity: 'BLOCKER',
    status: 'PASS',
    details: `全部 ${(acceptance.criteria?.length ?? 0) + (acceptance.boundaries?.length ?? 0)} 条 AC/BD 均有合法 ut_layer。`,
  }];
}

export function acceptanceUnitDeviceFocusConflict(itemId: string, utLayer: string | undefined, deviceFocus: unknown): string | undefined {
  if (normalizeUtLayer(utLayer) === 'unit' && typeof deviceFocus === 'string' && hasNonEmptyFocus(deviceFocus)) {
    return `${itemId}: ut_layer=unit 不应填写 device_focus`;
  }
}

export function checkAcceptanceDeviceFocusPresent(
  ctx: CheckContext,
  ruleDesc: RuleDescFn,
): CheckResult[] {
  const id = 'acceptance_device_focus_present';
  const acceptance = ctx.featureSpec.acceptance;
  if (!acceptance) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'SKIP',
      details: 'acceptance.yaml 不可用。',
    }];
  }

  const missing: string[] = [];
  const unitOnlyDeviceFocus: string[] = [];

  const scan = (
    itemId: string,
    utLayer: string | undefined,
    utFocus?: string,
    deviceFocus?: string,
  ) => {
    const layer = normalizeUtLayer(utLayer);
    const conflict = acceptanceUnitDeviceFocusConflict(itemId, utLayer, deviceFocus);
    if (conflict) unitOnlyDeviceFocus.push(conflict);
    if (isDeviceUtLayer(utLayer) && !hasNonEmptyFocus(deviceFocus)) {
      missing.push(`${itemId} (ut_layer=${utLayer ?? '?'})`);
    }
    if (layer === 'both') {
      if (!hasNonEmptyFocus(utFocus)) {
        missing.push(`${itemId}: ut_layer=both 缺少 ut_focus`);
      }
      if (!hasNonEmptyFocus(deviceFocus)) {
        missing.push(`${itemId}: ut_layer=both 缺少 device_focus`);
      }
    }
    if (isUnitUtLayer(utLayer) && layer !== 'both' && !hasNonEmptyFocus(utFocus)) {
      missing.push(`${itemId}: ut_layer=${layer ?? 'unit(默认)'} 缺少 ut_focus`);
    }
  };

  for (const c of acceptance.criteria ?? []) {
    scan(c.id, c.ut_layer, c.ut_focus, (c as { device_focus?: string }).device_focus);
  }
  for (const b of acceptance.boundaries ?? []) {
    scan(b.id, b.ut_layer, b.ut_focus, (b as { device_focus?: string }).device_focus);
  }

  const allIssues = [...unitOnlyDeviceFocus, ...missing];
  if (allIssues.length > 0) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'BLOCKER',
      status: 'FAIL',
      details: `${allIssues.length} 条 device_focus / ut_focus 不合规：\n${allIssues.slice(0, 15).join('\n')}`,
      suggestion:
        'ut_layer=device|both 必填 device_focus；both 须同时填写 ut_focus 与 device_focus（禁止混写在单段 ut_focus）。',
    }];
  }

  const deviceCount = collectDeviceScopeIds(acceptance).length;
  return [{
    id,
    category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', id),
    severity: 'BLOCKER',
    status: 'PASS',
    details: `device/both 共 ${deviceCount} 条均已声明 device_focus（及 both 的 ut_focus）。`,
  }];
}

/** 过渡期：仍存在 legacy todo 且无完整 device_focus 时 WARN */
export function checkLegacyDeviceTestingTodoDeprecation(
  ctx: CheckContext,
  ruleDesc: RuleDescFn,
): CheckResult[] {
  const id = 'legacy_device_testing_todo_deprecated';
  const acceptance = ctx.featureSpec.acceptance;
  if (!acceptance) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'MINOR',
      status: 'SKIP',
      details: 'acceptance.yaml 不可用。',
    }];
  }

  if (!legacyTodoFileExists(ctx.projectRoot, ctx.feature)) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'MINOR',
      status: 'PASS',
      details: '未检测到 legacy device-testing-todo.md。',
    }];
  }

  const relTodo = path.relative(ctx.projectRoot, legacyDeviceTestingTodoPath(ctx.projectRoot, ctx.feature)).replace(/\\/g, '/');
  const deviceIds = collectDeviceScopeIds(acceptance);
  const missingFocus = deviceIds.filter(id => {
    const c = acceptance.criteria?.find(x => x.id === id);
    const b = acceptance.boundaries?.find(x => x.id === id);
    const item = c ?? b;
    if (!item) return false;
    return !hasNonEmptyFocus((item as { device_focus?: string }).device_focus);
  });

  if (missingFocus.length > 0) {
    return [{
      id,
      category: 'structure',
      description: ruleDesc(ctx, 'structure_checks', id),
      severity: 'MINOR',
      status: 'WARN',
      details:
        `仍存在 ${relTodo}，且 ${missingFocus.length} 条 device 层 AC/BD 尚未在 acceptance.yaml 填写 device_focus。\n` +
        'Framework 已废弃 todo 交接物：请将真机要点写入 acceptance.yaml > device_focus 后删除 todo。',
      suggestion: `待迁移 id 示例：${missingFocus.slice(0, 8).join(', ')}`,
    }];
  }

  return [{
    id,
    category: 'structure',
    description: ruleDesc(ctx, 'structure_checks', id),
    severity: 'MINOR',
    status: 'WARN',
    details:
      `仍存在 ${relTodo}，但 acceptance.yaml 已具备 device_focus。请删除 legacy 文件以免 AI 误读双源清单。`,
  }];
}

/** Shared content checks for typed design inputs and their projected counterparts. */
export function acceptanceLinkedUseCaseFailure(
  item: { id: string; linked_flow?: string; linked_branch?: string; ut_layer?: string },
  resolve: (id: string) => { branches: readonly { id: string }[] } | undefined,
): string | undefined {
  if (!item.linked_flow || !isUnitUtLayer(item.ut_layer)) return undefined;
  const flow = resolve(item.linked_flow);
  if (!flow || (item.linked_branch && !flow.branches.some(branch => branch.id === item.linked_branch))) {
    return `${item.id}: linked_flow/linked_branch 无法解析（${item.linked_flow}${item.linked_branch ? '/' + item.linked_branch : ''}）`;
  }
}

export function checkAcceptanceLinkedUseCases(ctx: CheckContext): CheckResult[] {
  const issues: string[] = [];
  for (const item of [...(ctx.featureSpec.acceptance?.criteria ?? []), ...(ctx.featureSpec.acceptance?.boundaries ?? [])]) {
    const failure = acceptanceLinkedUseCaseFailure(item, id => ctx.featureSpec.useCases?.use_cases.find(flow => flow.id === id));
    if (failure) issues.push(failure);
  }
  return [{ id: 'acceptance_use_cases_resolvable', description: '验收指向真实用例与分支', category: 'structure', severity: 'BLOCKER', status: issues.length ? 'FAIL' : 'PASS', details: issues.join('; ') || '验收用例引用可解析' }];
}

export function checkAcceptanceContent(ctx: CheckContext): CheckResult[] {
  const acceptance = ctx.featureSpec.acceptance;
  const issues: string[] = [];
  if (!acceptance?.criteria?.length) issues.push('criteria 缺少真实验收条目');
  const ids = new Set<string>();
  for (const { item, criterion } of [...(acceptance?.criteria ?? []).map(item => ({ item, criterion: true })), ...(acceptance?.boundaries ?? []).map(item => ({ item, criterion: false }))]) {
    const content = inspectAcceptanceItem(item, criterion, '');
    const id = item && typeof item.id === 'string' ? item.id.toUpperCase() : '';
    if (ACCEPTANCE_ID_PATTERN.test(id) && ids.has(id)) issues.push(`${item.id}: 验收 ID 非法或重复`);
    ids.add(id);
    issues.push(...content.map(issue => issue.message));
  }
  for (const item of acceptance?.performance ?? []) {
    const content = inspectPerformanceItem(item, '');
    const consumerError = content.find(issue => issue.consumerError)?.consumerError;
    if (consumerError) throw new TypeError(consumerError);
    issues.push(...content.map(issue => issue.message));
  }
  return [{ id: 'acceptance_content_complete', category: 'structure', severity: 'BLOCKER', description: '验收内容可执行且有精确预期', status: issues.length ? 'FAIL' : 'PASS', details: issues.join('; ') || '验收内容完整' }];
}

export function runAcceptanceYamlStructureChecks(
  ctx: CheckContext,
  ruleDesc: RuleDescFn,
): CheckResult[] {
  const results: CheckResult[] = [];
  results.push(...checkAcceptanceYamlPresent(ctx, ruleDesc));
  if (!ctx.featureSpec.acceptance) return results;
  if (ctx.resolvedInputs) {
    results.push(...checkAcceptanceContent(ctx));
    if (results.some(check => check.status === 'FAIL')) return results;
  }
  results.push(...checkAcceptanceUtLayerComplete(ctx, ruleDesc));
  results.push(...checkAcceptanceDeviceFocusPresent(ctx, ruleDesc));
  results.push(...checkLegacyDeviceTestingTodoDeprecation(ctx, ruleDesc));
  return results;
}

/** option_a（L3 不可测）：对应 acceptance 条目须声明非空 device_focus */
export function acceptanceHasDeviceFocusRef(
  acceptance: NonNullable<CheckContext['featureSpec']['acceptance']>,
  acceptanceId: string,
): boolean {
  const needle = acceptanceId.trim();
  for (const c of acceptance.criteria ?? []) {
    if (c.id === needle && hasNonEmptyFocus((c as { device_focus?: string }).device_focus)) return true;
  }
  for (const b of acceptance.boundaries ?? []) {
    if (b.id === needle && hasNonEmptyFocus((b as { device_focus?: string }).device_focus)) return true;
  }
  return false;
}
