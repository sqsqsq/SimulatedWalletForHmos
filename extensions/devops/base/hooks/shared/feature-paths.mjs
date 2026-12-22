/**
 * 按单定位与原生 CU 身份解析 —— 单向依赖 `./paths.mjs` 与 `./framework-access.mjs`。
 *
 * 普通单按目标工程 `framework.config.json` 定位；`cu-` 施工单位经宿主只读接点取得权威物理目录。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { featureIdentity } from './framework-access.mjs';
import {
  CU_PREFIX, isSystemRequirement, isValidFeatureId, readConfig, relDisplay, resolveAuthorizedPath,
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
  const ident = featureIdentity(projectRoot, feature);
  if (ident.status !== 'ok' || !ident.dir) {
    const why = ident.issues?.map(i => i.message).join('；');
    throw new Error(`Feature ${feature} 的原生身份认不出${why ? `（${why}）` : ''}`);
  }
  return ident.dir;
}

/**
 * 解析本次实际业务根与读写边界：将实际业务根（受管 `output_root` / `material_dir` 或独立 Feature 目录）与原单号分开。
 * 直接微型单可落在请求报告下，不强拼 Feature 目录；所有结果均经 `resolveAuthorizedPath` 校验防逃逸。
 */
export function resolveBusinessRoot(projectRoot, { feature = null, outputRoot = null, materialDir = null, allowedRoots = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const bounds = allowedRoots?.length ? allowedRoots : [root];
  if (materialDir) {
    const abs = resolveAuthorizedPath(root, bounds, materialDir);
    return { root, kind: 'material_dir', feature: feature || null, businessRoot: abs, businessRel: relDisplay(root, abs) };
  }
  if (outputRoot) {
    const abs = resolveAuthorizedPath(root, bounds, outputRoot);
    return { root, kind: 'output_root', feature: feature || null, businessRoot: abs, businessRel: relDisplay(root, abs) };
  }
  if (!isValidFeatureId(feature)) {
    throw new Error(`无效需求编号「${feature ?? ''}」：请提供合法单号或显式 outputRoot / materialDir`);
  }
  const abs = resolveAuthorizedPath(root, bounds, featureRoot(root, feature));
  return { root, kind: 'feature', feature, businessRoot: abs, businessRel: relDisplay(root, abs) };
}

/**
 * 解析 `story-cli init` 的来源与批次目标：区分可续办单号、显式 `--source-dir` 与仅目录取件（支持含空格目录）。
 * 目录名不能直接作单号且未提供 `--out` 时，在写前报错并给出可用 `--source-dir` 命令，不伪造虚假可续办单号。
 */
export function resolveInitTarget(projectRoot, { locator = '', sourceDir = null, outDir = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  const rawLocator = String(locator ?? '').trim();
  const rawSourceDir = sourceDir ? String(sourceDir).trim() : null;
  const rawOutDir = outDir ? String(outDir).trim() : null;
  if (!rawLocator && !rawSourceDir) {
    throw new Error('请指定需求编号或现有本地材料目录');
  }
  const looksLikePath = Boolean(rawLocator && (/[\\/]/.test(rawLocator) || /\s/.test(rawLocator)));
  const existingLocal = Boolean(rawLocator && !isSystemRequirement(rawLocator) && fs.existsSync(path.resolve(root, rawLocator)));
  const effectiveSourceDir = rawSourceDir || ((looksLikePath || existingLocal) ? rawLocator : null);
  const directoryOnly = Boolean(effectiveSourceDir && !rawSourceDir);

  let feature = null;
  if (!directoryOnly) {
    if (!isValidFeatureId(rawLocator)) {
      throw new Error(`无效需求编号「${rawLocator}」：请使用字母数字开头的单号（可含 _ . -），如：story-cli init <单号> --source-dir "${effectiveSourceDir || rawLocator}"`);
    }
    feature = rawLocator;
  } else if (!rawOutDir) {
    throw new Error(
      `仅指定目录「${effectiveSourceDir}」时不能以目录名推断单号，请用 --out <批次目录> 指定落点，或提供显式单号配合 --source-dir（例如：story-cli init <单号> --source-dir "${effectiveSourceDir}"）`,
    );
  }

  const resolvedSourceAbs = effectiveSourceDir ? resolveAuthorizedPath(root, [root], effectiveSourceDir) : null;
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
    locator: rawLocator || effectiveSourceDir,
    feature,
    resumableFeature: feature,
    directoryOnly,
    kind: resolvedSourceAbs ? 'local' : 'auto',
    sourceDir: resolvedSourceAbs,
    destDir: destAbs,
  };
}

/** 按目标工程 `framework.config.json` 解析需求/Story 常用路径集合（不含写副作用）。 */
export function resolveProjectPaths(projectRoot, feature, { outputRoot = null } = {}) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features', extensionDir = 'doc/extensions', configError = null;
  const cfgPath = path.join(root, 'framework.config.json');
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const clean = s => s.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) featuresDir = clean(cfg.paths.features_dir);
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) extensionDir = clean(cfg.paths.extension_dir);
    } catch (e) {
      configError = String(e?.message ?? e);
    }
  }
  const featDir = outputRoot
    ? resolveAuthorizedPath(root, [root], outputRoot)
    : featureRoot(root, feature);
  const fRel = relDisplay(root, featDir);
  const srcDir = path.join(featDir, 'AR', 'story-src');
  return {
    root, feature, source: isSystemRequirement(feature) ? 'system' : 'local', featuresDir, extensionDir,
    cliCommand: `node ${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`,
    configError, featureRel: fRel, featureRoot: featDir, outputRoot: featDir, srcDir,
    inboxDir: path.join(featDir, 'inbox'), inboxReadmePath: path.join(featDir, 'inbox', 'README.md'),
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'), materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'), fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featDir, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featDir, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featDir, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featDir, 'AR', 'story.md'), publishPath: path.join(srcDir, 'publish.json'),
  };
}
