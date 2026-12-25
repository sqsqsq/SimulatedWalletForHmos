/**
 * 按单定位与原生 CU 身份解析 —— 单向依赖 `./paths.mjs` 与 `./framework-access.mjs`。
 *
 * 普通单按目标工程 `framework.config.json` 定位；`cu-` 施工单位经宿主只读接点取得权威物理目录。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { readFeature } from './framework-access.mjs';
import {
  CU_PREFIX, enterpriseUnavailable, isValidFeatureId, readConfig, relDisplay, resolveAuthorizedPath, sourceOf, ticketOfDir,
} from './paths.mjs';

/**
 * 某个逻辑 Feature 的物理目录。施工单位（`cu-` 前缀）按原生身份解析到它的蓝图下；其余身份在原生规则里是
 * `paths.features_dir` 下的同名目录（`featureRelativePath` 原样返回），直接按配置取，不为此加载原生模块。
 * 施工单位身份认不出或原生读取 invalid 时立刻抛错，绝不回落默认目录或返回可写路径。
 */
export function featureRoot(projectRoot, feature) {
  if (!String(feature).startsWith(CU_PREFIX)) {
    const rel = readConfig(projectRoot)?.paths?.features_dir;
    const dir = typeof rel === 'string' && rel.trim() ? rel.trim() : 'doc/features';
    return path.join(projectRoot, ...dir.split(/[\\/]/).filter(Boolean), String(feature));
  }
  const { status, data, reason } = readFeature(projectRoot, feature);
  if (status !== 'ok' || !data?.dir) throw new Error(`施工单元 ${feature} 的正式绑定认不出（${reason ?? '宿主没有给出目录'}）`);
  return path.join(projectRoot, ...data.dir.split('/'));
}

/**
 * 解析 `story-cli init` 的来源与批次目标：区分可续办单号、显式 `--source-dir` 与仅目录取件（支持含空格目录）。
 * 目录恰好是某张单的单目录或收件箱时按那张单办，只是不联网。
 * 目录名不能直接作单号且未提供 `--out` 时，在写前报错并给出可用 `--source-dir` 命令，不伪造虚假可续办单号。
 */
export function resolveInitTarget(projectRoot, { locator = '', sourceDir = null, outDir = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const rawLocator = String(locator ?? '').trim().replace(/^local:/i, '');
  const rawSourceDir = sourceDir ? String(sourceDir).trim() : null;
  const rawOutDir = outDir ? String(outDir).trim() : null;
  if (!rawLocator && !rawSourceDir) {
    throw new Error('请指定需求编号或现有本地材料目录');
  }
  const looksLikePath = Boolean(rawLocator && (/[\\/]/.test(rawLocator) || /\s/.test(rawLocator)));
  let existingLocal = false;
  if (rawLocator && !rawSourceDir && !looksLikePath && fs.existsSync(path.resolve(root, rawLocator))) {
    const origin = sourceOf(root, rawLocator);
    if (origin.kind === 'unknown') throw new Error(`「${rawLocator}」既是现有目录又可能是单号：${enterpriseUnavailable(origin.reason)}`);
    existingLocal = origin.kind === 'local';
  }
  const effectiveSourceDir = rawSourceDir || ((looksLikePath || existingLocal) ? rawLocator : null);
  const resolvedSourceAbs = effectiveSourceDir ? resolveAuthorizedPath(root, [root], effectiveSourceDir) : null;
  const ticket = resolvedSourceAbs ? ticketOfDir(root, resolvedSourceAbs) : null;
  const alias = ticket && (!rawSourceDir || !rawLocator || rawLocator === ticket) ? ticket : null;
  const directoryOnly = Boolean(effectiveSourceDir && !rawSourceDir && !alias);

  let feature = null;
  if (alias) feature = alias;
  else if (!directoryOnly) {
    if (!isValidFeatureId(rawLocator)) {
      throw new Error(`无效需求编号「${rawLocator}」：请使用字母数字开头的单号（可含 _ . -），如：story-cli init <单号> --source-dir "${effectiveSourceDir || rawLocator}"`);
    }
    feature = rawLocator;
  } else if (!rawOutDir) {
    throw new Error(
      `仅指定目录「${effectiveSourceDir}」时不能以目录名推断单号，请用 --out <批次目录> 指定落点，或提供显式单号配合 --source-dir（例如：story-cli init <单号> --source-dir "${effectiveSourceDir}"）`,
    );
  }

  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  let destAbs;
  if (rawOutDir) {
    destAbs = resolveAuthorizedPath(root, [root], rawOutDir);
  } else {
    const home = resolveProjectPaths(root, feature).featureRoot;
    destAbs = resolveAuthorizedPath(root, [root], path.join(home, 'materials', `batch-${stamp}`));
  }
  return {
    root,
    locator: alias ?? (rawLocator || effectiveSourceDir),
    feature,
    resumableFeature: feature,
    directoryOnly,
    kind: resolvedSourceAbs ? 'local' : 'auto',
    sourceDir: alias ? null : resolvedSourceAbs,
    destDir: destAbs,
  };
}

/**
 * 一张单要用的路径，材料和稿件分开找。原件、取件留底、选用记录和正式设计始终在这张单自己的目录，取材动作也从那里读。
 * 稿件、图源、更新和归档记录跟着 `outputRoot`，没给就在同一个目录。稿件换了交付位置，材料仍在原处。
 */
export function resolveProjectPaths(projectRoot, feature, { outputRoot = null } = {}) {
  const root = path.resolve(projectRoot || '.'), materialRoot = featureRoot(root, feature);
  const home = outputRoot ? resolveAuthorizedPath(root, [root], outputRoot) : materialRoot, rel = relDisplay(root, home), srcDir = path.join(home, 'AR', 'story-src');
  return {
    root, feature,
    materialRoot, materialRel: relDisplay(root, materialRoot), materialsPath: path.join(materialRoot, 'AR', 'story-src', 'materials.json'),
    blueprintPath: path.join(materialRoot, 'blueprint', 'component-blueprint.yaml'),
    featureRoot: home, featureRel: rel, srcDir, storyPath: path.join(home, 'AR', 'story.md'),
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${rel}/AR/story-src/story-flow.json`,
  };
}
