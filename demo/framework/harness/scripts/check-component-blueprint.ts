import * as fs from 'fs';
import * as path from 'path';
import * as YAML from 'yaml';
import minimist from 'minimist';
import {
  ComponentBlueprintResolutionError, BLUEPRINT_SCHEMA, asRecord, asRecords, type BlueprintRecord,
} from './utils/component-blueprint-model';
import {
  componentBlueprintPath, loadCanonicalBlueprint,
  resolveComponentBlueprintRef,
  validateComponentBlueprintRefShape,
} from './utils/component-blueprint-path';
import { validateComponentBlueprint, isSmallBlueprintRequest, type ComponentBlueprintValidationContext } from './utils/component-blueprint-validator';
import { prepareDesignRequest, prepareDesignRequestWithSource, bindDesignRequestBlueprint, createDesignPreparationWrite, readDesignGoalOrigin, requestTestingScope, type DesignPreparationWrite } from './utils/automatic-request';
import { parseUserDeadlineAt } from './utils/goal-manifest';
import { enumerateCanonicalChangeUnitIds } from './utils/change-unit-path';
import { currentScopeItems, sameCurrentScopeItem, type CurrentScopeItem } from './utils/blueprint-requirement-traceability';
import { loadEventsJsonlStrict } from './utils/goal-runner-phase';
import { realProjectPath, validateProjectRelativePath } from './utils/project-relative-path';
import { resolveProbeFrameworkRoot } from '../repo-layout';
import { deriveContentImpact } from './utils/content-impact';
import { selectBlueprintRequestContent } from './utils/blueprint-skill-projection';
import type { AcceptanceSpec } from './utils/types';
import { prepareDesignExtensions, renderDesignExtensionPreparation } from './utils/design-extension-preparation';
import { inspectBlueprintReview, materializeBlueprintReview } from './utils/blueprint-review-materialization';
import { describeDesignPublication, designPublicationSummary, prepareDesignPublication, readPublicationStatus, type PublicationResponse } from './utils/design-publication';
import { deliverDirectDesignPublication } from './utils/direct-design-publication';
import {
  validateBlueprintReviewFeedback,
  validateBlueprintReviewPublication,
  validateRequirementSourceMaterialization,
} from './utils/blueprint-host-seams';

interface CliArgs {
  'design-intent'?: string;
  'external-source'?: string;
  'user-deadline-at'?: string;
  'project-root'?: string;
  blueprint?: string;
  ref?: string;
  /** M7 seam 1：宿主物化的来源材料（requirement-source-materialization@1）JSON 路径。 */
  materialization?: string;
  /** M7 seam 2：待核对的评审投影 Markdown 路径（零新设计事实 + derived_from 绑定）。 */
  projection?: string;
  /** M7 seam 3：宿主结构化评审反馈（blueprint-review-feedback@1）JSON 路径。 */
  feedback?: string;
  json?: boolean;
  'write-review'?: boolean;
  'design-knowledge'?: boolean;
  'prepare-design'?: boolean;
  'material-source'?: string | string[];
  'skip-extension-action'?: string | string[];
  'session-ref'?: string;
  'request-file'?: string;
  'report-dir'?: string;
  'framework-root'?: string;
  'requirement-source'?: string | string[];
  target?: string | string[];
  'prepare-source'?: boolean;
  'questioning-output'?: string;
  'deliver-publication'?: boolean;
  'publication-status'?: boolean;
  'publication-response'?: string;
  'publication-before-construction'?: boolean;
}


export function checkCanonicalComponentBlueprint(projectRoot: string, blueprintId: string, context: ComponentBlueprintValidationContext = {}) {
  // M5A：身份失败（path↔yaml blueprint_id 不一致等）原样抛 ComponentBlueprintResolutionError，
  // 由 CLI catch 出口统一报错码/诊断；不构造伪造的成功形状（review 2026-08-22）。
  const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
  const issues = validateComponentBlueprint(loaded.blueprint, { ...context, projectRoot, canonicalPath: loaded.canonicalPath });
  return { ...loaded, issues };
}

/**
 * M5A review：`--blueprint` 与 `--ref` 必须绑定同一 blueprint_id。resolver 只按
 * `--blueprint` 定位工作区；ref 指向另一工作区时报告两值并失败（跨工作区混用不得 PASS）。
 * 先复用既有 ref 形状校验（validateComponentBlueprintRefShape），形状非法时保持既有
 * `component_blueprint_ref_invalid` 诊断，不因提前读 blueprint_id 产生原生 TypeError 或误报。
 */
export function resolveCliRefTarget(projectRoot: string, blueprintId: string, refValue: unknown, context: ComponentBlueprintValidationContext = {}): unknown {
  const ref = validateComponentBlueprintRefShape(refValue);
  if (ref.blueprint_id !== blueprintId) {
    throw new ComponentBlueprintResolutionError(
      'component_blueprint_ref_mismatch',
      `--ref 的 blueprint_id=${JSON.stringify(ref.blueprint_id)} 与 --blueprint=${JSON.stringify(blueprintId)} 不一致；resolver 只按 --blueprint 定位工作区。`,
    );
  }
  return resolveComponentBlueprintRef(projectRoot, ref, undefined, context).target;
}

/**
 * M7 seam 1 的**前蓝图**模式。materialization 在编排上位于建立蓝图**之前**
 * （`/component-design`：需求源物化 → 蓝图），因此它 MUST NOT 要求 canonical blueprint
 * 已存在——新需求的第一次物化时工作区里还没有蓝图。
 *
 * 这里只校验 envelope、`source_ref`、原始字节 hash、provenance 与 authority；
 * `--blueprint` 只做**字符串一致性**核对（材料声明的归属与命令行意图是否一致），不读盘。
 * 蓝图建立之后，current scope 与 canonical blueprint 的一致性由既有 P1 validator
 * （`validateRequirementTraceability`）承担，不在此重复。
 */
export function checkMaterializationOnly(
  projectRoot: string,
  blueprintId: string,
  materializationPath: string,
) {
  return {
    modes: ['requirement-source-materialization'],
    issues: validateRequirementSourceMaterialization(
      JSON.parse(fs.readFileSync(materializationPath, 'utf8')),
      { projectRoot, blueprintId },
    ),
  };
}

/**
 * M7：三条 Story 类宿主接缝的材料校验模式，挂在既有 CLI 上（不新增顶层 CLI）。
 * 每种模式独立可用；未传对应参数即不评估该接缝，不产生伪 PASS。
 *
 * 本函数是**蓝图已存在**时的路径；只跑 materialization 时走 `checkMaterializationOnly`。
 */
export function checkHostSeamMaterials(
  projectRoot: string,
  loaded: ReturnType<typeof checkCanonicalComponentBlueprint>,
  args: Pick<CliArgs, 'materialization' | 'projection' | 'feedback'>,
) {
  const issues = [];
  const modes: string[] = [];
  if (args.materialization) {
    modes.push('requirement-source-materialization');
    issues.push(...validateRequirementSourceMaterialization(
      JSON.parse(fs.readFileSync(args.materialization, 'utf8')),
      {
        projectRoot,
        blueprintId: String(loaded.blueprint.blueprint_id),
        componentId: String(loaded.blueprint.component_id),
      },
    ));
  }
  if (args.projection) {
    modes.push('blueprint-review-publication');
    issues.push(...validateBlueprintReviewPublication(
      fs.readFileSync(args.projection, 'utf8'),
      projectRoot,
      String(loaded.blueprint.blueprint_id),
    ));
  }
  if (args.feedback) {
    modes.push('blueprint-review-feedback');
    issues.push(...validateBlueprintReviewFeedback(
      JSON.parse(fs.readFileSync(args.feedback, 'utf8')),
      loaded.blueprint,
    ).issues);
  }
  return { issues, modes };
}

interface BlueprintSourcePreparationOptions {
  requestFile?: string;
  write?: DesignPreparationWrite;
}

const sourceOwnerMessage = (detail: string): string => `source准备仅允许本请求自有的未完成蓝图；小型须使用本请求自己的 blueprint_id：${detail}`;

export class CompactBlueprintOwnershipConflict extends Error {
  readonly result: { type: 'design_source_waiting'; reason: string; exit_code: 1 };
  constructor(blueprintId: string) {
    super(`所选名称 ${blueprintId} 对应的蓝图已有历史完成记录，归属原已交付请求。新请求须使用自己独立的 blueprint_id，请改用与之匹配的新 feature 后重新准备。`);
    this.result = { type: 'design_source_waiting', exit_code: 1, reason: this.message };
  }
}

function blueprintRunDirectories(file: string): string[] {
  const runs = path.join(path.dirname(path.dirname(file)), 'goal-runs');
  if (!fs.existsSync(runs)) return [];
  return fs.readdirSync(runs, { withFileTypes: true }).filter(entry => entry.isDirectory() && !entry.name.startsWith('.'))
    .map(entry => path.join(runs, entry.name));
}

function assertNoHistoricalBlueprintCompletion(directory: string, blueprintId: string): void {
  const events = path.join(directory, 'events.jsonl');
  if (fs.existsSync(events) && loadEventsJsonlStrict(events).events.some(event => event.type === 'run_end' && String(event.status).startsWith('COMPLETED'))) {
    throw new CompactBlueprintOwnershipConflict(blueprintId);
  }
}

/** Read-only part of the existing ownership check, before a compact new request claims a name. */
export function assertNewCompactBlueprintName(projectRoot: string, blueprintId: string): void {
  const file = componentBlueprintPath(projectRoot, blueprintId);
  if (fs.existsSync(file)) for (const directory of blueprintRunDirectories(file)) assertNoHistoricalBlueprintCompletion(directory, blueprintId);
}

/** Source equality alone does not transfer an older request's blueprint to a new request. */
function assertBlueprintSourceOwner(projectRoot: string, blueprintId: string, file: string, draft: BlueprintRecord,
  context: ComponentBlueprintValidationContext, requestFile?: string): BlueprintRecord | undefined {
  const deny = (detail: string): never => { throw new Error(sourceOwnerMessage(detail)); };
  if (enumerateCanonicalChangeUnitIds(projectRoot, blueprintId).length) deny('已有 canonical CU，继续原设计/CU责任，不重绑定来源。');
  if (asRecord(asRecord(draft.review_summary)?.admission)?.status === 'pass') deny('完整设计已 admitted，继续原完整设计责任。');
  const intake = context.requestIntake!;
  const request = requestFile && fs.existsSync(requestFile) ? asRecord(JSON.parse(fs.readFileSync(requestFile, 'utf8'))) : undefined;
  const binding = asRecord(asRecord(request?.blueprint)?.ref);
  const prior = asRecord(request?.intake_context);
  const sameRequest = prior?.session_id === intake.session_id && asRecord(prior?.user)?.id === intake.user.id;
  const expected = new Set((context.requestSourceItems ?? []).map(item => item.source_ref));
  const replaced = sameRequest && context.requestExternalSource ? context.replacedSourceItems ?? [] : [];
  const originals = currentScopeItems(draft);
  if (originals.some(item => !expected.has(item.source_ref) && !replaced.some(earlier => sameCurrentScopeItem(earlier, item)))) deny('已有其它请求的来源。');
  if (binding && (!sameRequest || binding.blueprint_id !== blueprintId
    || draft.component_id !== undefined && binding.component_id !== draft.component_id)) deny('原 request 绑定的请求或蓝图身份不一致。');

  let managedOwner = false;
  for (const directory of blueprintRunDirectories(file)) {
    assertNoHistoricalBlueprintCompletion(directory, blueprintId);
    const manifestFile = path.join(directory, 'manifest.json');
    if (!fs.existsSync(manifestFile) || typeof request?.origin_request !== 'string'
      || path.resolve(projectRoot, request.origin_request) !== manifestFile) continue;
    const origin = readDesignGoalOrigin(projectRoot, request.origin_request), manifest = origin.manifest;
    const businessSources = new Set((manifest.requirement_source_files?.length ? manifest.requirement_source_files : [origin.reference + '#requirement']).map(source => {
      const [sourcePath, ...fragment] = source.split('#');
      return path.relative(projectRoot, realProjectPath(projectRoot, sourcePath, 'original requirement source')).replace(/\\/g, '/')
        + (fragment.length ? '#' + fragment.join('#') : '');
    }));
    if (sameRequest && manifest.feature === blueprintId && businessSources.size === expected.size
      && [...businessSources].every(source => expected.has(source))) managedOwner = true;
  }
  if (binding || managedOwner) return binding;
  const relative = path.relative(projectRoot, file).replace(/\\/g, '/');
  if (sameRequest && (request?.design_target === relative || (intake.user_messages ?? [intake.user]).some(message =>
    message.text.replace(/\\/g, '/').includes(relative)))) return undefined;
  return deny('缺少原 request 绑定、明确授权的设计路径或受管设计地址。');
}

/** Explicit source preparation changes only owned machine identity/source fields. */
export function prepareCanonicalBlueprintSource(projectRoot: string, blueprintId: string, context: ComponentBlueprintValidationContext,
  options: BlueprintSourcePreparationOptions = {}): string[] {
  const file = componentBlueprintPath(projectRoot, blueprintId);
  if (!isSmallBlueprintRequest(context) || !context.requestSourceItems?.length || !fs.existsSync(file)) return [];
  const original = fs.readFileSync(file, 'utf8'), draft = asRecord(YAML.parse(original));
  if (!draft) throw new Error('canonical蓝图必须是map。');
  if (draft.blueprint_id !== undefined && draft.blueprint_id !== blueprintId) throw new Error('source准备不得重绑定blueprint_id。');
  const priorBinding = assertBlueprintSourceOwner(projectRoot, blueprintId, file, draft, context, options.requestFile);
  draft.artifact ??= 'component-blueprint@1'; draft.blueprint_id ??= blueprintId; draft.component_id ??= priorBinding?.component_id ?? blueprintId; draft.revision ??= 1;
  draft.discovery ??= {};
  const discovery = asRecord(draft.discovery);
  if (!discovery) throw new Error('discovery必须是map，source准备不覆盖坏的业务输入。');
  discovery.inputs ??= {};
  const inputs = asRecord(discovery.inputs);
  if (!inputs || inputs.current_scope_items !== undefined && !Array.isArray(inputs.current_scope_items)) throw new Error('current_scope_items必须是数组。');
  const previousItems: unknown[] = inputs.current_scope_items === undefined ? [] : inputs.current_scope_items as unknown[];
  const items = previousItems.filter(item => !context.replacedSourceItems?.some(earlier => sameCurrentScopeItem(earlier, item as CurrentScopeItem)));
  for (const source of context.requestSourceItems) {
    if (context.requestExternalSource) {
      const index = items.findIndex(item => asRecord(item)?.item_id === source.item_id);
      if (index >= 0) items[index] = structuredClone(source);
      else items.push(structuredClone(source));
      continue;
    }
    const existing = asRecords(items).find(item => item.item_id === source.item_id && item.source_ref === source.source_ref);
    if (existing) existing.source_sha256 = source.source_sha256;
    else items.push(structuredClone(source) as unknown as BlueprintRecord);
  }
  inputs.current_scope_items = items;
  discovery.requirement_traceability ??= [];
  const { refreshBlueprintFingerprints } = require('./utils/design-repair-unattended') as typeof import('./utils/design-repair-unattended');
  refreshBlueprintFingerprints(draft);
  const bytes = YAML.stringify(draft);
  if (bytes === original) return [];
  if (options.write) { options.write(file, bytes); return [file]; }
  const temporary = `${file}.source-${process.pid}.tmp`;
  try { fs.writeFileSync(temporary, bytes, { encoding: 'utf8', flag: 'wx' }); fs.renameSync(temporary, file); }
  finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
  return [file];
}

const argumentList = (value?: string | string[]): string[] | undefined => typeof value === 'string' ? [value] : value;

/** A prepared target locates the first draft before an accepted blueprint ref exists. */
function preparedDesignBlueprintId(projectRoot: string, request?: BlueprintRecord): string | undefined {
  const ref = asRecord(request?.blueprint)?.ref;
  if (ref !== undefined) return validateComponentBlueprintRefShape(ref).blueprint_id;
  if (typeof request?.design_target !== 'string') return undefined;
  const target = request.design_target.replace(/\\/g, '/');
  const blueprintId = target.split('/').at(-3);
  if (!blueprintId || target !== path.relative(projectRoot, componentBlueprintPath(projectRoot, blueprintId)).replace(/\\/g, '/')) {
    throw new Error('原 request 的 design_target 必须指向本项目的 canonical 蓝图。');
  }
  return blueprintId;
}

function publicationStatusRequest(projectRoot: string, frameworkRoot: string, requestFile: string, expectedBlueprint?: string) {
  const relativeRequest = validateProjectRelativePath(projectRoot, requestFile, 'request-file');
  const actual = realProjectPath(projectRoot, relativeRequest, '原 component-design request');
  if (path.basename(actual) !== 'request.json' || path.relative(path.resolve(projectRoot, relativeRequest), actual) !== '') {
    throw new Error('--request-file 须指向本单真实原 component-design request.json。');
  }
  if (!fs.statSync(actual).isFile()) throw new Error('原 component-design request 须为可读文件。');
  const request = asRecord(JSON.parse(fs.readFileSync(actual, 'utf8')));
  if (!request || request.schema_version !== '1.0' || request.phase !== 'component-design') {
    throw new Error('所给文件不是本项目原 component-design 请求。');
  }
  if (request.blueprint !== undefined && asRecord(request.blueprint)?.ref === undefined) throw new Error('原 request 的蓝图绑定无效。');
  const blueprintId = preparedDesignBlueprintId(projectRoot, request);
  if (!blueprintId) throw new Error('原 request 缺少已绑定蓝图 ref 或合法 design_target，无法确定主体。');
  if (request.design_target !== undefined && preparedDesignBlueprintId(projectRoot, { design_target: request.design_target }) !== blueprintId) {
    throw new Error('原 request 的蓝图绑定与 design_target 不一致。');
  }
  const intent = asRecord(asRecord(request.intake_context)?.design_intent);
  if (intent && intent.blueprint_id !== blueprintId) throw new Error('原 request 的已受理意图与蓝图主体不一致。');
  if (expectedBlueprint !== undefined && expectedBlueprint !== blueprintId) throw new Error('--blueprint 与原 request 的主体不一致。');
  if (request.origin_request !== undefined) {
    if (typeof request.origin_request !== 'string') throw new Error('原 request 的 Goal 来源无效。');
    const origin = readDesignGoalOrigin(projectRoot, request.origin_request);
    const { initialDesignRequestOptions } = require('./utils/initial-design-delivery') as typeof import('./utils/initial-design-delivery');
    const original = initialDesignRequestOptions(projectRoot, frameworkRoot, origin.manifest);
    if (origin.manifest.feature !== blueprintId || path.relative(path.resolve(projectRoot, original.requestFile), actual) !== '') {
      throw new Error('所给文件与原 Goal 的 component-design 请求不一致。');
    }
  }
  return { blueprintId, requestFile: path.relative(projectRoot, actual).replace(/\\/g, '/') };
}

function runPublicationStatusCli(rawArgs: string[]): void {
  const modeError = '--publication-status 是独立只读查询，只接受 --request-file、--project-root、--framework-root、--blueprint 和 --json。';
  let json = rawArgs.includes('--json') || rawArgs.includes('--json=true');
  try {
    // Refuse other option names before minimist can treat dotted names as nested properties of boolean options.
    const allowedOption = /^--(?:(?:publication-status|json|project-root|framework-root|request-file|blueprint)(?:=.*)?|no-json|no-publication-status)$/;
    if (rawArgs.some(arg => arg.startsWith('-') && !allowedOption.test(arg))) throw new Error(modeError);
    const args = minimist<CliArgs>(rawArgs, {
      string: ['project-root', 'framework-root', 'request-file', 'blueprint'], boolean: ['publication-status', 'json'],
      default: { 'project-root': process.cwd(), json: false },
    });
    json = args.json === true;
    if (args['publication-status'] !== true || args._.length) throw new Error(modeError);
    for (const key of ['project-root', 'framework-root', 'request-file', 'blueprint'] as const) {
      const value = args[key];
      if (value !== undefined && (typeof value !== 'string' || !value.trim())) throw new Error(`--${key} 须为单个非空参数。`);
    }
    if (!args['request-file']) throw new Error('--publication-status 必须指定一个 --request-file。');
    const projectRoot = fs.realpathSync(args['project-root']!);
    if (!fs.statSync(projectRoot).isDirectory()) throw new Error('--project-root 须为项目目录。');
    const frameworkRoot = args['framework-root'] ?? resolveProbeFrameworkRoot(projectRoot, __dirname);
    const { blueprintId, requestFile } = publicationStatusRequest(projectRoot, frameworkRoot, args['request-file'], args.blueprint);
    const publication = readPublicationStatus({ projectRoot, frameworkRoot, blueprintId, requestFile });
    if (json) console.log(JSON.stringify({ status: 'OK', request_file: requestFile, blueprint_id: blueprintId, publication }, null, 2));
    else console.log([`本单 Story 状态：${requestFile}`, `蓝图主体：${blueprintId}`, `成文义务：${publication.required ? '有' : '无'}`,
      `整体交付：${publication.complete ? '已满足' : '未满足'}`, publication.reason && `交付说明：${publication.reason}`,
      `独审义务：${publication.review.required ? '有' : '无'}`, `历史独审判词：${publication.review.verdict ?? '无记录'}`,
      `当前稿件是否适用独审通过结论：${publication.review.current ? '是' : '否'}`, publication.review.reason && `独审说明：${publication.review.reason}`].filter(Boolean).join('\n'));
    process.exitCode = 0;
  } catch (error) {
    const failure = error as NodeJS.ErrnoException;
    const code = error instanceof ComponentBlueprintResolutionError ? error.code : 'component_blueprint_check_failed';
    const message = error instanceof SyntaxError ? '原请求或出版记录的 JSON 损坏。'
      : failure.syscall && failure.code ? `无法读取本单原请求或必要原件（${failure.code}）。` : (error as Error).message;
    if (json) console.log(JSON.stringify({ status: 'FAIL', issues: [{ id: code, severity: 'BLOCKER', path: '$', message }] }, null, 2));
    else console.error(`❌ ${code}: ${message}`);
    process.exitCode = 1;
  }
}

export async function runComponentBlueprintCli(rawArgs: string[]): Promise<void> {
  if (rawArgs.some(arg => arg === '--publication-status' || arg.startsWith('--publication-status=') || arg === '--no-publication-status')) {
    runPublicationStatusCli(rawArgs);
    return;
  }
  if (rawArgs.includes('--story-tool')) {
    await (await import('./utils/story-local-tool')).runStoryToolCli(rawArgs);
    return;
  }
  const args = minimist<CliArgs>(rawArgs, {
    alias: { 'material-source': 'ux-source' },
    string: ['project-root', 'blueprint', 'ref', 'materialization', 'projection', 'feedback', 'session-ref', 'request-file', 'report-dir', 'framework-root', 'requirement-source', 'target', 'material-source', 'skip-extension-action', 'design-intent', 'external-source', 'user-deadline-at', 'questioning-output',
      'adapter', 'adapter-model', 'adapter-provider', 'adapter-reasoning', 'adapter-model-config', 'frontend-request-file', 'frontend-session-id', 'frontend-request-id', 'publication-response'],
    boolean: ['json', 'write-review', 'design-knowledge', 'prepare-design', 'prepare-source', 'deliver-publication', 'publication-before-construction'],
    default: { 'project-root': process.cwd(), json: false },
  });
  if (!args.blueprint && !(args['prepare-design'] && args['request-file'])) {
    console.error('用法：check-component-blueprint --project-root <root> --blueprint <blueprint-id> [--ref <json>]'
      + ' [--session-ref <native>#<user-id> | --request-file <component-design request>] [--report-dir <host-relative-dir>] [--target <file>] [--requirement-source <file>] [--prepare-source [--design-intent <json>] [--external-source <plugin-id>:<locator>]]'
      + ' [--design-knowledge | --write-review | --deliver-publication [--publication-before-construction] [--publication-response <json>] | --materialization <path> | --projection <path> | --feedback <path>] [--json]');
    console.error('设计前准备：--prepare-design [--blueprint <blueprint-id>] [--session-ref <native>#<user-id> | --request-file <已准备请求>] [--requirement-source <path>] [--material-source <path>] [--skip-extension-action <能力ID:绑定ID>]');
    console.error('业务稿只读查询：--publication-status --request-file <原 component-design request> [--project-root <root>] [--framework-root <root>] [--blueprint <仅校对>] [--json]');
    process.exit(2);
  }
  let prepared: ReturnType<typeof prepareDesignRequest> | undefined;
  let context: ComponentBlueprintValidationContext = {};
  const preparation = createDesignPreparationWrite();
  const preparationCancellation = args['prepare-source'] ? new AbortController() : undefined;
  let publicationCancelled = false;
  const preparationSignals = ['SIGINT', 'SIGTERM', 'SIGBREAK'] as const;
  const stopPreparation = () => preparationCancellation?.abort();
  if (preparationCancellation) preparationSignals.forEach(signal => process.once(signal, stopPreparation));
  try {
    if (args['publication-before-construction'] && !args['deliver-publication']) throw new Error('--publication-before-construction 只用于本单明确前置归档的交付命令。');
    if (args['publication-response'] !== undefined && !args['deliver-publication']) throw new Error('--publication-response 只用于本单原请求的 --deliver-publication 续办。');
    if ((args['design-intent'] !== undefined || args['external-source'] !== undefined) && (!args['prepare-source'] || args['write-review']
      || args['prepare-design'] || args['design-knowledge'] || args['deliver-publication'] || args['questioning-output'] || args.materialization || args.projection || args.feedback || args.ref)) {
      throw new Error('--design-intent 和 --external-source 只用于原请求入口的独立 --prepare-source。');
    }
    if (args['deliver-publication']) {
      if (!args.blueprint || !args['request-file'] || args['prepare-source'] || args['write-review']
        || args['design-knowledge'] || args['prepare-design'] || args['questioning-output'] || args.materialization || args.projection || args.feedback || args.ref
        || args['external-source'] || args['report-dir'] || args.target || args['requirement-source'] || args['material-source'] || args['skip-extension-action']) {
        throw new Error('--deliver-publication 是独立交付模式，须指定 --blueprint 和 --request-file。');
      }
      const root = fs.realpathSync(args['project-root']!);
      let publicationResponse: PublicationResponse | undefined;
      if (args['publication-response'] !== undefined) {
        if (typeof args['publication-response'] !== 'string') throw new Error('--publication-response 须为一个 JSON 对象。');
        const parsed: unknown = JSON.parse(args['publication-response']);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('--publication-response 须为一个 JSON 对象。');
        publicationResponse = parsed as PublicationResponse;
      }
      const controller = new AbortController();
      const stop = () => controller.abort();
      const signals = ['SIGINT', 'SIGTERM', 'SIGBREAK'] as const;
      signals.forEach(signal => process.once(signal, stop));
      const result = await deliverDirectDesignPublication({ projectRoot: root,
        frameworkRoot: args['framework-root'] ?? resolveProbeFrameworkRoot(root, __dirname), blueprintId: args.blueprint, requestFile: args['request-file'],
        sessionRef: args['session-ref'], deadline: args['user-deadline-at'], signal: controller.signal,
        beforeConstruction: args['publication-before-construction'], publicationResponse }, args)
        .finally(() => { publicationCancelled = controller.signal.aborted; signals.forEach(signal => process.removeListener(signal, stop)); });
      console.log(args.json ? JSON.stringify(result, null, 2) : [result.status, result.document, result.receipt,
        result.reason, result.unlock_condition, result.request_file, result.feedback_invoke_id,
        result.findings && JSON.stringify(result.findings, null, 2), result.next_command].filter(Boolean).join('\n'));
      process.exitCode = publicationCancelled ? 130 : result.status === 'handoff' ? 3
        : result.status === 'waiting' || result.status === 'needs_owner' ? 1 : 0;
      return;
    }
    if (args['design-knowledge'] || args['prepare-design']) {
      const lookupOnly = Boolean(args['design-knowledge']);
      if (args['write-review'] || args.materialization || args.projection || args.feedback || args.ref || args['questioning-output']
        || args['prepare-source'] || args['report-dir'] || args.target || args['session-ref'] && args['request-file']
        || lookupOnly && (args['prepare-design'] || args['session-ref'] || args['request-file'] || args['requirement-source'] || args['material-source'] || args['skip-extension-action'])) {
        throw new Error('--design-knowledge / --prepare-design 是独立模式。');
      }
      const projectRoot = path.resolve(args['project-root']!);
      const frameworkRoot = args['framework-root'] ?? resolveProbeFrameworkRoot(projectRoot, __dirname);
      const requestFile = args['request-file'];
      const request = requestFile ? asRecord(JSON.parse(fs.readFileSync(realProjectPath(projectRoot, requestFile, 'component-design request'), 'utf8'))) : undefined;
      const boundId = preparedDesignBlueprintId(projectRoot, request);
      if (args.blueprint && boundId !== undefined && boundId !== args.blueprint) throw new Error('准备的蓝图 ID 必须与原 request 正式绑定一致。');
      const blueprintId = args.blueprint ?? boundId;
      if (!blueprintId) throw new Error('缺少 --blueprint 或原 request 正式绑定的蓝图 ID。');
      const requirementSources = (argumentList(args['requirement-source']) ?? []).map(source => {
        const [file, ...fragment] = source.split('#');
        const absolute = realProjectPath(projectRoot, file, 'requirement source');
        if (!fs.statSync(absolute).isFile()) throw new Error('需求来源必须是文件：' + file);
        return [path.relative(projectRoot, absolute).replace(/\\/g, '/'), ...fragment].join('#');
      });
      const original = requestFile ? prepareDesignRequest({ projectRoot, frameworkRoot, blueprintId, requestFile, readonly: true })
        : args['session-ref'] ? prepareDesignRequest({ projectRoot, frameworkRoot, blueprintId, sessionRef: args['session-ref'],
          ...(requirementSources.length ? { requirementSources } : {}), write: preparation.write }) : undefined;
      if (args['session-ref'] && original?.originGap) throw new Error(original.originGap);
      const preparedRequest = original && path.relative(projectRoot, original.requestFile).replace(/\\/g, '/');
      if (original?.externalSource && original.originGap) throw new Error(original.originGap);
      const result = prepareDesignExtensions({ projectRoot, frameworkRoot, blueprintId, lookupOnly, requestFile: preparedRequest ?? requestFile,
        requirement: original?.intake?.user.text ?? (typeof request?.requested_result === 'string' ? request.requested_result : undefined),
        requirementSources: [...original?.sourceRefs ?? [], ...requirementSources],
        materialSources: [...original?.materialSources ?? [], ...argumentList(args['material-source']) ?? []], externalSource: original?.externalSource, preparedRequest: original,
        skipActions: argumentList(args['skip-extension-action']) });
      const boundMaterial = original?.externalSource ? { component_id: original.componentId, request_scope_items: original.currentScopeItems,
        formal_requirement_items: original.formalRequirementItems } : undefined;
      const preparedOrigin = original && asRecord(JSON.parse(fs.readFileSync(original.requestFile, 'utf8')));
      if (!lookupOnly && preparedOrigin && !preparedOrigin.origin_request && !original?.originGap
        && preparedDesignBlueprintId(projectRoot, preparedOrigin) === blueprintId && fs.existsSync(componentBlueprintPath(projectRoot, blueprintId))) {
      }
      preparation.commit();
      console.log(args.json ? JSON.stringify({ ...result, ...(preparedRequest ? { request_file: preparedRequest } : {}), ...boundMaterial }, null, 2)
        : `蓝图位置：${result.canonical_path}\n${preparedRequest ? `原请求：${preparedRequest}\n` : ''}\n${renderDesignExtensionPreparation(result)}`
          + (boundMaterial ? '\n\n已核验请求条目：\n' + JSON.stringify(boundMaterial, null, 2) : ''));
      return;
    }
    if (args['material-source'] || args['skip-extension-action']) throw new Error('--material-source / --skip-extension-action 只用于 --prepare-design。');
    if (!args.blueprint) throw new Error('缺少 --blueprint');
    if (args['questioning-output']) throw new Error('独立预期和设计对照由运行器派发和接收。');

    if (args['write-review'] && (args.materialization || args.projection || args.feedback || args.ref)) throw new Error('--write-review 是独立生成模式，不能与 --ref/--materialization/--projection/--feedback 混用。');
    // 只跑 materialization 时不加载 canonical blueprint：物化发生在建立蓝图之前。
    // projection / feedback / ref 模式仍要求蓝图存在（它们本质上就是对某个 revision 的操作）。
    const materializationOnly = Boolean(args.materialization) && !args.projection && !args.feedback && !args.ref;
    if (materializationOnly) {
      const only = checkMaterializationOnly(args['project-root']!, args.blueprint, args.materialization!);
      const failedOnly = only.issues.some(item => item.severity === 'BLOCKER');
      if (args.json) {
        console.log(JSON.stringify({
          status: failedOnly ? 'FAIL' : 'PASS',
          blueprint_id: args.blueprint,
          blueprint_loaded: false,
          host_seam_modes: only.modes,
          issues: only.issues,
        }, null, 2));
      } else if (failedOnly) {
        console.error(`❌ requirement-source-materialization FAIL (${only.issues.length} issues)`);
        for (const item of only.issues) console.error(`  [${item.severity}] ${item.id} ${item.path}: ${item.message}`);
      } else {
        console.log('✅ requirement-source-materialization PASS（前蓝图模式：未加载 canonical blueprint）');
        console.log(`   blueprint_id=${args.blueprint}`);
      }
      process.exitCode = failedOnly ? 1 : 0;
      return;
    }

    const root = path.resolve(args['project-root']!);
    const readonlyDesign = !args['prepare-source'] && Boolean(args['request-file'] || args['write-review']);
    const fullFields: string[] = BLUEPRINT_SCHEMA.$defs.fullContent.required;
    let shortShaped = false;
    try { const raw = loadCanonicalBlueprint(root, args.blueprint).blueprint; shortShaped = fullFields.some(field => raw[field] === undefined); } catch { /* Explicit first-check preparation can still publish readable source refs before the blueprint exists. */ }
    const wantsContext = Boolean(args['session-ref'] || args['request-file'] || args['prepare-source'] || args['report-dir'] || args.target || shortShaped);
    if (wantsContext) {
      const requestOptions = { projectRoot: root, frameworkRoot: args['framework-root'] ?? resolveProbeFrameworkRoot(root, __dirname),
        blueprintId: args.blueprint, sessionRef: args['session-ref'], requestFile: args['request-file'], reportDir: args['report-dir'],
        targets: argumentList(args.target), requirementSources: argumentList(args['requirement-source']) };
      const allowExternalAcquisition = !args['write-review'] && !args.projection && !args.feedback && !args.ref;
      prepared = args['prepare-source']
        ? await prepareDesignRequestWithSource({ ...requestOptions, externalSourceTransport: args['external-source'],
          designIntent: args['design-intent'],
          allowExternalAcquisition, deadline: parseUserDeadlineAt(args['user-deadline-at']), signal: preparationCancellation?.signal, write: preparation.write })
        : prepareDesignRequest({ ...requestOptions, readonly: readonlyDesign, write: preparation.write });
      context = { requestIntake: prepared.intake, requestSourceItems: prepared.currentScopeItems, requestExternalSource: Boolean(prepared.externalSource),
        replacedSourceItems: prepared.replacedSourceItems };
      if (args['prepare-source'] && prepared.externalSource && (prepared.originGap || prepared.intake?.design_intent?.source_only && prepared.publicationMaterialGap)) {
        const details = { status: 'WAITING', request_file: path.relative(root, prepared.requestFile).replace(/\\/g, '/'),
          external_source: prepared.externalSource, publication: designPublicationSummary(prepared), origin_gap: prepared.originGap,
          publication_sources: prepared.publicationMaterialSources, publication_gap: prepared.publicationMaterialGap };
        console.log(args.json ? JSON.stringify(details, null, 2) : prepared.originGap ?? prepared.publicationMaterialGap);
        process.exitCode = 1;
        return;
      }
      if (args['prepare-source'] && !prepared.originGap) {
        if (!prepared.intake?.design_intent?.source_only) await prepareDesignPublication({ ...requestOptions,
          requestFile: path.relative(root, prepared.requestFile).replace(/\\/g, '/'), sessionRef: undefined, deadline: prepared.userDeadlineAt, signal: preparationCancellation?.signal });
        if (prepared.intake?.design_intent?.source_only || prepared.intentOnly || !fs.existsSync(componentBlueprintPath(root, args.blueprint))) {
          preparation.commit();
          const requestFile = path.relative(root, prepared.requestFile).replace(/\\/g, '/');
          const publication = describeDesignPublication({ ...requestOptions, requestFile, sessionRef: undefined });
          if (args.json) console.log(JSON.stringify({ status: 'PREPARED', request_file: requestFile,
            component_id: prepared.componentId, source_refs: prepared.sourceRefs, current_scope_items: prepared.currentScopeItems, material_sources: prepared.materialSources,
            publication_sources: prepared.publicationMaterialSources, publication_gap: prepared.publicationMaterialGap,
            external_source: prepared.externalSource, formal_requirement_items: prepared.formalRequirementItems,
            design_policy: prepared.intake?.policy, design_facts: prepared.intake?.facts, publication }, null, 2));
          else {
            console.log(prepared.intake?.design_intent?.source_only ? '已取得本单原件，原请求到取材为止。' : prepared.intentOnly ? '同单意图已更新。' : prepared.intake?.policy.selected === 'trivial'
              ? '原请求来源已准备。沿特别简单的实际范围直接办理及续办本单业务稿。' : `原请求来源已准备，请在 ${componentBlueprintPath(root, args.blueprint)} 编写本请求蓝图。`);
            if (prepared.intake?.design_intent) console.log(JSON.stringify(prepared.intake.design_intent));
          }
          if (!args.json && publication) console.log(publication.summary);
          if (!args.json && publication && !publication.bindings_ready) console.log(`本单归档绑定待恢复：${publication.reason}\n续办：${publication.command}`);
          return;
        }
        prepareCanonicalBlueprintSource(root, args.blueprint, context, { requestFile: prepared.requestFile, write: preparation.write });
      }

    }
    const existingRequest = prepared && fs.existsSync(prepared.requestFile) ? asRecord(JSON.parse(fs.readFileSync(prepared.requestFile, 'utf8'))) : undefined;
    const existingBinding = asRecord(existingRequest?.blueprint);
    const result = checkCanonicalComponentBlueprint(root, args.blueprint, context);
    if (prepared?.originGap) result.issues.push({ id: 'component_blueprint_schema_invalid', severity: 'BLOCKER', path: '$.discovery.inputs.current_scope_items', message: prepared.originGap });
    const small = isSmallBlueprintRequest(context);
    if (readonlyDesign && existingBinding?.ref && !prepared?.originGap) {
      const prior = validateComponentBlueprintRefShape(existingBinding.ref);
      const priorDepth = asRecord(asRecord(existingRequest?.intake_context)?.policy)?.blueprint;
      const requestSources = context.requestSourceItems ?? [];
      const currentSources = currentScopeItems(result.blueprint);
      const fullRevision = priorDepth === 'compact' && context.requestIntake?.policy.blueprint === 'full'
        && prior.blueprint_id === args.blueprint && prior.component_id === result.blueprint.component_id
        && Number(result.blueprint.revision) > prior.revision
        && requestSources.length > 0 && requestSources.every(item => currentSources.some(current =>
          current.item_id === item.item_id && current.source_ref === item.source_ref && current.source_sha256 === item.source_sha256));
      if (!fullRevision) resolveCliRefTarget(root, args.blueprint, prior, context);
    }
    let resolvedTarget: unknown;
    if (args.ref) {
      resolvedTarget = resolveCliRefTarget(root, args.blueprint, JSON.parse(args.ref), context);
    }
    const seams = checkHostSeamMaterials(args['project-root']!, result, args);
    result.issues.push(...seams.issues);
    const failed = result.issues.some(item => item.severity === 'BLOCKER');
    if (small && !failed && prepared && !readonlyDesign && !prepared.originGap) {
      assertBlueprintSourceOwner(root, args.blueprint, result.canonicalPath, result.blueprint, context, prepared.requestFile);
    }
    let blueprintBinding = small ? existingBinding : undefined;
    if (small && !failed && prepared && !readonlyDesign && !prepared.originGap) {
      const requestFile = path.relative(root, prepared.requestFile).replace(/\\/g, '/');
      blueprintBinding = bindDesignRequestBlueprint({ projectRoot: root, frameworkRoot: args['framework-root'] ?? resolveProbeFrameworkRoot(root, __dirname),
        requestFile, blueprintId: args.blueprint, write: preparation.write });
    }
    const writeReview = Boolean(args['write-review'] || args['prepare-source'] && !failed);
    const reviewDocument = writeReview
      ? materializeBlueprintReview(root, args.blueprint) : inspectBlueprintReview(root, args.blueprint);
    if (small && prepared) reviewDocument.rebuildCommand += ` --request-file ${JSON.stringify(path.relative(root, prepared.requestFile).split(path.sep).join('/'))}`;
    const reviewFailed = writeReview && reviewDocument.status === 'failed';
    if (!failed && !reviewFailed) preparation.commit();
    const publication = prepared && !failed && !reviewFailed && (small ? !!blueprintBinding && !readonlyDesign : !!args['write-review'])
      ? describeDesignPublication({ projectRoot: root, frameworkRoot: args['framework-root'] ?? resolveProbeFrameworkRoot(root, __dirname),
        blueprintId: args.blueprint, requestFile: path.relative(root, prepared.requestFile).replace(/\\/g, '/') }) : undefined;
    const publicationCommand = publication && publication.mode !== 'none' ? publication.command : undefined;
    if (args.json) {
      const requestFile = prepared && path.relative(root, prepared.requestFile).replace(/\\/g, '/');
      const acceptance = small && !failed && blueprintBinding
        ? selectBlueprintRequestContent(result.blueprint).acceptance as unknown as AcceptanceSpec | undefined : undefined;
      const ids = blueprintBinding?.acceptance_ids;
      const device = acceptance && Array.isArray(ids) && ids.every(id => typeof id === 'string')
        ? requestTestingScope(root, prepared?.intake, acceptance, ids) : undefined;
      console.log(JSON.stringify({
        status: failed || reviewFailed ? 'FAIL' : 'PASS',
        canonical_path: result.canonicalPath,
        artifact_sha256: result.artifactSha256,
        component_id: result.blueprint.component_id,
        resolved_target: resolvedTarget,
        host_seam_modes: seams.modes,
        issues: result.issues,
        review_document: reviewDocument,
        design_scope: small ? 'small-request-design' : 'full-design',
        blueprint_binding: blueprintBinding,
        request_file: prepared ? path.relative(path.resolve(args['project-root']!), prepared.requestFile).replace(/\\/g, '/') : undefined, source_refs: prepared?.sourceRefs, origin_gap: prepared?.originGap,
        external_source: prepared?.externalSource, design_intent: prepared?.intake?.design_intent,
        material_sources: prepared?.materialSources, formal_requirement_items: prepared?.formalRequirementItems,
        publication_sources: prepared?.publicationMaterialSources, publication_gap: prepared?.publicationMaterialGap,
        ...(prepared && failed ? { current_scope_items: prepared.currentScopeItems } : {}),
        content_impact: prepared?.intake ? deriveContentImpact(root, prepared.intake) : undefined,
        ...(publication ? { publication } : {}),
        ...(device || publicationCommand ? { next: [
          ...(publicationCommand ? [{ phase: 'design-publication', command: publicationCommand }] : []),
          ...(device?.required ? [{ phase: 'testing', acceptance_ids: device.items.map(item => item.id),
            content_impact: device.impacts, command: `npm run check -- --project-root ${JSON.stringify(root)} --phase testing --request-file ${JSON.stringify(requestFile)} --prepare-request` }] : []),
        ] } : {}),
      }, null, 2));
    } else if (failed) {
      console.error(`❌ Component blueprint FAIL (${result.issues.length} issues)`);
      for (const item of result.issues) console.error(`  [${item.severity}] ${item.id} ${item.path}: ${item.message}`);
    } else {
      console.log(`✅ ${small ? '小型请求设计' : 'Component blueprint'} PASS — ${result.canonicalPath}`);
      console.log(`   component_id=${String(result.blueprint.component_id)}`);
      console.log(`   artifact_sha256=${result.artifactSha256}`);
      for (const diagnostic of result.issues.filter(item => item.severity === 'WARN')) console.log(`   [WARN] ${diagnostic.path}: ${diagnostic.message}`);
      if (seams.modes.length > 0) console.log(`   host_seam_modes=${seams.modes.join(', ')}`);
    }
    if (!args.json && reviewDocument) console.log(`   review_document=${reviewDocument.status} ${reviewDocument.path}\n   重建：${reviewDocument.rebuildCommand}`
      + ('reason' in reviewDocument && reviewDocument.reason ? `\n   原因：${reviewDocument.reason}` : '')
      + ('sourceGaps' in reviewDocument && reviewDocument.sourceGaps?.length ? `\n   来源缺口：${reviewDocument.sourceGaps.join('；')}` : ''));
    if (!args.json && publication) console.log(publication.summary);
    if (!args.json && publicationCommand) console.log(`   本单业务稿交付：${publicationCommand}`);
    if (!args.json && publication?.reason) console.log(`   ${publication.reason}`);
    process.exitCode = failed || reviewFailed ? 1 : 0;
  } catch (error) {
    const code = error instanceof ComponentBlueprintResolutionError ? error.code : 'component_blueprint_check_failed';
    const payload = { status: 'FAIL', request_file: prepared ? path.relative(path.resolve(args['project-root']!), prepared.requestFile).replace(/\\/g, '/') : undefined, source_refs: prepared?.sourceRefs, origin_gap: prepared?.originGap, issues: [{ id: code, severity: 'BLOCKER', path: '$', message: (error as Error).message }] };
    if (args.json) console.log(JSON.stringify(payload, null, 2));
    else console.error(`❌ ${code}: ${(error as Error).message}`);
    process.exitCode = 1;
  } finally {
    if (preparationCancellation) preparationSignals.forEach(signal => process.removeListener(signal, stopPreparation));
    if (preparationCancellation?.signal.aborted || publicationCancelled) process.exitCode = 130;
    preparation.rollback();
  }
}

if (require.main === module) void runComponentBlueprintCli(process.argv.slice(2));
