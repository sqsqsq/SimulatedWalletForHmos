#!/usr/bin/env node
/**
 * Maison 3.1 原生外部取材动作（binding: `blueprint-fetch-source`, at: `component-design.before_source_binding@1`）。
 *
 * 协议（见 `demo/framework/harness/scripts/utils/design-source-acquisition.ts`、`design-extension-action.ts`、
 * `independent-request-observations.ts:513` 与 `hook-runner.mjs`）：
 * - 输入载荷：`{ project_root, plugin_id, locator, request_ref, blueprint_id, component_id, material_dir }`；
 * - 所有写入严格限定在宿主传入的 `material_dir` 内（经 `resolveAuthorizedPath` 强制约束）；
 * - 经 `materials.acquire` 取得原件并用 `docx-svg.py` 拆出可读 `.md` 与外置图片；
 * - `materialization` 指向 `material_dir` 下单一 `requirement-source-materialization@1` JSON 文件，其 `items[]` 仅登记可读正文；
 * - 抽出的图片等辅助件进入 `material_sources`，与 `materialization.items[].source_ref` 路径交集严格为空，原始 `.docx` 不冒充可读正文；
 * - 任一承载本单决定的可读非图片单件 > 262144 字节（256 KiB）或转换/读取失败时，严禁截断或拼空清单伪报 `success`，
 *   必须返回合法原生 `waiting`（`reason` 匹配 `^[a-z][a-z0-9_-]{0,63}$`，`unlock_condition` 单行脱敏 `<= 500` UTF-16 代码单元）；
 * - 仅在外部系统真实拉取时附带 `remote_baseline: { revision, sha256 }`（64 位小写 hex）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { atomicWriteJson, relDisplay, resolveAuthorizedPath } from '../shared/paths.mjs';
import { acquire } from '../../skills/story/scripts/core/materials.mjs';

export const MAX_READABLE_BYTES = 262144; // 256 KiB (aligned with Maison independent-request-observations.ts)
const REASON_RE = /^[a-z][a-z0-9_-]{0,63}$/;
const STABLE_ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;

function sanitizeUnlockCondition(text) {
  const cleaned = String(text ?? '')
    .replace(/[\x00-\x1f\x7f]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  const base = cleaned || '请补全或修正本单来源材料后继续原请求。';
  return base.length <= 500 ? base : `${base.slice(0, 497)}...`;
}

function makeWaiting(reason, unlockCondition, extra = null) {
  const safeReason = REASON_RE.test(String(reason ?? '')) ? String(reason) : 'source_unavailable';
  const out = {
    status: 'waiting',
    reason: safeReason,
    unlock_condition: sanitizeUnlockCondition(unlockCondition),
  };
  if (safeReason === 'version_conflict' && extra?.remote_version) {
    out.remote_version = extra.remote_version;
  }
  return out;
}

function makeStableItemId(item, index, used) {
  let raw = item.kind === 'system' && item.role && item.ticket
    ? `${item.role.toLowerCase()}-${item.ticket}`
    : `src-${index + 1}-${String(item.readable_sha256 || '').slice(0, 8) || 'item'}`;
  raw = raw.replace(/[^A-Za-z0-9._:-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '');
  if (!STABLE_ID_RE.test(raw)) raw = `item-${index + 1}`;
  let id = raw;
  let n = 2;
  while (used.has(id)) {
    id = `${raw}-${n}`;
    n += 1;
  }
  used.add(id);
  return id;
}

function resolveAcquireSource(ctx, projectRoot) {
  const locator = String(ctx?.locator ?? '').trim();
  const blueprintId = String(ctx?.blueprint_id ?? '').trim();
  if (!locator) {
    return { error: makeWaiting('missing_locator', '原请求缺少外部来源定位符 locator，请明确单号或本地来源路径后继续。') };
  }
  if (locator.startsWith('local:')) {
    const rel = locator.slice('local:'.length).trim();
    const abs = resolveAuthorizedPath(projectRoot, [projectRoot], rel);
    return { source: { projectRoot, feature: blueprintId || path.basename(abs), locator, kind: 'local', sourceDir: abs, allowNetwork: false } };
  }
  if (/^AR[A-Za-z0-9._-]*$/i.test(locator)) {
    return { source: { projectRoot, feature: locator, locator, kind: 'system', allowNetwork: true } };
  }
  // If locator resolves to an existing file/dir inside projectRoot, treat it as explicit local sourceDir; otherwise local feature inbox
  const maybeLocal = path.resolve(projectRoot, locator);
  if (fs.existsSync(maybeLocal)) {
    const checked = resolveAuthorizedPath(projectRoot, [projectRoot], maybeLocal);
    return { source: { projectRoot, feature: blueprintId || locator, locator, kind: 'local', sourceDir: checked, allowNetwork: false } };
  }
  return { source: { projectRoot, feature: locator, locator, kind: 'local', allowNetwork: false } };
}

export default async function fetchSource(ctx) {
  try {
    const projectRootRaw = String(ctx?.project_root ?? '').trim();
    const blueprintId = String(ctx?.blueprint_id ?? '').trim();
    const componentId = String(ctx?.component_id ?? '').trim();
    const materialDirRaw = String(ctx?.material_dir ?? '').trim();
    const pluginId = String(ctx?.plugin_id ?? 'devops').trim() || 'devops';
    if (!projectRootRaw || !blueprintId || !componentId || !materialDirRaw) {
      return makeWaiting(
        'invalid_action_input',
        '取材动作缺少必填字段（project_root / blueprint_id / component_id / material_dir），请由宿主规范签发后重试。',
      );
    }
    const projectRoot = path.resolve(projectRootRaw);
    const materialDirAbs = resolveAuthorizedPath(projectRoot, [projectRoot], materialDirRaw);
    fs.mkdirSync(materialDirAbs, { recursive: true });

    const resolved = resolveAcquireSource(ctx, projectRoot);
    if (resolved.error) return resolved.error;

    const batch = acquire(resolved.source, materialDirAbs, { allowedRoots: [materialDirAbs] });
    if (!batch.ok) {
      return makeWaiting(batch.reason || 'source_fetch_failed', batch.unlock_condition || '外部来源拉取失败，请核对单号与对接层后重试。', batch);
    }

    // 256 KiB & readability gate over every decision-bearing readable non-image item
    const unreadable = [];
    const oversized = [];
    const readableItems = [];
    for (const item of batch.items ?? []) {
      if (item.status !== 'ok' || !item.readable_path) {
        unreadable.push(`${item.origin}（${item.error || '无法提取可读正文'}）`);
        continue;
      }
      const abs = resolveAuthorizedPath(projectRoot, [materialDirAbs], item.readable_path);
      const size = fs.statSync(abs).size;
      if (size > MAX_READABLE_BYTES) {
        oversized.push(`${item.origin}（${size} 字节）`);
        continue;
      }
      readableItems.push({ ...item, actual_bytes: size });
    }

    if (oversized.length) {
      return makeWaiting(
        'source_too_large',
        `本单来源转换后仍超过独立预期的 256KiB 单文件上限（${oversized.join('；')}），无法核实其中验收条件；请提供完整可读拆分稿或待宿主放宽限制后续办。`,
      );
    }
    if (unreadable.length) {
      return makeWaiting(
        'source_unreadable',
        `本单来源无法提取完整可读正文（${unreadable.join('；')}），无法核实其中验收条件；请提供完整可读文本稿后续办。`,
      );
    }
    if (!readableItems.length) {
      return makeWaiting(
        'source_empty',
        '本次取材未取得任何可读需求正文，无法建立蓝图来源绑定；请核对单号或补充可读需求材料后续办。',
      );
    }

    const usedIds = new Set();
    const manifestItems = readableItems.map((item, idx) => {
      const itemId = makeStableItemId(item, idx, usedIds);
      const sourceRef = String(item.readable_path).replace(/\\/g, '/');
      const sourceSha = `sha256:${item.readable_sha256}`;
      const rev = typeof item.revision === 'string' && item.revision.trim() ? item.revision.trim() : null;
      const isDocx = String(item.original_path ?? '').toLowerCase().endsWith('.docx');
      const provenance = {
        source_kind: item.kind === 'system' ? (item.role === 'RR' ? 'product_requirement' : 'system_design') : 'product_requirement',
        source_ref: sourceRef,
        ...(rev ? { source_revision: rev } : {}),
        observed_at: batch.acquired_at,
        evidence_strength: item.kind === 'system' ? 'authoritative' : 'observed',
        extraction_method: isDocx ? 'docx-to-markdown' : (item.kind === 'system' ? 'requirement-system-fetch' : 'local-source-acquire'),
      };
      return {
        item_id: itemId,
        kind: 'requirement',
        source_ref: sourceRef,
        ...(rev ? { source_revision: rev } : {}),
        source_sha256: sourceSha,
        provenance,
        authority: {
          owner: item.kind === 'system' ? String(item.ticket || ctx.locator) : 'requirement-owner',
          formality: item.kind === 'system' ? 'formal_requirement' : 'unspecified',
        },
      };
    });

    const manifestAbs = resolveAuthorizedPath(
      projectRoot,
      [materialDirAbs],
      path.join(materialDirAbs, 'requirement-source-materialization.json'),
    );
    const manifestDoc = {
      artifact: 'requirement-source-materialization@1',
      blueprint_id: blueprintId,
      component_id: componentId,
      producer: {
        provider_id: STABLE_ID_RE.test(pluginId) ? pluginId : 'devops',
        materialized_at: batch.acquired_at,
      },
      items: manifestItems,
    };
    atomicWriteJson(manifestAbs, manifestDoc, { root: projectRoot, allowedRoots: [materialDirAbs] });

    // Strictly empty intersection between materialization.items[].source_ref (file part) and material_sources
    const itemRefFiles = new Set(manifestItems.map(it => it.source_ref.split('#')[0]));
    const auxSet = new Set();
    for (const img of batch.images ?? []) {
      const rel = String(img?.path ?? '').replace(/\\/g, '/');
      if (!rel || itemRefFiles.has(rel)) continue;
      const abs = resolveAuthorizedPath(projectRoot, [materialDirAbs], rel);
      if (fs.existsSync(abs) && fs.statSync(abs).isFile()) auxSet.add(relDisplay(projectRoot, abs));
    }
    const materialSources = [...auxSet].sort();

    const result = {
      status: 'success',
      materialization: relDisplay(projectRoot, manifestAbs),
      ...(materialSources.length ? { material_sources: materialSources } : {}),
      ...(batch.mode === 'system' && batch.remote_baseline ? { remote_baseline: batch.remote_baseline } : {}),
      ...(Array.isArray(batch.missing) && batch.missing.length ? { missing_materials: batch.missing } : {}),
    };
    return result;
  } catch (err) {
    return makeWaiting('source_acquisition_error', `来源取材执行异常：${String(err?.message ?? err)}`);
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const raw = fs.readFileSync(0, 'utf8');
  let ctx = {};
  try {
    ctx = JSON.parse(raw || '{}');
  } catch {
    process.stdout.write(`${JSON.stringify(makeWaiting('invalid_stdin_json', 'stdin 输入不是合法 JSON，请由宿主规范调用。'))}\n`);
    process.exit(0);
  }
  fetchSource(ctx).then((out) => {
    process.stdout.write(`${JSON.stringify(out)}\n`);
  }).catch((err) => {
    process.stdout.write(`${JSON.stringify(makeWaiting('source_acquisition_error', String(err?.message ?? err)))}\n`);
  });
}
