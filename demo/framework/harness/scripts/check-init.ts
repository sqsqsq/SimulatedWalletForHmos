// ============================================================================
// Init 阶段脚本 Harness — check-init.ts
// ============================================================================
// 作用对象: framework-init S1 探测体检（check-init 10 项）产物。
//
// 设计要点（v2.6 弱模型工作流强制门 · L2+）:
//   - 10 项 MISSING / EMPTY / POPULATED 判定全部由本脚本基于模板感知比对
//     与 fs.existsSync 计算，**AI 无任何自由度**；
//   - 文本模板项使用 EOL-aware 比对：仅 CRLF/LF 不同不算用户漂移；
//   - 双输出：
//       (a) JSON   → framework/harness/reports/_global/init/<timestamp>/
//                    check-init.json （机器读，供 S1 探测推策略）
//       (b) stdout → check-init 体检表（含 `update_policy` 列；#3 可按文件展开，总行数≥基线；
//                     AI 仅原样搬运）
//   - 由 PhaseChecker 接口对齐 harness-runner.ts 调度（与 catalog/glossary/
//     docs 三个全局阶段同型），不单独跑 main()。
//   - **只读 probe**：本脚本体检阶段零项目根写盘；mechanism sync / deprecated
//     cleanup 等副作用仅由 init-orchestrate S3 任务执行。宿主 SCM 配置
//     （`.gitignore` 等）既不读也不写——它不属于 Maison 契约（plan 33714d0c）。
//
// 元阶段三件套**刻意不对称**：
//   - 不接 verify-init.md（init 阶段 AI 语义审无可审）
//   - 不给 init 接 Stop hook（避免 hook 拦自己安装的循环依赖）
//   - 不写 init 完成回执模板（init 无 feature 维度，回执模板不匹配）
// ============================================================================

import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import * as YAML from 'yaml';

import { DEFAULT_PROJECT_PROFILE_SUB_VARIANT_DISPLAY, DEFAULT_PATHS as FRAMEWORK_DEFAULT_PATHS, readArchitectureDsl } from '../config';
import { frameworkLogicalRelPath } from '../repo-layout';
import { loadGoalCapability } from './utils/goal-adapter-capability';
import { mergeEntry, renderEntry } from './utils/managed-entry';
import {
  buildAgentsTemplateVars,
  legacyRenderEnvToTemplateVars,
  type LegacyRenderEnv,
  renderArchitectureRules,
  renderFromLegacyEnv,
} from './utils/template-renderer';
import {
  detectMissingBackfillFields,
  resolveProfileNameFromRaw,
  detectMissingConfirmFields,
  detectPendingMigrations,
  MissingFieldEntry,
  PendingConfirmEntry,
  PendingMigrationEntry,
} from './utils/config-field-merger';
import { loadLocalConfig } from './utils/framework-local-config';
import { computeHooksConfigFileUpsert, computeHooksConfigRemoval, extractNodeScriptPath } from './utils/hooks-config-upsert';
import { PhaseChecker, CheckContext, CheckResult } from './utils/types';
import {
  buildFrameworkIdentityResult,
  formatFrameworkPackageIdentity,
  type FrameworkPackageIdentity,
  readFrameworkPackageIdentity,
} from './utils/framework-integrity';
import {
  readAgentBundlePathsFromConfig,
  type ResolvedAgentBundlePaths,
} from './utils/agent-bundle-paths';
import { assertSafeProjectRelativePath, readGenericBundlePathsFromConfigPaths } from './utils/legacy-skill-bridge-cleanup';
import {
  listFrameworkBuiltinSkillDirs,
  materializeAgentBundleSkills,
  materializeInlineSkillMarkdown,
} from './utils/materialize-agent-bundle-skills';
import { isInsideProjectRoot } from './utils/project-relative-path';
import { resolveSkillPath } from './utils/resolve-skill-path';

// --------------------------------------------------------------------------
// 公共类型
// --------------------------------------------------------------------------

export type InspectionStatus = 'MISSING' | 'EMPTY' | 'POPULATED';
export type InitMode = 'create' | 'update';
export type AdapterUpdatePolicy = 'auto_overwrite' | 'prompt_if_changed';

export interface Inspection {
  index: number;                       // 1..10
  target_path: string;                 // 体检对象（相对实例工程根，POSIX 正斜杠）
  template_source: string | null;      // 第 2/3/4/7 项有值；其余为 null
  status: InspectionStatus;
  hash_template: string | null;        // sha256；非比对项为 null
  hash_target: string | null;
  diff_summary: string | null;         // POPULATED 项给前 50 行 unified-style diff
  planned_strategy: string;            // check-init 策略矩阵文案
  diagnosis: string;                   // 本行的诊断短句（写进 stdout 表）
  /** 体检第 3 项逐文件展开时：该模板文件所属 adapter 段的 update_policy；其余行为 null */
  update_policy?: AdapterUpdatePolicy | null;
  /**
   * 第 1 项专用：UPDATE 模式下 framework.config.json 缺失的白名单字段（点分路径）。
   * 来源：scripts/utils/config-field-merger.ts BACKFILL_FIELDS。
   * 当本字段非空时，S2/S3 应挂 `backfill-config` 任务并调用 merge-framework-config。
   * 推荐执行：`cd <repo-root> && node framework/harness/scripts/merge-framework-config.mjs --apply`（cwd 契约见 framework/skills/reference/harness-cli-cwd.md）。
   * CREATE 模式（cfg 不存在）或非 POPULATED 状态下为 null / 不设置。
   */
  missing_keys?: string[] | null;
  /**
   * 第 1 项专用：UPDATE 模式下待执行的 MIGRATION_RULES id 列表。
   * 来源：scripts/utils/config-field-merger.ts detectPendingMigrations。
   */
  migration_keys?: string[] | null;
  /**
   * 第 1 项专用：UPDATE 模式下待 CONFIRM pass 的 CONFIRM_FIELDS confirmKey 列表。
   * 来源：scripts/utils/config-field-merger.ts detectMissingConfirmFields。
   */
  confirm_keys?: string[] | null;
  /**
   * 第 1 项专用：须 Skill 交互修复的字段（project_name 缺失，或写了 architecture 但不完整/不合法）。
   * 与「文件空壳」类 EMPTY 不同：不得被 planner 当作 satisfied/skip。
   */
  config_user_required_gap?: boolean;
}

export interface CheckInitReport {
  schema_version: '1.1';
  mode: InitMode;
  adapter: string | null;
  inspections: Inspection[];
  blockers: string[];
  verdict: 'PASS' | 'FAIL';
  generated_at: string;
  /** t7（f3a8c6d2）：framework 发布包身份（valid/corrupt/absent；缺失字段显示 unknown） */
  framework_identity?: FrameworkPackageIdentity;
  /** init 通过后自动对齐 auto_overwrite 机制产物时的备份目录（相对实例根），无对齐时为 null */
  mechanism_backup_rel_dir?: string | null;
  mechanism_synced_files?: number;
  /** UPDATE 模式下 deprecated_artifacts backup_delete 记录 */
  deprecated_artifacts_cleaned?: Array<{
    path: string;
    action: string;
    reason: string;
    backup_path: string | null;
  }>;
}

// --------------------------------------------------------------------------
// 路径常量
// --------------------------------------------------------------------------

/**
 * frameworkRoot：从本脚本位置反推 framework/ 根。
 *   __dirname = framework/harness/scripts → ../.. = framework
 */
const FRAMEWORK_ROOT = path.resolve(__dirname, '..', '..');
const HARNESS_ROOT = path.resolve(__dirname, '..');

/** 与 framework/harness/config.ts DEFAULT_PATHS 完全一致；本脚本独立维护一份
 *  以确保 CREATE 模式下（无 framework.config.json）也能正常推 paths.* 默认值。
 */
const DEFAULT_PATHS = {
  features_dir: 'doc/features',
  module_catalog: 'doc/module-catalog.yaml',
  glossary: 'doc/glossary.yaml',
  glossary_seed: 'doc/glossary-seed.txt',
  architecture_md: 'doc/architecture.md',
  conventions: FRAMEWORK_DEFAULT_PATHS.conventions!,
} as const;

type TextArtifactCompareKind = 'byte_equal' | 'eol_only' | 'content_different';

interface TextArtifactComparison {
  kind: TextArtifactCompareKind;
  templateHash: string;
  targetHash: string;
  templateText: string;
  targetText: string;
}

// --------------------------------------------------------------------------
// 通用工具
// --------------------------------------------------------------------------

function sha256(buf: Buffer | string): string {
  const b = typeof buf === 'string' ? Buffer.from(buf, 'utf-8') : buf;
  return crypto.createHash('sha256').update(b).digest('hex');
}

function normalizeEol(text: string): string {
  return text.replace(/\r\n?/g, '\n');
}

function compareTextArtifact(template: Buffer | string, target: Buffer | string): TextArtifactComparison {
  const templateText = Buffer.isBuffer(template) ? template.toString('utf-8') : template;
  const targetText = Buffer.isBuffer(target) ? target.toString('utf-8') : target;
  const templateHash = sha256(templateText);
  const targetHash = sha256(targetText);
  let kind: TextArtifactCompareKind = 'content_different';
  if (templateHash === targetHash) {
    kind = 'byte_equal';
  } else if (normalizeEol(templateText) === normalizeEol(targetText)) {
    kind = 'eol_only';
  }
  return {
    kind,
    templateHash,
    targetHash,
    templateText,
    targetText,
  };
}

function eolOnlyDiffSummary(): string {
  return 'no content diff (EOL-only difference ignored)';
}

function safeReadBuffer(p: string): Buffer | null {
  try { return fs.readFileSync(p); } catch { return null; }
}

function safeReadText(p: string): string | null {
  try { return fs.readFileSync(p, 'utf-8'); } catch { return null; }
}

function existsAbs(p: string): boolean {
  try { fs.statSync(p); return true; } catch { return false; }
}

function isDir(p: string): boolean {
  try { return fs.statSync(p).isDirectory(); } catch { return false; }
}

function toPosix(p: string): string {
  return p.replace(/\\/g, '/');
}

function nowStamp(): string {
  // 形如 20260427T160500Z（UTC，文件系统安全，便于排序）
  return new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
}

/**
 * 极简 line-based diff 摘要（不是 LCS，但够给人看）。
 * 当 a/b 字节相等返回 'no diff'；否则返回前 maxLines 条不相同行（unified-ish 格式）。
 */
function unifiedDiffSummary(a: string, b: string, maxLines = 50): string {
  if (a === b) return 'no diff';
  const al = a.split(/\r?\n/);
  const bl = b.split(/\r?\n/);
  const out: string[] = [
    `--- template (${al.length} lines, sha256=${sha256(a).slice(0, 12)})`,
    `+++ target   (${bl.length} lines, sha256=${sha256(b).slice(0, 12)})`,
  ];
  let shown = 0;
  const maxLen = Math.max(al.length, bl.length);
  for (let i = 0; i < maxLen && shown < maxLines; i++) {
    const x = al[i] ?? '';
    const y = bl[i] ?? '';
    if (x !== y) {
      out.push(`@@ line ${i + 1} @@`);
      out.push(`- ${x}`);
      out.push(`+ ${y}`);
      shown += 3;
    }
  }
  if (shown >= maxLines) out.push('... (diff truncated to first 50 changed lines)');
  return out.join('\n');
}

// --------------------------------------------------------------------------
// framework.config.json 解析（独立于 framework/harness/config.ts，
// 因为后者会补结构默认值，会污染"是否真的已 init"的判定）
// --------------------------------------------------------------------------

interface RawFrameworkConfig {
  exists: boolean;
  parseable: boolean;
  parseError?: string;
  raw?: any;
  paths: typeof DEFAULT_PATHS & {
    state_file?: string;
    receipt_dir_pattern?: string;
  };
  /** 写了 architecture 但不完整/不合法时的原因；没写或有效时为 null。 */
  architectureError: string | null;
  agentAdapter: string | null;
  toolchainInstallPath: string | null;
  localDevecoInstallPath: string | null;
  /**
   * UPDATE 模式下：framework.config.json 中缺失的白名单字段（按 BACKFILL_FIELDS 顺序）。
   * CREATE 模式（exists=false / parseable=false）下为空数组。
   * 来源：scripts/utils/config-field-merger.ts detectMissingBackfillFields。
   */
  missingBackfillFields: MissingFieldEntry[];
  pendingMigrations: PendingMigrationEntry[];
  missingConfirmFields: PendingConfirmEntry[];
}

/** planned：还没写盘的配置；给了就按它读，磁盘内容不参与。 */
function loadRawFrameworkConfig(projectRoot: string, planned?: Record<string, unknown>): RawFrameworkConfig {
  const cfgPath = path.join(projectRoot, 'framework.config.json');
  const txt = planned ? JSON.stringify(planned) : safeReadText(cfgPath);
  if (txt === null) {
    return {
      exists: false,
      parseable: false,
      paths: { ...DEFAULT_PATHS },
      architectureError: null,
      agentAdapter: null,
      toolchainInstallPath: null,
      localDevecoInstallPath: null,
      missingBackfillFields: [],
      pendingMigrations: [],
      missingConfirmFields: [],
    };
  }
  let raw: any;
  try {
    raw = JSON.parse(txt);
  } catch (e) {
    return {
      exists: true,
      parseable: false,
      parseError: (e as Error).message,
      paths: { ...DEFAULT_PATHS },
      architectureError: null,
      agentAdapter: null,
      toolchainInstallPath: null,
      localDevecoInstallPath: null,
      missingBackfillFields: [],
      pendingMigrations: [],
      missingConfirmFields: [],
    };
  }
  const paths = {
    ...DEFAULT_PATHS,
    ...((raw && typeof raw.paths === 'object') ? raw.paths : {}),
  };
  let architectureError: string | null = null;
  try {
    readArchitectureDsl(raw?.architecture);
  } catch (e) {
    architectureError = (e as Error).message;
  }
  const installPath = raw?.toolchain?.devEcoStudio?.installPath;
  let localDevecoInstallPath: string | null = null;
  try {
    const local = loadLocalConfig(projectRoot);
    const lip = local?.toolchain?.devEcoStudio?.installPath;
    localDevecoInstallPath = typeof lip === 'string' && lip.trim() ? lip.trim() : null;
  } catch {
    localDevecoInstallPath = null;
  }
  return {
    exists: true,
    parseable: true,
    raw,
    paths,
    architectureError,
    agentAdapter: typeof raw?.agent_adapter === 'string' ? raw.agent_adapter : null,
    toolchainInstallPath: typeof installPath === 'string' && installPath.length > 0 ? installPath : null,
    localDevecoInstallPath,
    missingBackfillFields: detectMissingBackfillFields(raw, resolveProfileNameFromRaw(raw)),
    pendingMigrations: detectPendingMigrations(raw),
    missingConfirmFields: detectMissingConfirmFields(raw),
  };
}

// --------------------------------------------------------------------------
// adapter.yaml 解析
// --------------------------------------------------------------------------

interface AdapterTemplateFile {
  /** 相对实例工程根 */
  targetRel: string;
  /** 相对 framework/ 根 */
  templateRel: string;
  /** 落地方式：rendered（占位符替换）/ verbatim（字节相等比对）/ materialized（inline 物化）/
   *  structured_upsert（结构化合并——宿主共享 JSON 只增改 framework 自有条目，plan e8f5a2c7 G1b） */
  kind: 'rendered' | 'verbatim' | 'materialized' | 'structured_upsert';
  /** materialized：framework/skills/<skillDir> */
  skillDir?: string;
  /** 映射来源字段名（用于诊断） */
  origin: string;
  /** UPDATE 模式下第 3 项 POPULATED 时的对齐策略；缺省 prompt_if_changed */
  update_policy: AdapterUpdatePolicy;
}

interface AdapterDescriptor {
  name: string;
  yamlPath: string;
  yamlExists: boolean;
  yamlParseable: boolean;
  parseError?: string;
  /** agent_entry_file，单文件 */
  entryFile: AdapterTemplateFile | null;
  /** 第 3 项体检：commands / subagents / skill_bridge / rules / settings_file / hooks
   *  全部解析后的"逐文件"列表 */
  templateFiles: AdapterTemplateFile[];
  /** adapter.yaml 中声明的所有 template 路径，用于 template_files_resolvable */
  declaredTemplatePaths: Array<{ field: string; abs: string; exists: boolean }>;
  /** deprecated_artifacts 列表（check-init UPDATE 时 backup_delete） */
  deprecatedArtifacts: Array<{ path: string; action: string; reason: string; hookConfigs?: string[] }>;
  /** 解析后的 adapter.yaml 原始对象（供 target root 等推导） */
  rawConfig: Record<string, unknown> | null;
}

/**
 * 收集目录下所有文件（递归），返回相对 dir 的 POSIX 路径。
 */
function listFilesRecursive(dirAbs: string): string[] {
  if (!isDir(dirAbs)) return [];
  const out: string[] = [];
  const stack: string[] = [''];
  while (stack.length) {
    const rel = stack.pop()!;
    const cur = path.join(dirAbs, rel);
    for (const ent of fs.readdirSync(cur, { withFileTypes: true })) {
      const r = rel ? `${rel}/${ent.name}` : ent.name;
      if (ent.isDirectory()) stack.push(r);
      else if (ent.isFile()) out.push(r);
    }
  }
  return out;
}

export function parseUpdatePolicy(raw: unknown): AdapterUpdatePolicy {
  if (raw === 'auto_overwrite') return 'auto_overwrite';
  return 'prompt_if_changed';
}

function resolveAdapterTargetRoot(cfg: Record<string, unknown> | null): string | null {
  if (!cfg) return null;
  const candidates = [
    (cfg.rules as { target_dir?: string } | undefined)?.target_dir,
    (cfg.hooks as { target_dir?: string } | undefined)?.target_dir,
    (cfg.commands as { target_dir?: string } | undefined)?.target_dir,
    (cfg.skill_bridge as { target_dir?: string } | undefined)?.target_dir,
  ].filter((d): d is string => typeof d === 'string' && d.includes('/'));
  for (const d of candidates) {
    const posix = d.replace(/\\/g, '/');
    const idx = posix.lastIndexOf('/');
    if (idx > 0) return posix.slice(0, idx);
  }
  return null;
}

function appendInteractionRendererRule(
  desc: AdapterDescriptor,
  cfg: Record<string, unknown>,
  adapterDir: string,
): void {
  const uc = cfg.user_confirmation as Record<string, unknown> | undefined;
  if (!uc || typeof uc !== 'object') return;
  const ruleRel = uc.interaction_renderer_rule;
  if (typeof ruleRel !== 'string' || !ruleRel.trim()) return;
  const rulesTarget = (cfg.rules as { target_dir?: string; update_policy?: string } | undefined)?.target_dir;
  if (!rulesTarget) return;

  const tplAbs = path.join(adapterDir, ruleRel);
  const fileName = path.basename(ruleRel);
  const targetRel = toPosix(path.join(rulesTarget, fileName));
  if (desc.templateFiles.some(f => f.targetRel === targetRel)) return;

  desc.declaredTemplatePaths.push({
    field: 'user_confirmation.interaction_renderer_rule',
    abs: tplAbs,
    exists: existsAbs(tplAbs),
  });
  desc.templateFiles.push({
    targetRel,
    templateRel: toPosix(path.join('agents', desc.name, ruleRel)),
    kind: 'verbatim',
    origin: 'user_confirmation.interaction_renderer_rule',
    update_policy: parseUpdatePolicy(
      (cfg.rules as { update_policy?: string } | undefined)?.update_policy,
    ),
  });
}

function copyPathRecursive(srcAbs: string, destAbs: string): void {
  const st = fs.statSync(srcAbs);
  if (st.isDirectory()) {
    fs.mkdirSync(destAbs, { recursive: true });
    for (const ent of fs.readdirSync(srcAbs, { withFileTypes: true })) {
      copyPathRecursive(path.join(srcAbs, ent.name), path.join(destAbs, ent.name));
    }
    return;
  }
  fs.mkdirSync(path.dirname(destAbs), { recursive: true });
  fs.copyFileSync(srcAbs, destAbs);
}

function removePathRecursive(abs: string): void {
  if (!fs.existsSync(abs)) return;
  fs.rmSync(abs, { recursive: true, force: true });
}

/**
 * 脚本路径是否解析到本工程之外；相对路径一律视为工程内。
 * 比的是**真实路径**——工程自身的 junction/symlink 别名字面看着越界，realpath 后仍是工程内，
 * 不得据此删掉仍被引用的脚本。取最近存在的祖先做 realpath；无法判定一律返回 false（视为
 * 工程内 → blocked，fail-closed）。
 */
function isOutsideProject(projectRoot: string, scriptPath: string): boolean {
  // 含未展开变量/shell 表达式（`$` `%` 反引号）的路径由宿主 shell 运行时展开，字面目录
  // 不存在、祖先上溯到的 Temp 等目录不代表真实去向——一律当工程内（blocked），不解释 shell。
  // `${…PROJECT_DIR}/` 前缀已由 extractNodeScriptPath 剥除，不受此条影响。
  if (/[$%`]/.test(scriptPath)) return false;
  if (!path.isAbsolute(scriptPath)) return false;
  try {
    let existing = path.resolve(scriptPath);
    while (!fs.existsSync(existing)) {
      const parent = path.dirname(existing);
      if (parent === existing) return false;
      existing = parent;
    }
    return !isInsideProjectRoot(fs.realpathSync(projectRoot), fs.realpathSync(existing));
  } catch {
    return false;
  }
}

/**
 * 递归剔除引用 `base` 且「解析出单脚本路径、该路径指向工程外」的 **command 键**，
 * 被剔除的路径写进 `ctx.offsite`。只删这一个键、不丢整个对象——同对象里的
 * args/matcher/任意字段仍留在剩余文档里，工程内的残留引用因此照样落 blocked。
 */
function stripOffsiteCommands(
  node: unknown,
  ctx: { projectRoot: string; base: string; offsite: string[] },
): unknown {
  if (Array.isArray(node)) return node.map(item => stripOffsiteCommands(item, ctx));
  if (node && typeof node === 'object') {
    const kept: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
      if (k === 'command' && typeof v === 'string' && v.toLowerCase().includes(ctx.base)) {
        const script = extractNodeScriptPath(v);
        if (script !== null && isOutsideProject(ctx.projectRoot, script)) {
          ctx.offsite.push(script);
          continue;
        }
      }
      kept[k] = stripOffsiteCommands(v, ctx);
    }
    return kept;
  }
  return node;
}

export interface DeprecatedCleanupBackupSession {
  stamp: string;
  backupRelDir?: string;
}

export function applyDeprecatedArtifactsCleanup(
  projectRoot: string,
  adapter: AdapterDescriptor,
  mode: InitMode,
  options?: { backupSession?: DeprecatedCleanupBackupSession; targetRoot?: string; /** 只列出会动哪些，不写盘 */ dryRun?: boolean },
): { cleaned: NonNullable<CheckInitReport['deprecated_artifacts_cleaned']>; blocked: Array<{ path: string; reason: string }>; warnings: Array<{ path: string; reason: string }>; backupRelDir: string | null } {
  const cleaned: NonNullable<CheckInitReport['deprecated_artifacts_cleaned']> = [];
  const blocked: Array<{ path: string; reason: string }> = [];
  const warnings: Array<{ path: string; reason: string }> = [];
  if (mode !== 'update') {
    return { cleaned, blocked, warnings, backupRelDir: null };
  }
  const entries = adapter.deprecatedArtifacts;
  if (!entries.length) return { cleaned, blocked, warnings, backupRelDir: null };

  const root = (options?.targetRoot?.trim() || resolveAdapterTargetRoot(adapter.rawConfig))
    ?.replace(/\\/g, '/').replace(/\/+$/, '');
  if (!root) return { cleaned, blocked, warnings, backupRelDir: null };

  const session = options?.backupSession;
  let backupRelDir: string | null = session?.backupRelDir ?? null;
  const backup = (relPath: string): string => {
    const source = assertSafeProjectRelativePath(projectRoot, relPath);
    if (options?.dryRun) return '';
    if (!backupRelDir) {
      backupRelDir = `.framework-backup/${session?.stamp ?? nowStamp()}`;
      if (session) session.backupRelDir = backupRelDir;
    }
    const backupRelPath = `${backupRelDir}/${relPath}`;
    const backupAbs = assertSafeProjectRelativePath(projectRoot, backupRelPath);
    // 一个配置可能在同一轮退役多个脚本，保留首次修改前的完整原件。
    if (!fs.existsSync(backupAbs)) copyPathRecursive(source, backupAbs);
    return backupRelPath;
  };
  const registrations = new Map<string, string[]>();
  for (const entry of entries) {
    if (entry.action !== 'backup_delete') continue;
    const scriptRel = toPosix(`${root}/${entry.path}`);
    assertSafeProjectRelativePath(projectRoot, scriptRel);
    for (const cfg of entry.hookConfigs ?? []) {
      const configRel = toPosix(`${root}/${cfg}`);
      registrations.set(configRel, [...(registrations.get(configRel) ?? []), scriptRel]);
    }
  }
  // 先解析所有旧注册，非法配置不改写、也不先删其脚本制造悬空引用。
  const rewrites = [...registrations].flatMap(([relPath, scripts]) => {
    const absPath = assertSafeProjectRelativePath(projectRoot, relPath);
    if (!fs.existsSync(absPath)) return [];
    const removal = computeHooksConfigRemoval(fs.readFileSync(absPath, 'utf-8'), [], [
      ...scripts, ...scripts.map(p => path.resolve(projectRoot, p)),
    ]);
    if (removal.status === 'invalid_json' || removal.status === 'invalid_schema') {
      throw new Error(`[check-init] 无法安全清理退役 hook 注册：${relPath} (${removal.status})`);
    }
    // 按文件名保守保留可能仍被引用的脚本；但文件名兜底只对**解析到本工程内**的引用生效——
    // 宿主 hooks.json 里指向另一个仓库绝对路径的注册与本工程的副本无关，不得阻断删除。
    const nextDoc = JSON.parse(removal.nextText!);
    const remaining = JSON.stringify(nextDoc).toLowerCase();
    for (const script of scripts) {
      const base = path.posix.basename(script).toLowerCase();
      if (!remaining.includes(base)) continue;
      const offsite: string[] = [];
      const stripped = stripOffsiteCommands(nextDoc, { projectRoot, base, offsite });
      if (offsite.length > 0 && !JSON.stringify(stripped).toLowerCase().includes(base)) {
        warnings.push({ path: script,
          reason: `${relPath} 引用工程外路径 ${offsite.join('、')}，未改写，请人工核对` });
      } else {
        blocked.push({ path: script, reason: `${relPath} 仍含脚本引用，保留文件；请核对并移除旧注册后重跑` });
      }
    }
    return removal.status === 'removed' ? [{ relPath, absPath, nextText: removal.nextText! }] : [];
  });
  for (const rewrite of rewrites) {
    const backupPath = backup(rewrite.relPath);
    if (!options?.dryRun) fs.writeFileSync(rewrite.absPath, rewrite.nextText, 'utf-8');
    cleaned.push({ path: rewrite.relPath, action: 'remove_hook_registration',
      reason: '移除退役脚本注册，保留宿主其余配置', backup_path: backupPath });
  }
  for (const entry of entries) {
    if (entry.action !== 'backup_delete') continue;
    const relPath = entry.path.replace(/\\/g, '/').replace(/\/+$/, '');
    const absPath = assertSafeProjectRelativePath(projectRoot, `${root}/${relPath}`);
    if (blocked.some(item => item.path === `${root}/${relPath}`)) continue;
    if (!fs.existsSync(absPath)) continue;

    const backupPath = backup(`${root}/${relPath}`);
    if (!options?.dryRun) {
      removePathRecursive(absPath);
      // 仅移除清空的 hooks 目录；不递归清空 adapter 根或宿主自有文件。
      const parent = path.dirname(absPath);
      if (path.posix.dirname(relPath) === 'hooks' && fs.readdirSync(parent).length === 0) fs.rmdirSync(parent);
      process.stderr.write(
        `[check-init] deprecated artifact backup_delete: ${root}/${relPath} → ${backupRelDir}/${root}/${relPath}\n`,
      );
    }
    cleaned.push({
      path: toPosix(path.join(root, relPath)),
      action: entry.action,
      reason: entry.reason,
      backup_path: toPosix(backupPath),
    });
  }
  return { cleaned, blocked, warnings, backupRelDir };
}

function loadAdapter(adapter: string): AdapterDescriptor {
  const adapterDir = path.join(FRAMEWORK_ROOT, 'agents', adapter);
  const yamlPath = path.join(adapterDir, 'adapter.yaml');
  const desc: AdapterDescriptor = {
    name: adapter,
    yamlPath,
    yamlExists: existsAbs(yamlPath),
    yamlParseable: false,
    entryFile: null,
    templateFiles: [],
    declaredTemplatePaths: [],
    deprecatedArtifacts: [],
    rawConfig: null,
  };
  if (!desc.yamlExists) return desc;

  const txt = safeReadText(yamlPath);
  if (txt === null) return desc;
  let cfg: any;
  try {
    cfg = YAML.parse(txt);
  } catch (e) {
    desc.parseError = (e as Error).message;
    return desc;
  }
  if (!cfg || typeof cfg !== 'object') {
    desc.parseError = 'adapter.yaml 顶层不是对象';
    return desc;
  }
  if (!cfg.adapter_name || !cfg.agent_entry_file) {
    desc.parseError = 'adapter.yaml 缺少必需字段 adapter_name / agent_entry_file';
    return desc;
  }
  desc.yamlParseable = true;
  desc.rawConfig = cfg as Record<string, unknown>;

  if (Array.isArray(cfg.deprecated_artifacts)) {
    for (const item of cfg.deprecated_artifacts) {
      if (!item || typeof item !== 'object') continue;
      const row = item as Record<string, unknown>;
      if (typeof row.path !== 'string' || typeof row.action !== 'string') continue;
      desc.deprecatedArtifacts.push({
        path: row.path,
        action: row.action,
        reason: typeof row.reason === 'string' ? row.reason : '',
        hookConfigs: Array.isArray(row.hook_configs)
          ? row.hook_configs.filter((p): p is string => typeof p === 'string') : undefined,
      });
    }
  }

  // ----- agent_entry_file（template_path 相对 framework/，target_path 相对实例根）
  const entry = cfg.agent_entry_file;
  if (entry?.template_path && entry?.target_path) {
    desc.entryFile = {
      targetRel: entry.target_path,
      templateRel: entry.template_path,
      kind: 'rendered',
      origin: 'agent_entry_file',
      update_policy: parseUpdatePolicy(entry.update_policy),
    };
    desc.declaredTemplatePaths.push({
      field: 'agent_entry_file.template_path',
      abs: path.join(FRAMEWORK_ROOT, entry.template_path),
      exists: existsAbs(path.join(FRAMEWORK_ROOT, entry.template_path)),
    });
  }

  // ----- commands.template_dir / commands.subagents.template_dir
  const collectDir = (
    relUnderAdapter: string,
    targetDir: string,
    fieldLabel: string,
    updatePolicy: AdapterUpdatePolicy,
  ): void => {
    const absDir = path.join(adapterDir, relUnderAdapter);
    desc.declaredTemplatePaths.push({
      field: fieldLabel,
      abs: absDir,
      exists: existsAbs(absDir),
    });
    if (!isDir(absDir)) return;
    for (const fileRel of listFilesRecursive(absDir)) {
      desc.templateFiles.push({
        targetRel: toPosix(path.join(targetDir, fileRel)),
        // 注意：相对 framework/ = agents/<name>/<rel-under-adapter>/<file>
        templateRel: toPosix(path.join('agents', adapter, relUnderAdapter, fileRel)),
        kind: 'verbatim',
        origin: `${fieldLabel}/${fileRel}`,
        update_policy: updatePolicy,
      });
    }
  };

  if (cfg.commands && typeof cfg.commands === 'object') {
    if (cfg.commands.template_dir && cfg.commands.target_dir) {
      collectDir(
        cfg.commands.template_dir,
        cfg.commands.target_dir,
        'commands.template_dir',
        parseUpdatePolicy(cfg.commands.update_policy),
      );
    }
  }
  // 子代理模板：顶层 subagents 优先，commands.subagents 是历史位置（语义相同，schema 禁止同时声明）。
  // 必须在 commands 块**之外**收集——codex 的 `commands: null` 进不了上面那个块（plan 7b2e9d4c D2）。
  const subagents = cfg.subagents
    ?? (cfg.commands && typeof cfg.commands === 'object' ? cfg.commands.subagents : undefined);
  if (subagents && subagents.template_dir && subagents.target_dir) {
    collectDir(
      subagents.template_dir,
      subagents.target_dir,
      cfg.subagents ? 'subagents.template_dir' : 'commands.subagents.template_dir',
      parseUpdatePolicy(subagents.update_policy),
    );
  }
  if (cfg.skill_bridge && typeof cfg.skill_bridge === 'object'
    && cfg.skill_bridge.template_dir && cfg.skill_bridge.target_dir) {
    collectDir(
      cfg.skill_bridge.template_dir,
      cfg.skill_bridge.target_dir,
      'skill_bridge.template_dir',
      parseUpdatePolicy(cfg.skill_bridge.update_policy),
    );
  }
  if (cfg.rules && typeof cfg.rules === 'object'
    && cfg.rules.template_dir && cfg.rules.target_dir) {
    collectDir(
      cfg.rules.template_dir,
      cfg.rules.target_dir,
      'rules.template_dir',
      parseUpdatePolicy(cfg.rules.update_policy),
    );
  }
  if (cfg.hooks && typeof cfg.hooks === 'object'
    && cfg.hooks.template_dir && cfg.hooks.target_dir) {
    collectDir(
      cfg.hooks.template_dir,
      cfg.hooks.target_dir,
      'hooks.template_dir',
      parseUpdatePolicy(cfg.hooks.update_policy),
    );
  }
  if (cfg.settings_file && typeof cfg.settings_file === 'object'
    && cfg.settings_file.template_path && cfg.settings_file.target_path) {
    const tplAbs = path.join(adapterDir, cfg.settings_file.template_path);
    desc.declaredTemplatePaths.push({
      field: 'settings_file.template_path',
      abs: tplAbs,
      exists: existsAbs(tplAbs),
    });
    desc.templateFiles.push({
      targetRel: cfg.settings_file.target_path,
      templateRel: toPosix(path.join('agents', adapter, cfg.settings_file.template_path)),
      kind: cfg.hooks?.template_dir && cfg.hooks?.target_dir ? 'structured_upsert' : 'verbatim',
      origin: 'settings_file',
      update_policy: parseUpdatePolicy(cfg.settings_file.update_policy),
    });
  }

  // hooks_config 走同一结构化合并路径，供直接注册发布件脚本的 adapter 使用。
  const hooksConfig = (cfg as Record<string, unknown>).hooks_config as
    | { template_path?: string; target_path?: string; update_policy?: string }
    | undefined;
  if (hooksConfig && typeof hooksConfig === 'object'
    && hooksConfig.template_path && hooksConfig.target_path) {
    const tplAbs = path.join(adapterDir, hooksConfig.template_path);
    desc.declaredTemplatePaths.push({
      field: 'hooks_config.template_path',
      abs: tplAbs,
      exists: existsAbs(tplAbs),
    });
    desc.templateFiles.push({
      targetRel: hooksConfig.target_path,
      templateRel: toPosix(path.join('agents', adapter, hooksConfig.template_path)),
      kind: 'structured_upsert',
      origin: 'hooks_config',
      update_policy: parseUpdatePolicy(hooksConfig.update_policy),
    });
  }

  appendInteractionRendererRule(desc, cfg as Record<string, unknown>, adapterDir);

  return desc;
}

/** init 物化 generic bundle 时 skill 模式 SSOT：薄跳板 bridge（inline 仅显式 opt-in 测试/特例，init 禁止写全量） */
const INIT_GENERIC_BUNDLE_SKILL_MODE = 'bridge' as const;

function resolveBundleForInitInspect(
  adapterName: string,
  rawCfg: RawFrameworkConfig,
  _projectRoot: string,
): ResolvedAgentBundlePaths | null {
  if (adapterName !== 'generic') {
    return null;
  }
  if (rawCfg.exists && rawCfg.parseable && rawCfg.raw && typeof rawCfg.raw === 'object') {
    const paths = (rawCfg.raw as Record<string, unknown>).paths;
    if (paths && typeof paths === 'object' && !Array.isArray(paths)) {
      const fromProject = readGenericBundlePathsFromConfigPaths(
        paths as import('../config').FrameworkConfig['paths'],
      );
      return { ...fromProject, skillMode: INIT_GENERIC_BUNDLE_SKILL_MODE };
    }
  }
  return {
    root: '.agents',
    skillsDir: '.agents/skills',
    rulesDir: '.agents/rules',
    skillMode: INIT_GENERIC_BUNDLE_SKILL_MODE,
  };
}

function appendSharedRulesTemplates(
  desc: AdapterDescriptor,
  rulesTargetDir: string,
  updatePolicy: AdapterUpdatePolicy,
): void {
  const rulesTplAbs = path.join(
    FRAMEWORK_ROOT,
    'agents',
    'shared',
    'agent-bundle',
    'templates',
    'rules',
  );
  desc.declaredTemplatePaths.push({
    field: 'generic.rules.template_dir',
    abs: rulesTplAbs,
    exists: existsAbs(rulesTplAbs),
  });
  if (!isDir(rulesTplAbs)) {
    return;
  }
  for (const fileRel of listFilesRecursive(rulesTplAbs)) {
    desc.templateFiles.push({
      targetRel: toPosix(path.join(rulesTargetDir, fileRel)),
      templateRel: toPosix(path.join('agents', 'shared', 'agent-bundle', 'templates', 'rules', fileRel)),
      kind: 'verbatim',
      origin: `generic.rules/${fileRel}`,
      update_policy: updatePolicy,
    });
  }
}

function appendSharedBridgeSkillTemplates(
  desc: AdapterDescriptor,
  skillsTargetDir: string,
  updatePolicy: AdapterUpdatePolicy,
): void {
  const bridgeAbs = path.join(
    FRAMEWORK_ROOT,
    'agents',
    'shared',
    'agent-bundle',
    'templates',
    'skills-bridge',
  );
  desc.declaredTemplatePaths.push({
    field: 'generic.skill_bridge.template_dir',
    abs: bridgeAbs,
    exists: existsAbs(bridgeAbs),
  });
  if (!isDir(bridgeAbs)) {
    return;
  }
  for (const fileRel of listFilesRecursive(bridgeAbs)) {
    desc.templateFiles.push({
      targetRel: toPosix(path.join(skillsTargetDir, fileRel)),
      templateRel: toPosix(
        path.join('agents', 'shared', 'agent-bundle', 'templates', 'skills-bridge', fileRel),
      ),
      kind: 'verbatim',
      origin: `generic.skill_bridge/${fileRel}`,
      update_policy: updatePolicy,
    });
  }
}

function appendInlineSkillMaterializedTemplates(
  desc: AdapterDescriptor,
  bundle: ResolvedAgentBundlePaths,
  updatePolicy: AdapterUpdatePolicy,
): void {
  for (const skillDir of listFrameworkBuiltinSkillDirs(FRAMEWORK_ROOT)) {
    const skillMdRel = resolveSkillPath(FRAMEWORK_ROOT, skillDir).skillMdFrameworkRel;
    desc.templateFiles.push({
      targetRel: `${bundle.skillsDir}/${skillDir}/SKILL.md`,
      templateRel: toPosix(skillMdRel),
      kind: 'materialized',
      skillDir,
      origin: `materialize:${skillDir}`,
      update_policy: updatePolicy,
    });
  }
}

export function applyGenericAdapterBundle(
  desc: AdapterDescriptor,
  bundle: ResolvedAgentBundlePaths,
): void {
  desc.templateFiles = desc.templateFiles.filter(
    f => !f.origin.startsWith('rules.template_dir') && !f.origin.startsWith('generic.'),
  );
  for (const f of desc.templateFiles) {
    if (f.origin === 'user_confirmation.interaction_renderer_rule') {
      const fileName = path.basename(f.targetRel);
      f.targetRel = toPosix(path.join(bundle.rulesDir, fileName));
    }
  }
  let rulesPolicy: AdapterUpdatePolicy = 'prompt_if_changed';
  try {
    const rulesRaw = (YAML.parse(fs.readFileSync(desc.yamlPath, 'utf8')) as {
      rules?: { update_policy?: string };
    })?.rules?.update_policy;
    rulesPolicy = parseUpdatePolicy(rulesRaw);
  } catch {
    /* keep default */
  }
  appendSharedRulesTemplates(desc, bundle.rulesDir, rulesPolicy);
  const bridgePolicy: AdapterUpdatePolicy = 'prompt_if_changed';
  if (bundle.skillMode === 'bridge') {
    appendSharedBridgeSkillTemplates(desc, bundle.skillsDir, bridgePolicy);
  } else {
    appendInlineSkillMaterializedTemplates(desc, bundle, bridgePolicy);
  }
}

// 注：原 applyAgentBundleInlineSync（generic inline 全量物化的写盘入口）已随 inline 模式彻底废弃移除。
// inline 不再经由 config / init 链路生效；内置与扩展 skill 一律 bridge 薄跳板。

// --------------------------------------------------------------------------
// 占位符渲染
// --------------------------------------------------------------------------

type RenderEnv = LegacyRenderEnv;

function projectProfileNameFromRaw(raw: unknown): string {
  if (!raw || typeof raw !== 'object') return 'hmos-app';
  const pp = (raw as Record<string, unknown>).project_profile;
  if (pp && typeof pp === 'object') {
    const nm = (pp as Record<string, unknown>).name;
    if (typeof nm === 'string') {
      const trimmed = nm.trim();
      if (trimmed !== '') return trimmed;
    }
  }
  return 'hmos-app';
}

/** 与 S3 doc 骨架任务 / init 体检第 4 项一致：profile doc-skeletons → generic → Skill 模板 */
function resolveArchitectureSkeletonSource(profileName: string): { tplRel: string; tplAbs: string } {
  const name = profileName.trim() !== '' ? profileName.trim() : 'hmos-app';
  const orderedAbs = [
    path.join(FRAMEWORK_ROOT, 'profiles', name, 'doc-skeletons', 'architecture.md.skeleton.md'),
    path.join(FRAMEWORK_ROOT, 'profiles', 'generic', 'doc-skeletons', 'architecture.md.skeleton.md'),
    path.join(FRAMEWORK_ROOT, 'skills', 'project', 'framework-init', 'templates', 'architecture.md.skeleton.md'),
  ];
  for (const abs of orderedAbs) {
    if (fs.existsSync(abs)) {
      return { tplRel: path.relative(FRAMEWORK_ROOT, abs).replace(/\\/g, '/'), tplAbs: abs };
    }
  }
  const fallbackAbs = orderedAbs[orderedAbs.length - 1]!;
  return { tplRel: 'skills/project/framework-init/templates/architecture.md.skeleton.md', tplAbs: fallbackAbs };
}

function buildRenderEnv(
  cfg: RawFrameworkConfig,
  adapter: AdapterDescriptor | null,
  projectRoot?: string,
  frameworkRoot = FRAMEWORK_ROOT,
): RenderEnv | null {
  if (!cfg.parseable || !cfg.raw || !adapter || !adapter.entryFile) return null;
  const raw = cfg.raw;
  const vars = buildAgentsTemplateVars(raw, {
    entryFile: adapter.entryFile.targetRel,
    projectRoot: projectRoot ?? process.cwd(),
    frameworkRoot,
    agentAdapter: typeof raw.agent_adapter === 'string' ? raw.agent_adapter : adapter.name,
    paths: {
      architecture_md: cfg.paths.architecture_md,
      module_catalog: cfg.paths.module_catalog,
      glossary: cfg.paths.glossary,
      conventions: cfg.paths.conventions,
      features_dir: cfg.paths.features_dir,
    },
  });

  return {
    agent_entry_file: vars.AGENT_ENTRY_FILE,
    project_name: vars.PROJECT_NAME,
    project_type: vars.PROJECT_TYPE,
    project_type_label: vars.PROJECT_TYPE_LABEL,
    agent_adapter: vars.AGENT_ADAPTER,
    project_profile_name: vars.PROJECT_PROFILE_NAME,
    project_profile_sub_variant: vars.PROJECT_PROFILE_SUB_VARIANT,
    architecture_summary: vars.ARCHITECTURE_SUMMARY,
    architecture_md_path: vars.ARCHITECTURE_MD_PATH,
    module_catalog_path: vars.MODULE_CATALOG_PATH,
    glossary_path: vars.GLOSSARY_PATH,
    conventions_path: vars.CONVENTIONS_PATH,
    component_index_path: vars.COMPONENT_INDEX_PATH,
    component_catalog_path: vars.COMPONENT_CATALOG_PATH,
    component_design_knowledge: vars.COMPONENT_DESIGN_KNOWLEDGE,
    features_dir: vars.FEATURES_DIR,
    architecture_rules: renderArchitectureRules(raw.architecture),
    profile_agent_ssot_rows: vars.PROFILE_AGENT_SSOT_ROWS,
    profile_agent_guardrails: vars.PROFILE_AGENT_GUARDRAILS,
    extension_skill_section: vars.EXTENSION_SKILL_SECTION,
  };
}

function renderTemplate(text: string, env: RenderEnv): string {
  return renderFromLegacyEnv(text, env);
}

// --------------------------------------------------------------------------
// 10 项 inspector — 每项一个独立函数（便于单测）
// --------------------------------------------------------------------------

interface InspectorEnv {
  projectRoot: string;
  cfg: RawFrameworkConfig;
  adapter: AdapterDescriptor | null;
  renderEnv: RenderEnv | null;
}

function strategyText(line: number, status: InspectionStatus): string {
  // 与 init-orchestrate S3 任务名对齐；stdout 表「计划动作」列仅供人读。
  const m: Record<number, Record<InspectionStatus, string>> = {
    1: {
      MISSING: 'S3 ensure-config（Skill 提供 JSON）',
      EMPTY: '等同 MISSING',
      POPULATED: 'S2 init.task_decision → S3 ensure-config / merge',
    },
    2: {
      MISSING: 'S3 materialize-adapter-file:<入口路径>',
      EMPTY: '保留现有文件（不重写）',
      POPULATED: 'S2 init.task_decision → S3 materialize-adapter-file:<入口路径>',
    },
    3: {
      MISSING: 'S3 materialize-adapter-file / 拷贝',
      EMPTY: '保留现有文件（不重写）',
      POPULATED: 'S2 init.task_decision → S3 materialize-adapter-file',
    },
    4: {
      MISSING: 'S3 write-architecture（Skill 骨架）',
      EMPTY: '保留现有文件（不重写）',
      POPULATED: '默认跳过（不重置用户已迭代文档）',
    },
    5: {
      MISSING: '写空骨架（modules: []）',
      EMPTY: '保留原骨架',
      POPULATED: '永不覆盖（catalog-bootstrap 资产）',
    },
    6: {
      MISSING: '写空骨架（terms: []）',
      EMPTY: '保留原骨架',
      POPULATED: '永不覆盖（glossary-bootstrap 资产）',
    },
    7: {
      MISSING: '写骨架',
      EMPTY: '保留',
      POPULATED: '默认跳过（保留原文）',
    },
    8: {
      MISSING: '创建空目录 (+ .gitkeep)',
      EMPTY: '保留',
      POPULATED: '不进入、不扫描、不比对',
    },
    9: {
      MISSING: 'S3 harness-install',
      EMPTY: '不适用',
      POPULATED: 'S3 harness-install 幂等跳过',
    },
    10: {
      MISSING: '阶段入口 --ensure 内联 personal setup（含 setup.deveco_path）',
      EMPTY: '等同 MISSING',
      POPULATED: 'framework.local.json 已配置，跳过',
    },
  };
  return m[line][status];
}

/** 体检第 3 项逐文件：POPULATED + auto_overwrite 时由 check-init 机制同步（备份后覆盖） */
function strategyText3Template(status: InspectionStatus, policy: AdapterUpdatePolicy): string {
  if (status === 'MISSING') return strategyText(3, 'MISSING');
  if (status === 'EMPTY') return strategyText(3, 'EMPTY');
  if (policy === 'auto_overwrite') {
    return 'init-orchestrate S3：sync-auto-overwrite 任务（备份后对齐模板）';
  }
  return strategyText(3, 'POPULATED');
}

function validateInspectionShape(inspections: Inspection[]): boolean {
  const countByIndex = new Map<number, number>();
  for (const ins of inspections) {
    countByIndex.set(ins.index, (countByIndex.get(ins.index) ?? 0) + 1);
  }
  const singleRequired = [1, 2, 4, 5, 6, 7, 8, 9, 10];
  for (const idx of singleRequired) {
    if (countByIndex.get(idx) !== 1) return false;
  }
  return (countByIndex.get(3) ?? 0) >= 1;
}

// ---- 第 1 项: framework.config.json ----------------------------------------
function inspect01(env: InspectorEnv): Inspection {
  const target = 'framework.config.json';
  if (!env.cfg.exists) {
    return {
      index: 1,
      target_path: target,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(1, 'MISSING'),
      diagnosis: 'CREATE 模式：实例工程根尚无 framework.config.json',
      missing_keys: null,
      migration_keys: null,
      confirm_keys: null,
    };
  }
  if (!env.cfg.parseable) {
    return {
      index: 1,
      target_path: target,
      template_source: null,
      status: 'POPULATED',
      hash_template: null,
      hash_target: null,
      diff_summary: env.cfg.parseError ?? 'JSON 解析失败',
      planned_strategy: strategyText(1, 'POPULATED'),
      diagnosis: `JSON 解析失败：${env.cfg.parseError ?? '未知'}`,
      missing_keys: null,
      migration_keys: null,
      confirm_keys: null,
    };
  }
  const projectName =
    env.cfg.raw &&
    typeof (env.cfg.raw as { project_name?: unknown }).project_name === 'string'
      ? String((env.cfg.raw as { project_name: string }).project_name).trim()
      : '';
  if (!projectName) {
    return {
      index: 1,
      target_path: target,
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(1, 'EMPTY'),
      diagnosis: 'project_name 缺失或为空（须 Skill 交互补全，backfill 不静默造数）',
      missing_keys: null,
      migration_keys: null,
      confirm_keys: null,
      config_user_required_gap: true,
    };
  }
  if (env.cfg.architectureError) {
    return {
      index: 1,
      target_path: target,
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(1, 'EMPTY'),
      diagnosis: env.cfg.architectureError,
      missing_keys: null,
      migration_keys: null,
      confirm_keys: null,
      config_user_required_gap: true,
    };
  }
  // POPULATED：进一步识别 UPDATE 模式下的「白名单字段缺失」，
  // 供 S3 backfill-config 任务调用 merge-framework-config.mjs --apply。
  const missingPaths = env.cfg.missingBackfillFields.map(f => f.path);
  const migrationIds = env.cfg.pendingMigrations.map(m => m.id);
  const confirmKeys = env.cfg.missingConfirmFields.map(c => c.confirmKey);
  const layers = (env.cfg.raw as { architecture?: { outer_layers: unknown[] } }).architecture?.outer_layers;
  const baseDiag = layers
    ? `outer_layers.length=${layers.length}，已配置`
    : '未启用架构约束（没有 architecture）；早先版本会按 Profile 默认分层隐式检查，现在不再补出，需要时按示例写入完整声明';
  const parts = [baseDiag];
  if (missingPaths.length > 0) {
    parts.push(
      `另有 ${missingPaths.length} 个白名单字段缺失（建议 merge-framework-config.mjs --apply 补齐）`,
    );
  }
  if (migrationIds.length > 0) {
    parts.push(
      `待迁移 ${migrationIds.length} 项（${migrationIds.join(', ')}；--apply 自动 modernize）`,
    );
  }
  if (confirmKeys.length > 0) {
    parts.push(
      `待确认 ${confirmKeys.length} 项（${confirmKeys.join(', ')}；S2 CONFIRM pass 推荐 y）`,
    );
  }
  return {
    index: 1,
    target_path: target,
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: null,
    diff_summary: null,
    planned_strategy: strategyText(1, 'POPULATED'),
    diagnosis: parts.join('；'),
    missing_keys: missingPaths.length > 0 ? missingPaths : null,
    migration_keys: migrationIds.length > 0 ? migrationIds : null,
    confirm_keys: confirmKeys.length > 0 ? confirmKeys : null,
  };
}

// ---- 第 2 项: agent 入口文件 ----------------------------------------------
function inspect02(env: InspectorEnv): Inspection {
  const adapter = env.adapter;
  if (!adapter || !adapter.entryFile) {
    return {
      index: 2,
      target_path: '<agent_entry_file>',
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(2, 'MISSING'),
      diagnosis: adapter
        ? `adapter ${adapter.name} 未声明 agent_entry_file`
        : 'adapter 未选定或 adapter.yaml 不可解析',
    };
  }
  const targetAbs = path.join(env.projectRoot, adapter.entryFile.targetRel);
  const tplAbs = path.join(FRAMEWORK_ROOT, adapter.entryFile.templateRel);
  const targetBuf = safeReadBuffer(targetAbs);
  const tplText = safeReadText(tplAbs);

  // 目标不存在 → MISSING
  if (targetBuf === null) {
    return {
      index: 2,
      target_path: adapter.entryFile.targetRel,
      template_source: adapter.entryFile.templateRel,
      status: 'MISSING',
      hash_template: tplText !== null ? sha256(tplText) : null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(2, 'MISSING'),
      diagnosis: `${adapter.entryFile.targetRel} 不存在`,
    };
  }
  // 模板不可读 / RenderEnv 缺失（CREATE 模式）→ POPULATED（任何已存在内容都算"非默认"）
  if (tplText === null) {
    return {
      index: 2,
      target_path: adapter.entryFile.targetRel,
      template_source: adapter.entryFile.templateRel,
      status: 'POPULATED',
      hash_template: null,
      hash_target: sha256(targetBuf),
      diff_summary: '模板不可读，无法 diff',
      planned_strategy: strategyText(2, 'POPULATED'),
      diagnosis: `模板 ${adapter.entryFile.templateRel} 读取失败`,
    };
  }
  if (env.renderEnv === null) {
    // CREATE 模式：framework.config.json 还没有，渲染不出来。
    // 与 check-init 策略矩阵第 2 行 MISSING 动作一致——按 POPULATED 处理（已有内容但
    // 无法证明等同于默认渲染骨架），交给用户决策是否覆盖。
    return {
      index: 2,
      target_path: adapter.entryFile.targetRel,
      template_source: adapter.entryFile.templateRel,
      status: 'POPULATED',
      hash_template: sha256(tplText),
      hash_target: sha256(targetBuf),
      diff_summary: 'CREATE 模式：framework.config.json 不存在，无法渲染默认骨架进行 diff',
      planned_strategy: strategyText(2, 'POPULATED'),
      diagnosis: 'CREATE 模式无法渲染默认骨架，记为 POPULATED 等待用户确认',
    };
  }
  // 只看 Maison 受管的那一段；段外是工程自己的内容，不算差异。
  const rendered = renderEntry(tplText, legacyRenderEnvToTemplateVars(env.renderEnv));
  const comparison = compareTextArtifact(rendered, targetBuf);
  if (mergeEntry(comparison.targetText, rendered).effect === 'unchanged') {
    return {
      index: 2,
      target_path: adapter.entryFile.targetRel,
      template_source: adapter.entryFile.templateRel,
      status: 'EMPTY',
      hash_template: comparison.templateHash,
      hash_target: comparison.targetHash,
      diff_summary: comparison.targetText.includes('\r\n') ? eolOnlyDiffSummary() : 'no diff',
      planned_strategy: strategyText(2, 'EMPTY'),
      diagnosis: comparison.targetText.includes('\r\n') ? '受管段与按当前配置渲染的内容仅换行符不同，已忽略'
        : '受管段与按当前配置渲染的内容一致，段外内容不参与比较',
    };
  }
  return {
    index: 2,
    target_path: adapter.entryFile.targetRel,
    template_source: adapter.entryFile.templateRel,
    status: 'POPULATED',
    hash_template: comparison.templateHash,
    hash_target: comparison.targetHash,
    diff_summary: unifiedDiffSummary(comparison.templateText, comparison.targetText, 50),
    planned_strategy: strategyText(2, 'POPULATED'),
    diagnosis: '与默认骨架存在差异，已附 diff_summary',
  };
}

// ---- 第 3 项: adapter templates 下逐文件（可展开多行） -----------------------
function inspect03(env: InspectorEnv): Inspection[] {
  const adapter = env.adapter;
  if (!adapter) {
    return [{
      index: 3,
      target_path: '<adapter templates>',
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(3, 'MISSING'),
      diagnosis: 'adapter 未选定 / adapter.yaml 不可解析',
      update_policy: null,
    }];
  }
  if (adapter.templateFiles.length === 0) {
    return [{
      index: 3,
      target_path: `agents/${adapter.name}/templates/`,
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: null,
      diff_summary: 'adapter 未声明任何 commands/skill_bridge/rules/hooks/settings_file 模板',
      planned_strategy: strategyText(3, 'EMPTY'),
      diagnosis: `${adapter.name} adapter 无附加模板`,
      update_policy: null,
    }];
  }

  type FileRow = {
    f: AdapterTemplateFile;
    status: InspectionStatus;
    hash_template: string | null;
    hash_target: string | null;
    diff_summary: string | null;
    diagnosis: string;
  };
  const fileRows: FileRow[] = [];
  for (const f of adapter.templateFiles) {
    const tplAbs = path.join(FRAMEWORK_ROOT, f.templateRel);
    const tgAbs = path.join(env.projectRoot, f.targetRel);
    const tgBuf = f.kind === 'structured_upsert' ? null : safeReadBuffer(tgAbs);

    if (f.kind === 'materialized' && f.skillDir) {
      let expectedBuf: Buffer;
      try {
        expectedBuf = Buffer.from(
          materializeInlineSkillMarkdown(FRAMEWORK_ROOT, f.skillDir, {
            projectRoot: env.projectRoot,
            stubTargetRelPosix: f.targetRel.replace(/\\/g, '/'),
          }),
          'utf8',
        );
      } catch (e) {
        fileRows.push({
          f,
          status: 'POPULATED',
          hash_template: null,
          hash_target: tgBuf !== null ? sha256(tgBuf) : null,
          diff_summary: `物化失败：${(e as Error).message}`,
          diagnosis: `inline 物化 ${f.skillDir} 失败`,
        });
        continue;
      }
      if (tgBuf === null) {
        fileRows.push({
          f,
          status: 'MISSING',
          hash_template: sha256(expectedBuf),
          hash_target: null,
          diff_summary: `目标缺失：${f.targetRel}`,
          diagnosis: `${f.targetRel} 不存在（init 将 inline 物化）`,
        });
        continue;
      }
      const comparison = compareTextArtifact(expectedBuf, tgBuf);
      if (comparison.kind === 'byte_equal' || comparison.kind === 'eol_only') {
        fileRows.push({
          f,
          status: 'EMPTY',
          hash_template: comparison.templateHash,
          hash_target: comparison.targetHash,
          diff_summary: comparison.kind === 'byte_equal' ? 'no diff' : eolOnlyDiffSummary(),
          diagnosis: `inline 物化内容与目标一致：${f.targetRel}`,
        });
        continue;
      }
      fileRows.push({
        f,
        status: 'POPULATED',
        hash_template: comparison.templateHash,
        hash_target: comparison.targetHash,
        diff_summary: unifiedDiffSummary(comparison.templateText, comparison.targetText, 50),
        diagnosis: `inline 物化内容与目标不一致：${f.targetRel}`,
      });
      continue;
    }

    const tplBuf = safeReadBuffer(tplAbs);
    if (tplBuf === null) {
      const existing = f.kind === 'structured_upsert' ? safeReadBuffer(tgAbs) : tgBuf;
      fileRows.push({
        f,
        status: 'POPULATED',
        hash_template: null,
        hash_target: existing !== null ? sha256(existing) : null,
        diff_summary: `模板缺失或不可读：${f.templateRel}`,
        diagnosis: `模板 ${f.templateRel} 读取失败`,
      });
      continue;
    }

    // G1b structured_upsert：目标是宿主共享 JSON（含第三方条目），与模板字节比对永远
    // "不一致"——判据改为「upsert(现状) 是否已收敛」：unchanged=同步（EMPTY）；
    // created/updated=待 reconcile（MISSING/POPULATED）；invalid_json=宿主文件损坏（照报）。
    if (f.kind === 'structured_upsert') {
      const upsert = computeHooksConfigFileUpsert(tgAbs, tplBuf.toString('utf-8'), env.projectRoot);
      const hashTarget = upsert.existing === null ? null : sha256(upsert.existing);
      if (upsert.status === 'unchanged') {
        const eolOnly = upsert.existing !== null && compareTextArtifact(tplBuf, upsert.existing).kind === 'eol_only';
        fileRows.push({
          f,
          status: 'EMPTY',
          hash_template: sha256(tplBuf),
          hash_target: hashTarget,
          diff_summary: eolOnly ? eolOnlyDiffSummary() : 'no diff（自有条目已收敛，宿主其余条目不参与比对）',
          diagnosis: eolOnly ? `与源模板仅换行符不同（已忽略）：${f.targetRel}` : `hooks_config 自有条目与模板一致：${f.targetRel}`,
        });
      } else if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
        fileRows.push({
          f,
          status: 'POPULATED',
          hash_template: sha256(tplBuf),
          hash_target: hashTarget,
          diff_summary: upsert.note ?? upsert.status,
          diagnosis: `${f.targetRel} 不可安全合并`,
        });
      } else {
        fileRows.push({
          f,
          status: upsert.status === 'created' ? 'MISSING' : 'POPULATED',
          hash_template: sha256(tplBuf),
          hash_target: hashTarget,
          diff_summary: `hooks_config 自有条目待 reconcile（${upsert.status}）`,
          diagnosis: `${f.targetRel} 的 framework 自有 hook 条目缺失/过期（结构化 upsert 将只增改自有条目）`,
        });
      }
      continue;
    }

    if (tgBuf === null) {
      fileRows.push({
        f,
        status: 'MISSING',
        hash_template: sha256(tplBuf),
        hash_target: null,
        diff_summary: `目标缺失：${f.targetRel}`,
        diagnosis: `${f.targetRel} 不存在`,
      });
      continue;
    }
    const comparison = compareTextArtifact(tplBuf, tgBuf);
    if (comparison.kind === 'byte_equal' || comparison.kind === 'eol_only') {
      fileRows.push({
        f,
        status: 'EMPTY',
        hash_template: comparison.templateHash,
        hash_target: comparison.targetHash,
        diff_summary: comparison.kind === 'byte_equal' ? 'no diff' : eolOnlyDiffSummary(),
        diagnosis: comparison.kind === 'byte_equal'
          ? `与源模板字节相等：${f.targetRel}`
          : `与源模板仅换行符不同（已忽略）：${f.targetRel}`,
      });
      continue;
    }
    fileRows.push({
      f,
      status: 'POPULATED',
      hash_template: comparison.templateHash,
      hash_target: comparison.targetHash,
      diff_summary: unifiedDiffSummary(comparison.templateText, comparison.targetText, 50),
      diagnosis: `与源模板内容不一致：${f.targetRel}`,
    });
  }

  const needAttention = fileRows.filter(r => r.status !== 'EMPTY');
  if (needAttention.length === 0) {
    const tplHashAll = fileRows.map(r => r.hash_template!).filter(Boolean);
    const tgHashAll = fileRows.map(r => r.hash_target!).filter(Boolean);
    const aggTplHash = sha256(tplHashAll.join('\n'));
    const aggTgHash = sha256(tgHashAll.join('\n'));
    const eolOnly = fileRows.filter(r => r.diff_summary === eolOnlyDiffSummary()).length;
    const hasSharedHooks = fileRows.some(r => r.f.kind === 'structured_upsert');
    const diagnosis = hasSharedHooks
      ? `全部 ${fileRows.length} 个模板文件已对齐，共享 Hook 配置按 Maison 自有注册比对`
      : `全部 ${fileRows.length} 个模板文件与源${eolOnly === 0 ? '字节相等' : '内容相同'}`;
    return [{
      index: 3,
      target_path: `<adapter ${adapter.name} templates>`,
      template_source: `framework/agents/${adapter.name}/templates/**`,
      status: 'EMPTY',
      hash_template: aggTplHash,
      hash_target: aggTgHash,
      diff_summary: eolOnly === 0 ? 'no diff' : eolOnlyDiffSummary(),
      planned_strategy: strategyText(3, 'EMPTY'),
      diagnosis: eolOnly === 0 ? diagnosis : `${diagnosis}，其中 ${eolOnly} 个仅换行符不同，已忽略`,
      update_policy: null,
    }];
  }

  return needAttention.map(r => ({
    index: 3,
    target_path: r.f.targetRel,
    template_source: r.f.templateRel,
    status: r.status,
    hash_template: r.hash_template,
    hash_target: r.hash_target,
    diff_summary: r.diff_summary,
    planned_strategy: strategyText3Template(r.status, r.f.update_policy),
    diagnosis: r.diagnosis,
    update_policy: r.f.update_policy,
  }));
}

// ---- 第 4 项: doc/architecture.md ------------------------------------------
function inspect04(env: InspectorEnv): Inspection {
  const targetRel = env.cfg.paths.architecture_md;
  const targetAbs = path.join(env.projectRoot, targetRel);
  const profileName = projectProfileNameFromRaw(env.cfg.raw);
  const { tplRel, tplAbs } = resolveArchitectureSkeletonSource(profileName);

  const targetBuf = safeReadBuffer(targetAbs);
  const tplText = safeReadText(tplAbs);
  if (targetBuf === null) {
    return {
      index: 4,
      target_path: targetRel,
      template_source: tplRel,
      status: 'MISSING',
      hash_template: tplText !== null ? sha256(tplText) : null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(4, 'MISSING'),
      diagnosis: `${targetRel} 不存在`,
    };
  }
  if (tplText === null || env.renderEnv === null) {
    // 无法渲染骨架对比：仍可记录「未渲染骨架模板哈希 vs 磁盘」以满足 POPULATED 可追溯性，
    // 避免 CREATE + 已有 architecture.md 时触发 diff_for_populated_provided BLOCKER。
    const templateHash = tplText !== null ? sha256(tplText) : null;
    return {
      index: 4,
      target_path: targetRel,
      template_source: tplRel,
      status: 'POPULATED',
      hash_template: templateHash,
      hash_target: sha256(targetBuf),
      diff_summary: tplText === null
        ? '骨架模板不可读'
        : 'CREATE：无 framework.config.json，无法渲染占位符骨架；仅能对比磁盘 architecture.md 与未渲染 skeleton 哈希（非字节级统一 diff）。',
      planned_strategy: strategyText(4, 'POPULATED'),
      diagnosis:
        tplText === null ? '骨架模板不可读' : '无法生成默认占位符骨架进行等价 diff；记为 POPULATED',
    };
  }
  const rendered = renderTemplate(tplText, env.renderEnv);
  const comparison = compareTextArtifact(rendered, targetBuf);
  if (comparison.kind === 'byte_equal' || comparison.kind === 'eol_only') {
    return {
      index: 4,
      target_path: targetRel,
      template_source: tplRel,
      status: 'EMPTY',
      hash_template: comparison.templateHash,
      hash_target: comparison.targetHash,
      diff_summary: comparison.kind === 'byte_equal' ? 'no diff' : eolOnlyDiffSummary(),
      planned_strategy: strategyText(4, 'EMPTY'),
      diagnosis: comparison.kind === 'byte_equal'
        ? '与渲染后骨架字节相等'
        : '与渲染后骨架仅换行符不同，已忽略',
    };
  }
  return {
    index: 4,
    target_path: targetRel,
    template_source: tplRel,
    status: 'POPULATED',
    hash_template: comparison.templateHash,
    hash_target: comparison.targetHash,
    diff_summary: unifiedDiffSummary(comparison.templateText, comparison.targetText, 50),
    planned_strategy: strategyText(4, 'POPULATED'),
    diagnosis: '已被用户编辑（与默认骨架不一致）',
  };
}

// ---- 第 5 项: doc/module-catalog.yaml --------------------------------------
function inspect05(env: InspectorEnv): Inspection {
  const targetRel = env.cfg.paths.module_catalog;
  const targetAbs = path.join(env.projectRoot, targetRel);
  const txt = safeReadText(targetAbs);
  if (txt === null) {
    return {
      index: 5,
      target_path: targetRel,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(5, 'MISSING'),
      diagnosis: `${targetRel} 不存在`,
    };
  }
  let parsed: any;
  try { parsed = YAML.parse(txt); } catch (e) {
    return {
      index: 5,
      target_path: targetRel,
      template_source: null,
      status: 'POPULATED',
      hash_template: null,
      hash_target: sha256(txt),
      diff_summary: `YAML 解析失败：${(e as Error).message}`,
      planned_strategy: strategyText(5, 'POPULATED'),
      diagnosis: 'YAML 解析失败（永不覆盖，需用户排查）',
    };
  }
  const modules = Array.isArray(parsed?.modules) ? parsed.modules : [];
  if (modules.length === 0) {
    return {
      index: 5,
      target_path: targetRel,
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: sha256(txt),
      diff_summary: null,
      planned_strategy: strategyText(5, 'EMPTY'),
      diagnosis: 'modules: [] 空骨架',
    };
  }
  return {
    index: 5,
    target_path: targetRel,
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: sha256(txt),
    diff_summary: null,
    planned_strategy: strategyText(5, 'POPULATED'),
    diagnosis: `已积累 ${modules.length} 个 module 画像`,
  };
}

// ---- 第 6 项: doc/glossary.yaml --------------------------------------------
function inspect06(env: InspectorEnv): Inspection {
  const targetRel = env.cfg.paths.glossary;
  const targetAbs = path.join(env.projectRoot, targetRel);
  const txt = safeReadText(targetAbs);
  if (txt === null) {
    return {
      index: 6,
      target_path: targetRel,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(6, 'MISSING'),
      diagnosis: `${targetRel} 不存在`,
    };
  }
  let parsed: any;
  try { parsed = YAML.parse(txt); } catch (e) {
    return {
      index: 6,
      target_path: targetRel,
      template_source: null,
      status: 'POPULATED',
      hash_template: null,
      hash_target: sha256(txt),
      diff_summary: `YAML 解析失败：${(e as Error).message}`,
      planned_strategy: strategyText(6, 'POPULATED'),
      diagnosis: 'YAML 解析失败（永不覆盖，需用户排查）',
    };
  }
  const terms = Array.isArray(parsed?.terms) ? parsed.terms : [];
  if (terms.length === 0) {
    return {
      index: 6,
      target_path: targetRel,
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: sha256(txt),
      diff_summary: null,
      planned_strategy: strategyText(6, 'EMPTY'),
      diagnosis: 'terms: [] 空骨架',
    };
  }
  return {
    index: 6,
    target_path: targetRel,
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: sha256(txt),
    diff_summary: null,
    planned_strategy: strategyText(6, 'POPULATED'),
    diagnosis: `已积累 ${terms.length} 个术语`,
  };
}

// ---- 第 7 项: doc/glossary-seed.txt ----------------------------------------
function inspect07(env: InspectorEnv): Inspection {
  const targetRel = env.cfg.paths.glossary_seed;
  const targetAbs = path.join(env.projectRoot, targetRel);
  const tplRel = 'skills/project/framework-init/templates/glossary-seed.skeleton.txt';
  const tplAbs = path.join(FRAMEWORK_ROOT, tplRel);

  const tgBuf = safeReadBuffer(targetAbs);
  const tplBuf = safeReadBuffer(tplAbs);
  if (tgBuf === null) {
    return {
      index: 7,
      target_path: targetRel,
      template_source: tplRel,
      status: 'MISSING',
      hash_template: tplBuf !== null ? sha256(tplBuf) : null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(7, 'MISSING'),
      diagnosis: `${targetRel} 不存在`,
    };
  }
  if (tplBuf === null) {
    return {
      index: 7,
      target_path: targetRel,
      template_source: tplRel,
      status: 'POPULATED',
      hash_template: null,
      hash_target: sha256(tgBuf),
      diff_summary: '骨架模板不可读',
      planned_strategy: strategyText(7, 'POPULATED'),
      diagnosis: '骨架模板不可读，记为 POPULATED',
    };
  }
  const comparison = compareTextArtifact(tplBuf, tgBuf);
  if (comparison.kind === 'byte_equal' || comparison.kind === 'eol_only') {
    return {
      index: 7,
      target_path: targetRel,
      template_source: tplRel,
      status: 'EMPTY',
      hash_template: comparison.templateHash,
      hash_target: comparison.targetHash,
      diff_summary: comparison.kind === 'byte_equal' ? 'no diff' : eolOnlyDiffSummary(),
      planned_strategy: strategyText(7, 'EMPTY'),
      diagnosis: comparison.kind === 'byte_equal'
        ? '与骨架字节相等'
        : '与骨架仅换行符不同，已忽略',
    };
  }
  return {
    index: 7,
    target_path: targetRel,
    template_source: tplRel,
    status: 'POPULATED',
    hash_template: comparison.templateHash,
    hash_target: comparison.targetHash,
    diff_summary: unifiedDiffSummary(comparison.templateText, comparison.targetText, 50),
    planned_strategy: strategyText(7, 'POPULATED'),
    diagnosis: '已被用户编辑（与骨架不一致）',
  };
}

// ---- 第 8 项: doc/features/ ------------------------------------------------
function inspect08(env: InspectorEnv): Inspection {
  const targetRel = env.cfg.paths.features_dir;
  const targetAbs = path.join(env.projectRoot, targetRel);
  if (!existsAbs(targetAbs)) {
    return {
      index: 8,
      target_path: targetRel + '/',
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(8, 'MISSING'),
      diagnosis: '目录不存在',
    };
  }
  if (!isDir(targetAbs)) {
    return {
      index: 8,
      target_path: targetRel + '/',
      template_source: null,
      status: 'POPULATED',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(8, 'POPULATED'),
      diagnosis: `路径存在但不是目录：${targetRel}`,
    };
  }
  const entries = fs.readdirSync(targetAbs).filter(n => n !== '.gitkeep');
  if (entries.length === 0) {
    return {
      index: 8,
      target_path: targetRel + '/',
      template_source: null,
      status: 'EMPTY',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(8, 'EMPTY'),
      diagnosis: '空目录或仅含 .gitkeep',
    };
  }
  return {
    index: 8,
    target_path: targetRel + '/',
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: null,
    diff_summary: null,
    planned_strategy: strategyText(8, 'POPULATED'),
    diagnosis: `已含 ${entries.length} 个 feature 子项`,
  };
}

// ---- 第 9 项: framework/harness/node_modules/ts-node/package.json ----------
// 严格用 fs.existsSync——避免被宿主忽略规则误判为缺失（修了上次 81d454c 的事故）。
function inspect09(_env: InspectorEnv): Inspection {
  const targetRel = frameworkLogicalRelPath('harness', 'node_modules', 'ts-node', 'package.json');
  const targetAbs = path.join(HARNESS_ROOT, 'node_modules', 'ts-node', 'package.json');
  const exists = fs.existsSync(targetAbs);
  if (!exists) {
    return {
      index: 9,
      target_path: targetRel,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(9, 'MISSING'),
      diagnosis: 'ts-node 未安装（S3 harness-install 将 npm install）',
    };
  }
  return {
    index: 9,
    target_path: targetRel,
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: null,
    diff_summary: null,
    planned_strategy: strategyText(9, 'POPULATED'),
    diagnosis: 'ts-node 已安装（fs.existsSync 命中）',
  };
}

// ---- 第 10 项: framework.local.json DevEco installPath -----------------------
function inspect10(env: InspectorEnv): Inspection {
  const targetRel = 'framework.local.json:toolchain.devEcoStudio.installPath';
  const installPath = env.cfg.localDevecoInstallPath;
  if (!installPath) {
    return {
      index: 10,
      target_path: targetRel,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(10, 'MISSING'),
      diagnosis: 'framework.local.json 缺失或未配置 toolchain.devEcoStudio.installPath',
    };
  }
  const exists = existsAbs(installPath);
  if (!exists) {
    return {
      index: 10,
      target_path: targetRel,
      template_source: null,
      status: 'MISSING',
      hash_template: null,
      hash_target: null,
      diff_summary: null,
      planned_strategy: strategyText(10, 'MISSING'),
      diagnosis: `installPath="${installPath}" 在文件系统中不存在`,
    };
  }
  return {
    index: 10,
    target_path: targetRel,
    template_source: null,
    status: 'POPULATED',
    hash_template: null,
    hash_target: null,
    diff_summary: null,
    planned_strategy: strategyText(10, 'POPULATED'),
    diagnosis: `installPath="${installPath}" 路径存在`,
  };
}

/**
 * adapter.yaml 中声明为 auto_overwrite 的模板：在 init 脚本 harness PASS 后，
 * 将实例根目标与 framework 模板对齐；已存在且内容不同则先备份至 .framework-backup/<UTC>/
 */
function applyInitMechanismSync(
  projectRoot: string,
  adapter: AdapterDescriptor,
  options?: { ownedByTask?: Set<string>; includeTargets?: Set<string> },
): {
  results: import('./utils/init-sync-telemetry').SyncTemplateResult[];
  syncedFiles: number;
  backupRelDir: string | null;
} {
  let syncedFiles = 0;
  let backupRelDir: string | null = null;
  const results: import('./utils/init-sync-telemetry').SyncTemplateResult[] = [];
  const owned = options?.ownedByTask;
  const includeTargets = options?.includeTargets;

  for (const f of adapter.templateFiles) {
    if (f.update_policy !== 'auto_overwrite' || f.kind === 'materialized') continue;

    const targetRel = f.targetRel.replace(/\\/g, '/');
    if (includeTargets && !includeTargets.has(targetRel)) continue;
    if (owned?.has(targetRel)) {
      results.push({ targetRel, effect: 'delegated' });
      continue;
    }

    const tplAbs = path.join(FRAMEWORK_ROOT, f.templateRel);
    const tgAbs = path.join(projectRoot, f.targetRel);
    const tplBuf = safeReadBuffer(tplAbs);
    if (tplBuf === null) {
      process.stderr.write(`[check-init] mechanism sync skip（模板缺失）：${f.templateRel}\n`);
      continue;
    }

    // G1b（plan e8f5a2c7）：structured_upsert——宿主共享 JSON 只 reconcile framework 自有
    // 条目（ownership key=command），第三方条目/顶层/未知字段保留；目标 JSON 非法阻断提示、
    // 绝不整文件覆盖（也不备份重写——那等于覆盖）。
    if (f.kind === 'structured_upsert') {
      const upsert = computeHooksConfigFileUpsert(tgAbs, tplBuf.toString('utf-8'), projectRoot);
      if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
        // 第七轮 codex P1-2：blocked 须可见传播（不再记 unchanged 静默）——effect: 'blocked'
        // 进 telemetry，checker 侧 hooks_config_target_compatible 检查同判据产 BLOCKER。
        process.stderr.write(
          `[check-init] hooks_config sync BLOCKED（不覆盖宿主文件）：${targetRel} —— ${upsert.note ?? '目标非法'}\n`,
        );
        results.push({ targetRel, effect: 'blocked' });
        continue;
      }
      if (upsert.status === 'unchanged') {
        results.push({ targetRel, effect: 'unchanged' });
        continue;
      }
      fs.mkdirSync(path.dirname(tgAbs), { recursive: true });
      fs.writeFileSync(tgAbs, upsert.nextText!, 'utf-8');
      syncedFiles++;
      results.push({ targetRel, effect: upsert.status === 'created' ? 'created' : 'updated' });
      continue;
    }

    const tgBuf = safeReadBuffer(tgAbs);
    if (tgBuf === null) {
      fs.mkdirSync(path.dirname(tgAbs), { recursive: true });
      fs.writeFileSync(tgAbs, tplBuf);
      syncedFiles++;
      results.push({ targetRel, effect: 'created' });
      continue;
    }

    const cmp = compareTextArtifact(tplBuf, tgBuf);
    if (cmp.kind === 'byte_equal' || cmp.kind === 'eol_only') {
      results.push({ targetRel, effect: 'unchanged' });
      continue;
    }

    if (!backupRelDir) {
      const stamp = nowStamp();
      backupRelDir = `.framework-backup/${stamp}`;
      fs.mkdirSync(path.join(projectRoot, backupRelDir), { recursive: true });
    }
    const backupAbs = path.join(projectRoot, backupRelDir, f.targetRel);
    fs.mkdirSync(path.dirname(backupAbs), { recursive: true });
    fs.copyFileSync(tgAbs, backupAbs);
    fs.writeFileSync(tgAbs, tplBuf);
    syncedFiles++;
    results.push({ targetRel, effect: 'updated' });
  }

  return { results, syncedFiles, backupRelDir };
}

/**
 * S2 智能模式下 `auto_overwrite` 的 adapter 机制段已由 check-init 在 PASS 后自动对齐，
 * 不进入结构化 Q 收集；此处返回「实际需要用户在 0.3.4 收 y/n」的 inspection 行。
 */
export function inspectionsForInit034Prompt(inspections: Inspection[]): Inspection[] {
  return inspections.filter(ins => {
    if (ins.status !== 'POPULATED') return false;
    if (ins.index === 1 || ins.index === 2) return true;
    if (ins.index === 3) return ins.update_policy !== 'auto_overwrite';
    return false;
  });
}

// --------------------------------------------------------------------------
// 主流程
// --------------------------------------------------------------------------

function resolveAdapterPick(
  cfg: RawFrameworkConfig,
  adapterHint?: string | null,
): { name: string | null; source: string } {
  const cli = (adapterHint ?? '').trim();
  if (cli) return { name: cli, source: 'cli_flag:--adapter' };
  if (cfg.agentAdapter) return { name: cfg.agentAdapter, source: 'framework.config.json:agent_adapter' };
  return { name: null, source: '' };
}

function resolveAdapterName(ctx: CheckContext, cfg: RawFrameworkConfig): {
  name: string | null;
  source: string;
} {
  return resolveAdapterPick(cfg, ctx.adapter);
}

export interface InitProbeOptions {
  projectRoot: string;
  /** harness --adapter 或 planner adapter override */
  adapterHint?: string | null;
}

export interface InitProbeResult {
  mode: InitMode;
  adapterPick: { name: string | null; source: string };
  adapter: AdapterDescriptor | null;
  cfg: RawFrameworkConfig;
  renderEnv: RenderEnv | null;
  inspections: Inspection[];
  /** t7（f3a8c6d2）：framework 发布包身份（复用 framework-integrity 同一 manifest loader） */
  framework_identity: FrameworkPackageIdentity;
}

function prepareAdapterForProbe(
  adapterPick: { name: string | null; source: string },
  cfg: RawFrameworkConfig,
  projectRoot: string,
): AdapterDescriptor | null {
  if (!adapterPick.name) return null;
  const adapter = loadAdapter(adapterPick.name);
  if (adapter.yamlParseable && adapter.name === 'generic') {
    const bundle = resolveBundleForInitInspect(adapterPick.name, cfg, projectRoot);
    if (bundle) {
      applyGenericAdapterBundle(adapter, bundle);
    }
  }
  return adapter;
}

/** 纯只读 init 探测：10 项 inspection，零项目根写盘（副作用仅 init-orchestrate S3 任务） */
export function runInitProbe(options: InitProbeOptions): InitProbeResult {
  const cfg = loadRawFrameworkConfig(options.projectRoot);
  const mode: InitMode = cfg.exists ? 'update' : 'create'; // 读不成的配置也是已有配置，不能按新工程处理
  const adapterPick = resolveAdapterPick(cfg, options.adapterHint);
  const adapter = prepareAdapterForProbe(adapterPick, cfg, options.projectRoot);
  const renderEnv = buildRenderEnv(cfg, adapter, options.projectRoot);
  const inspectorEnv: InspectorEnv = {
    projectRoot: options.projectRoot,
    cfg,
    adapter,
    renderEnv,
  };
  const inspections: Inspection[] = [
    inspect01(inspectorEnv),
    inspect02(inspectorEnv),
    ...inspect03(inspectorEnv),
    inspect04(inspectorEnv),
    inspect05(inspectorEnv),
    inspect06(inspectorEnv),
    inspect07(inspectorEnv),
    inspect08(inspectorEnv),
    inspect09(inspectorEnv),
    inspect10(inspectorEnv),
  ];
  // 框架发布包身份——check-init 与 visual-feedback 共用同一个非阻断 package identity loader
  const framework_identity = readFrameworkPackageIdentity(FRAMEWORK_ROOT);
  return { mode, adapterPick, adapter, cfg, renderEnv, inspections, framework_identity };
}

function buildStdoutTable(report: CheckInitReport): string {
  // check-init 体检表（6 列；#3 可展开）
  const identityLine = report.framework_identity
    ? formatFrameworkPackageIdentity(report.framework_identity)
    : 'framework 包身份: 未探测';
  const header = [
    `Init 体检报告 [mode=${report.mode}, adapter=${report.adapter ?? 'N/A'}]`,
    `生成时间: ${report.generated_at}`,
    `verdict: ${report.verdict}${report.blockers.length > 0 ? `（${report.blockers.length} BLOCKER）` : ''}`,
    identityLine,
  ].join('\n');

  const cols = ['#', '产物', '状态', 'update_policy', '计划动作', '诊断'];
  const policyCol = (i: Inspection): string => {
    if (i.index !== 3) return '—';
    if (i.update_policy === 'auto_overwrite') return 'auto_overwrite';
    if (i.update_policy === 'prompt_if_changed') return 'prompt_if_changed';
    return '—';
  };
  const rows: string[][] = report.inspections.map(i => [
    String(i.index),
    i.target_path,
    i.status,
    policyCol(i),
    i.planned_strategy,
    i.diagnosis,
  ]);
  const widths = cols.map((c, idx) =>
    Math.max(c.length, ...rows.map(r => visualWidth(r[idx]))),
  );

  function pad(s: string, w: number): string {
    const vis = visualWidth(s);
    if (vis >= w) return s;
    return s + ' '.repeat(w - vis);
  }

  const fmtRow = (r: string[]): string =>
    '| ' + r.map((c, i) => pad(c, widths[i])).join(' | ') + ' |';

  const sep = '|' + widths.map(w => '-'.repeat(w + 2)).join('|') + '|';

  const lines: string[] = [header, '', fmtRow(cols), sep, ...rows.map(fmtRow)];

  if (report.blockers.length > 0) {
    lines.push('');
    lines.push('BLOCKER:');
    report.blockers.forEach(b => lines.push(`  - ${b}`));
  }
  return lines.join('\n');
}

/** 估算字符串可视宽度（CJK 字符按 2，其他按 1）。 */
function visualWidth(s: string): number {
  let w = 0;
  for (const ch of s) {
    // U+4E00–U+9FFF（CJK 基础），U+3000–U+303F（CJK 标点），U+FF00–U+FFEF（半全角）
    const cp = ch.codePointAt(0) ?? 0;
    if (
      (cp >= 0x4E00 && cp <= 0x9FFF) ||
      (cp >= 0x3000 && cp <= 0x303F) ||
      (cp >= 0xFF00 && cp <= 0xFFEF) ||
      (cp >= 0x2E80 && cp <= 0x2EFF) ||
      (cp >= 0xAC00 && cp <= 0xD7A3) ||
      (cp >= 0x3040 && cp <= 0x30FF)
    ) {
      w += 2;
    } else {
      w += 1;
    }
  }
  return w;
}

function writeJsonReport(harnessRoot: string, report: CheckInitReport): string {
  const stamp = nowStamp();
  const dir = path.join(harnessRoot, 'reports', '_global', 'init', stamp);
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, 'check-init.json');
  fs.writeFileSync(file, JSON.stringify(report, null, 2), 'utf-8');
  return file;
}

// --------------------------------------------------------------------------
// PhaseChecker 实现
// --------------------------------------------------------------------------

const checker: PhaseChecker = {
  phase: 'init',

  async check(ctx: CheckContext): Promise<CheckResult[]> {
    const probe = runInitProbe({ projectRoot: ctx.projectRoot, adapterHint: ctx.adapter });
    const { mode, adapterPick, adapter, cfg, inspections } = probe;
    const blockers: string[] = [];

    // 1. adapter_yaml_resolvable
    let adapterCheckResult: CheckResult;
    if (!adapterPick.name) {
      adapterCheckResult = {
        id: 'adapter_yaml_resolvable',
        category: 'structure',
        description: '选定 adapter 的 adapter.yaml 必须可解析',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: 'adapter 未指定：CREATE 模式下必须显式传 --adapter；UPDATE 模式下需 framework.config.json.agent_adapter 字段。',
        suggestion: '在命令行追加 --adapter <实例所选 adapter 目录名>，或检查 framework.config.json 的 agent_adapter 字段（须与 framework/agents/* 对齐）',
      };
      blockers.push('adapter_yaml_resolvable: adapter 未指定');
    } else if (!adapter) {
      adapterCheckResult = {
        id: 'adapter_yaml_resolvable',
        category: 'structure',
        description: '选定 adapter 的 adapter.yaml 必须可解析',
        severity: 'BLOCKER',
        status: 'FAIL',
        details: 'adapter 装载失败',
      };
      blockers.push('adapter_yaml_resolvable: adapter 装载失败');
    } else {
      if (!adapter.yamlExists) {
        adapterCheckResult = {
          id: 'adapter_yaml_resolvable',
          category: 'structure',
          description: '选定 adapter 的 adapter.yaml 必须可解析',
          severity: 'BLOCKER',
          status: 'FAIL',
          details: `framework/agents/${adapter.name}/adapter.yaml 不存在`,
          affected_files: [`framework/agents/${adapter.name}/adapter.yaml`],
        };
        blockers.push(`adapter_yaml_resolvable: framework/agents/${adapter.name}/adapter.yaml 不存在`);
      } else if (!adapter.yamlParseable) {
        adapterCheckResult = {
          id: 'adapter_yaml_resolvable',
          category: 'structure',
          description: '选定 adapter 的 adapter.yaml 必须可解析',
          severity: 'BLOCKER',
          status: 'FAIL',
          details: `adapter.yaml 解析失败：${adapter.parseError ?? '未知'}`,
          affected_files: [path.relative(ctx.projectRoot, adapter.yamlPath).replace(/\\/g, '/')],
        };
        blockers.push(`adapter_yaml_resolvable: ${adapter.parseError ?? '解析失败'}`);
      } else {
        adapterCheckResult = {
          id: 'adapter_yaml_resolvable',
          category: 'structure',
          description: '选定 adapter 的 adapter.yaml 必须可解析',
          severity: 'BLOCKER',
          status: 'PASS',
          details: `adapter=${adapter.name}（来源: ${adapterPick.source}），entry=${adapter.entryFile?.targetRel ?? '<none>'}，模板文件 ${adapter.templateFiles.length} 个`,
        };
      }
    }

    // 2. template_files_resolvable
    let tplResolveResult: CheckResult;
    if (adapter && adapter.yamlParseable) {
      const broken = adapter.declaredTemplatePaths.filter(p => !p.exists);
      if (broken.length === 0) {
        tplResolveResult = {
          id: 'template_files_resolvable',
          category: 'structure',
          description: 'adapter.yaml 声明的所有 template_path/template_dir 必须真实存在',
          severity: 'BLOCKER',
          status: 'PASS',
          details: `${adapter.declaredTemplatePaths.length} 条 template 路径全部可定位`,
        };
      } else {
        tplResolveResult = {
          id: 'template_files_resolvable',
          category: 'structure',
          description: 'adapter.yaml 声明的所有 template_path/template_dir 必须真实存在',
          severity: 'BLOCKER',
          status: 'FAIL',
          details: `${broken.length} 条 template 路径不存在：\n` +
            broken.map(b => `  - [${b.field}] ${path.relative(FRAMEWORK_ROOT, b.abs).replace(/\\/g, '/')}`).join('\n'),
          affected_files: broken.map(b => path.relative(FRAMEWORK_ROOT, b.abs).replace(/\\/g, '/')),
          suggestion: '检查 adapter.yaml 字段是否拼写错误，或对应模板尚未在 framework/agents/<adapter>/templates/ 下添加',
        };
        blockers.push(`template_files_resolvable: ${broken.length} template paths missing`);
      }
    } else {
      // adapter 不可用 → 跳过本检查
      tplResolveResult = {
        id: 'template_files_resolvable',
        category: 'structure',
        description: 'adapter.yaml 声明的所有 template_path/template_dir 必须真实存在',
        severity: 'BLOCKER',
        status: 'SKIP',
        details: 'adapter 不可用，跳过模板路径解析',
      };
    }

    // 2b. hooks_config 目标兼容性（G1b 第七轮 codex P1-2：非法 JSON/schema 不兼容须
    // BLOCKER 传播，不得靠 stderr 打印 + effect unchanged 静默过检）
    // 第十轮 codex P1 同根因：只查选定 adapter 会漏 secondary（materialize-adapter:<name>
    // 会以各自 adapter 写盘）——巡检覆盖全部 materialized adapters 的 structured_upsert 目标。
    let hooksConfigResult: CheckResult | null = null;
    if (adapter && adapter.yamlParseable) {
      const structuredFiles = adapter.templateFiles.filter(f => f.kind === 'structured_upsert');
      const seenTargets = new Set(structuredFiles.map(f => f.targetRel));
      const declared = Array.isArray(cfg.raw?.materialized_adapters)
        ? (cfg.raw.materialized_adapters as unknown[]).filter(
            (n): n is string => typeof n === 'string' && n.trim().length > 0,
          )
        : [];
      for (const name of declared) {
        if (name.trim() === adapter.name) continue;
        try {
          const secondary = loadAdapter(name.trim());
          if (!secondary.yamlParseable) continue; // 装载问题归 adapter_yaml_resolvable 口径
          for (const f of secondary.templateFiles) {
            if (f.kind !== 'structured_upsert' || seenTargets.has(f.targetRel)) continue;
            seenTargets.add(f.targetRel);
            structuredFiles.push(f);
          }
        } catch {
          continue;
        }
      }
      if (structuredFiles.length > 0) {
        const problems: string[] = [];
        for (const f of structuredFiles) {
          const tplBuf = safeReadBuffer(path.join(FRAMEWORK_ROOT, f.templateRel));
          if (tplBuf === null) continue; // 模板缺失归 template_files_resolvable
          const upsert = computeHooksConfigFileUpsert(
            path.join(ctx.projectRoot, f.targetRel),
            tplBuf.toString('utf-8'),
            ctx.projectRoot,
          );
          if (upsert.status === 'invalid_json' || upsert.status === 'invalid_schema') {
            problems.push(`${f.targetRel}: ${upsert.note ?? upsert.status}`);
          }
        }
        if (problems.length > 0) {
          hooksConfigResult = {
            id: 'hooks_config_target_compatible',
            category: 'structure',
            description: 'hooks_config 目标文件（宿主共享 hook 注册表）必须是合法 JSON 且 schema 兼容，方可结构化 upsert',
            severity: 'BLOCKER',
            status: 'FAIL',
            details: `hooks_config 目标不可安全合并（framework 不整文件覆盖宿主共享配置）：\n` +
              problems.map(p => `  - ${p}`).join('\n'),
            suggestion: '请人工修复目标文件（hooks 须为对象、受管 event 须为数组、JSON 须合法）后重跑 init；framework 无权替换宿主自有 hook 配置。',
            affected_files: structuredFiles.map(f => f.targetRel),
          };
          blockers.push(`hooks_config_target_compatible: ${problems.length} 个目标不可安全合并`);
        } else {
          hooksConfigResult = {
            id: 'hooks_config_target_compatible',
            category: 'structure',
            description: 'hooks_config 目标文件（宿主共享 hook 注册表）必须是合法 JSON 且 schema 兼容，方可结构化 upsert',
            severity: 'BLOCKER',
            status: 'PASS',
            details: `${structuredFiles.length} 个 hooks_config 目标可安全结构化合并（或待创建）`,
          };
        }
      }
    }

    // 3. 10 项体检（只读 probe，副作用见 init-orchestrate S3 任务）
    const incomplete = inspections.filter(i =>
      !['MISSING', 'EMPTY', 'POPULATED'].includes(i.status));
    const shapeOk = validateInspectionShape(inspections);
    const tableCompleteResult: CheckResult =
      incomplete.length === 0 && shapeOk
        ? {
          id: 'inspection_table_complete',
          category: 'structure',
          description: '基线体检项（含第 3 项可展开）全部能给出 MISSING/EMPTY/POPULATED 判定且行数合法',
          severity: 'BLOCKER',
          status: 'PASS',
          details: `判定齐全：共 ${inspections.length} 行（索引 1–2、4–10 各恰好 1 行；索引 3≥1 行）`,
        }
        : (() => {
          const parts: string[] = [];
          if (incomplete.length > 0) {
            blockers.push(`inspection_table_complete: ${incomplete.length} 行无法判定`);
            parts.push(`${incomplete.length} 行状态非法：\n` +
              incomplete.map(i => `  - #${i.index} ${i.target_path}`).join('\n'));
          }
          if (!shapeOk) {
            blockers.push('inspection_table_complete: 体检行数/shape 不符合基线（应为 #1 #2 各 1 行、#3≥1 行、#4–#10 各 1 行）');
            parts.push('索引 1–2、4–10 须各出现恰好 1 行；索引 3 须至少 1 行（可展开多行）');
          }
          return {
            id: 'inspection_table_complete',
            category: 'structure',
            description: '基线体检项（含第 3 项可展开）shape 与三态合法',
            severity: 'BLOCKER',
            status: 'FAIL',
            details: parts.join('\n\n'),
          };
        })();

    // 5. diff_for_populated_provided
    const diffMissing = inspections.filter(i => {
      if (i.status !== 'POPULATED') return false;
      // 只对"有 template 对照"的项要求 hash + diff（第 2/3/4/7 项）
      if (![2, 3, 4, 7].includes(i.index)) return false;
      return !i.hash_template || !i.hash_target || !i.diff_summary;
    });
    const diffResult: CheckResult = diffMissing.length === 0
      ? {
          id: 'diff_for_populated_provided',
          category: 'traceability',
          description: '每个 POPULATED 模板项必须附带 hash + diff_summary',
          severity: 'BLOCKER',
          status: 'PASS',
          details: 'POPULATED 模板项的 hash 与 diff_summary 字段齐全',
        }
      : (() => {
          blockers.push(`diff_for_populated_provided: ${diffMissing.length} 项缺 hash/diff`);
          return {
            id: 'diff_for_populated_provided',
            category: 'traceability',
            description: '每个 POPULATED 模板项必须附带 hash + diff_summary',
            severity: 'BLOCKER',
            status: 'FAIL',
            details: `${diffMissing.length} 项 POPULATED 模板项缺字段：\n` +
              diffMissing.map(i => `  - #${i.index} ${i.target_path}`).join('\n'),
          };
        })();

    const ins1UserGap = inspections.find(i => i.index === 1 && i.config_user_required_gap);
    if (ins1UserGap) {
      blockers.push(`framework.config.json: ${ins1UserGap.diagnosis}`);
    }

    // 6. 装配 check-init.json + stdout 体检表（#3 可展开多行；check-init.json schema_version 1.1）
    const verdict: 'PASS' | 'FAIL' = blockers.length > 0 ? 'FAIL' : 'PASS';

    const report: CheckInitReport = {
      schema_version: '1.1',
      mode,
      adapter: adapterPick.name,
      inspections,
      blockers,
      verdict,
      generated_at: new Date().toISOString(),
      // t7（f3a8c6d2）：framework 包身份随 check-init.json 落盘（S1 probe 同源）
      framework_identity: probe.framework_identity,
    };

    let writtenPath: string | null = null;
    try {
      writtenPath = writeJsonReport(HARNESS_ROOT, report);
    } catch (e) {
      // 写报告失败不影响判定，但要记录
      console.error(`[check-init] 写 check-init.json 失败：${(e as Error).message}`);
    }

    // stdout 体检表（供 S1 探测原样搬运）。环境变量 CHECK_INIT_QUIET=1 时
    // 抑制（fixture 单测使用，避免污染 jest 输出）。
    if (!process.env.CHECK_INIT_QUIET) {
      console.log('\n========== check-init: 体检表（脚本生成，AI 仅搬运） ==========');
      console.log(buildStdoutTable(report));
      if (writtenPath) {
        console.log(`\nJSON 报告: ${path.relative(ctx.projectRoot, writtenPath).replace(/\\/g, '/')}`);
      }
      console.log('========== end check-init ==========\n');
    }

    // goal_capability — optional WARN only（goal-runner preflight 才 BLOCKER）
    let goalCapResult: CheckResult;
    if (adapter && adapter.yamlParseable) {
      const gc = loadGoalCapability(ctx.frameworkRoot, adapter.name);
      if (!gc.present) {
        goalCapResult = {
          id: 'goal_capability_declared',
          category: 'structure',
          description: 'adapter goal_capability 可选声明（goal-runner 需要）',
          severity: 'MINOR',
          status: 'WARN',
          details: 'goal_capability 未声明；不使用 goal-runner 可忽略',
        };
      } else if (!gc.valid) {
        goalCapResult = {
          id: 'goal_capability_declared',
          category: 'structure',
          description: 'adapter goal_capability 可选声明（goal-runner 需要）',
          severity: 'MINOR',
          status: 'WARN',
          details: gc.issues.join('; '),
        };
      } else {
        goalCapResult = {
          id: 'goal_capability_declared',
          category: 'structure',
          description: 'adapter goal_capability 可选声明（goal-runner 需要）',
          severity: 'MINOR',
          status: 'PASS',
          details: `mode=${gc.capability?.mode ?? 'unknown'}`,
        };
      }
    } else {
      goalCapResult = {
        id: 'goal_capability_declared',
        category: 'structure',
        description: 'adapter goal_capability 可选声明（goal-runner 需要）',
        severity: 'MINOR',
        status: 'WARN',
        details: 'adapter 未解析，跳过 goal_capability 检查',
      };
    }

    // 7. 返回 CheckResult[]：聚合检查 + 11 个 inspection 详情（INFO 级别）
    const results: CheckResult[] = [
      adapterCheckResult,
      tplResolveResult,
      ...(hooksConfigResult ? [hooksConfigResult] : []),
      tableCompleteResult,
      diffResult,
      goalCapResult,
      // t7（f3a8c6d2）：framework 发布包身份——非阻断诊断（PASS/WARN/SKIP，绝不 FAIL）
      buildFrameworkIdentityResult(probe.framework_identity),
    ];
    for (const ins of inspections) {
      const policyTag =
        ins.index === 3 && ins.update_policy
          ? ` update_policy=${ins.update_policy}`
          : '';
      results.push({
        id: `inspection_${String(ins.index).padStart(2, '0')}_${shortKey(ins.target_path)}`,
        category: 'traceability',
        description: `#${ins.index} ${ins.target_path}`,
        severity: 'MINOR',
        status: ins.status === 'MISSING' ? 'WARN' : 'PASS', // 状态非裁定，只为可读
        details: `[${ins.status}]${policyTag} ${ins.diagnosis}` +
          (ins.diff_summary && ins.diff_summary !== 'no diff'
            ? `\n${truncate(ins.diff_summary, 600)}`
            : ''),
      });
    }
    return results;
  },
};

function shortKey(p: string): string {
  return p
    .replace(/[\\\/<>:".|? *]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_|_$/g, '')
    .slice(0, 60);
}

function truncate(s: string, n: number): string {
  return s.length <= n ? s : s.slice(0, n) + '… (truncated)';
}

export default checker;

// --------------------------------------------------------------------------
// 给单测使用的导出 —— 只暴露纯函数 / 装载器，不暴露内部状态
// --------------------------------------------------------------------------

export const __testing = {
  loadRawFrameworkConfig,
  loadAdapter,
  buildRenderEnv,
  renderTemplate,
  inspect01,
  inspect02,
  inspect03,
  inspect04,
  inspect05,
  inspect06,
  inspect07,
  inspect08,
  inspect09,
  inspect10,
  buildStdoutTable,
  unifiedDiffSummary,
  normalizeEol,
  resolveArchitectureSkeletonSource,
  compareTextArtifact,
  parseUpdatePolicy,
  inspectionsForInit034Prompt,
  applyDeprecatedArtifactsCleanup,
  applyInitMechanismSync,
  applyGenericAdapterBundle,
  resolveBundleForInitInspect,
  runInitProbe,
};
