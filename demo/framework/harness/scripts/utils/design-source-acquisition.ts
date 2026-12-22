import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { componentBlueprintPath, loadCanonicalBlueprint } from './component-blueprint-path';
import { asRecord } from './component-blueprint-model';
import { declaredFormalRequirementItems, materializedScopeItems, validateRequirementSourceMaterialization } from './blueprint-host-seams';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { releaseLock, tryAcquireLock } from './goal-run-lock';
import { currentScopeItems, sameCurrentScopeItem, type CurrentScopeItem } from './blueprint-requirement-traceability';
import { designIntentHasUnquotedToken, type AcceptedDesignIntent, type DesignIntentProposal, type RequestIntake } from './request-intake';
import { DESIGN_SOURCE_TIMING, resolveDesignExtensionBindings, runDesignExtensionAction } from './design-extension-action';
import { stableStringify } from './evidence-bytes';
import { publicationOriginalIdentity, type PublicationOriginalIdentity } from './publication-originals';

interface ExternalDesignSelection { plugin_id: string; locator: string; user_id: string }
interface SourceWait { reason: string; unlock_condition: string }

export interface ExternalDesignSource extends ExternalDesignSelection {
  materialization?: string;
  material_sources?: string[];
  materialization_sha256?: string;
  materialization_content_sha256?: string;
  publication_sources?: PublicationOriginalIdentity[];
  publication_batch?: PublicationOriginalIdentity;
  replaced_materialization?: { path: string; sha256: string };
  remote_baseline?: { revision: string; sha256: string };
  missing_materials?: Array<{ kind: string; reason: string }>;
  waiting?: SourceWait;
}

interface SourceContext {
  projectRoot: string;
  frameworkRoot: string;
  blueprintId: string;
  requestFile: string;
  reportDir: string;
  intake?: RequestIntake;
}

const pluginId = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const sha256 = /^[0-9a-f]{64}$/;
const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const digest = (bytes: string | Buffer) => createHash('sha256').update(bytes).digest('hex');
const present = (value: unknown): value is string => typeof value === 'string' && !!value.trim();
export function resolveDesignSourceSelection(context: Pick<SourceContext, 'projectRoot' | 'frameworkRoot'>,
  proposed: DesignIntentProposal['source'], quote: string, prior?: AcceptedDesignIntent['source']): AcceptedDesignIntent['source'] {
  if (!proposed) return prior;
  const { locator, plugin_id } = proposed;
  const bindings = resolveDesignExtensionBindings(context.projectRoot, DESIGN_SOURCE_TIMING, undefined, context.frameworkRoot);
  const named = [...new Set(bindings.map(binding => binding.ability).filter(id => designIntentHasUnquotedToken(quote, id)))];
  const enabled = [...new Set(bindings.filter(binding => binding.kind === 'action' && binding.enabled).map(binding => binding.ability))];
  if (named.length > 1 || named.length === 1 && plugin_id && plugin_id !== named[0]) {
    throw new Error('取材指认与原话点名的提供方不一致。');
  }
  const selected = named[0] ?? (plugin_id && designIntentHasUnquotedToken(quote, plugin_id) ? plugin_id : undefined)
    ?? (prior?.locator === locator ? prior.plugin_id : undefined) ?? (enabled.length === 1 ? enabled[0] : undefined);
  if (!selected) throw new Error(enabled.length ? '当前有多个取材提供方，请在原请求明确使用的插件。' : '当前缺少已启用的取材提供方；启用绑定后续办本单。');
  if (plugin_id && plugin_id !== selected) throw new Error('取材指认与已核提供方不一致。');
  return { plugin_id: selected, locator };
}

export function checkDesignSourceTransport(value: string | undefined, source?: AcceptedDesignIntent['source']): void {
  if (value !== undefined && (!source || value !== `${source.plugin_id}:${source.locator}`)) {
    throw new Error('--external-source 与已核用户取材指认不一致；须由原请求入口提交 --design-intent。');
  }
}

function componentId(context: SourceContext): string {
  const file = componentBlueprintPath(context.projectRoot, context.blueprintId);
  if (!fs.existsSync(file)) return context.blueprintId;
  const current = loadCanonicalBlueprint(context.projectRoot, context.blueprintId, { allowUnboundDraft: true }).blueprint.component_id;
  if (current === undefined) return context.blueprintId;
  if (!present(current)) throw new Error('canonical 蓝图既有 component_id 无效');
  return current;
}

function sourceDirectory(context: SourceContext, source: ExternalDesignSelection): string {
  const expected = path.join(context.reportDir, 'external-source', digest(JSON.stringify([source.plugin_id, source.locator])).slice(0, 24));
  const directory = realProjectPath(context.projectRoot, relative(context.projectRoot, expected), '本次取材目录');
  if (path.relative(expected, directory)) throw new Error('本次取材目录不得转向其它工作空间');
  return directory;
}

function materialFile(root: string, directory: string, filename: unknown, description: string): string {
  if (!present(filename)) throw new Error(`${description} 缺少项目内路径`);
  const file = realProjectPath(root, filename, description);
  if (file === directory || !isInsideProjectRoot(directory, file) || !fs.statSync(file, { throwIfNoEntry: false })?.isFile()) {
    throw new Error(`${description} 不在本次调用的取材目录或尚不可读`);
  }
  return file;
}

function materialReferences(context: SourceContext, directory: string, source: Pick<ExternalDesignSource, 'materialization' | 'material_sources'>) {
  const root = context.projectRoot;
  const file = materialFile(root, directory, source.materialization, '物化清单');
  const bytes = fs.readFileSync(file);
  const document: unknown = JSON.parse(bytes.toString('utf8'));
  const unverified = materializedScopeItems(document);
  const sourcePaths = new Set(unverified.map(item => materialFile(root, directory,
    typeof item.source_ref === 'string' ? item.source_ref.split('#', 1)[0] : undefined, '物化来源条目')));
  sourcePaths.add(file);
  const component = componentId(context);
  const problems = validateRequirementSourceMaterialization(document, { projectRoot: root, blueprintId: context.blueprintId, componentId: component });
  if (problems.length) throw new Error(problems.map(problem => `${problem.id} ${problem.path}`).join('；'));
  const items = materializedScopeItems(document) as unknown as CurrentScopeItem[];
  const materials = [...new Set((source.material_sources ?? []).map(value => materialFile(root, directory, value, '辅助材料')))];
  if (materials.some(material => sourcePaths.has(material))) throw new Error('正式范围条目及辅助材料的文件角色冲突');
  const materialSources = materials.map(material => relative(root, material));
  const materialIdentities = materials.map((material, index) => [materialSources[index], digest(fs.readFileSync(material))]);
  const bindingSha = digest(JSON.stringify([digest(bytes), materialIdentities]));
  const manifest = asRecord(document)!;
  const inBatch = (ref: string) => path.posix.relative(relative(root, directory), ref.replace(/\\/g, '/'));
  // Compare actual engineering authority and contents across freshly acquired batch directories.
  const stableItems = (manifest.items as Record<string, unknown>[]).map(item => {
    const { observed_at: _observedAt, ...provenance } = asRecord(item.provenance)!;
    return stableStringify({ ...item, source_ref: inBatch(String(item.source_ref)),
      provenance: { ...provenance, source_ref: inBatch(String(provenance.source_ref)) } });
  }).sort();
  const { materialized_at: _materializedAt, ...producer } = asRecord(manifest.producer) ?? {};
  const engineeringIdentity = stableStringify({ ...manifest, producer, items: stableItems,
    materials: materialIdentities.map(([file, hash]) => [inBatch(file), hash]).sort((a, b) => a[0].localeCompare(b[0])) });
  return { items, materialSources, componentId: component, bindingSha, contentSha: digest(bytes), formalItems: declaredFormalRequirementItems(document),
    engineeringIdentity, sourcePaths };
}

export function readExternalDesignSource(value: unknown): ExternalDesignSource | undefined {
  if (value === undefined) return undefined;
  const record = asRecord(value);
  if (!record || !present(record.plugin_id) || !pluginId.test(record.plugin_id) || !present(record.locator) || !present(record.user_id)
    || record.materialization !== undefined && (!present(record.materialization) || !present(record.materialization_sha256) || !sha256.test(record.materialization_sha256))
    || record.materialization_content_sha256 !== undefined && (!present(record.materialization_content_sha256) || !sha256.test(record.materialization_content_sha256))
    || record.material_sources !== undefined && (!Array.isArray(record.material_sources) || !record.material_sources.every(present))
    || record.publication_sources !== undefined && (!Array.isArray(record.publication_sources) || !record.publication_sources.every(validPublicationIdentity))
    || record.publication_batch !== undefined && (!validPublicationIdentity(record.publication_batch) || !record.publication_sources)) {
    throw new Error('原 request 的 external_source 格式无效');
  }
  const baseline = asRecord(record.remote_baseline);
  if (record.remote_baseline !== undefined && (!baseline || !present(baseline.revision) || !present(baseline.sha256) || !sha256.test(baseline.sha256))) {
    throw new Error('原 request 的外部归档基线格式无效');
  }
  return record as unknown as ExternalDesignSource;
}

function validPublicationIdentity(value: unknown): value is PublicationOriginalIdentity {
  const entry = asRecord(value);
  return !!entry && present(entry.path) && present(entry.sha256) && sha256.test(entry.sha256);
}

/** Reuse this request's previously accepted manifest to identify scope superseded by acquisition. */
export function replacedMaterializationItems(context: SourceContext, source: ExternalDesignSource): CurrentScopeItem[] {
  return materializationItems(context, source.replaced_materialization);
}

function materializationItems(context: SourceContext, reference: ExternalDesignSource['replaced_materialization']): CurrentScopeItem[] {
  const prior = asRecord(reference);
  if (!present(prior?.path) || !present(prior.sha256) || !sha256.test(prior.sha256)) return [];
  try {
    const root = context.projectRoot;
    const base = path.join(context.reportDir, 'external-source');
    const file = materialFile(root, base, prior.path, '本单上次物化清单');
    const [providerDir, batch, ...rest] = path.relative(base, file).split(path.sep);
    if (!/^[a-f0-9]{24}$/.test(providerDir) || !batch.startsWith('batch-') || rest.length !== 1) return [];
    const bytes = fs.readFileSync(file);
    if (digest(bytes) !== prior.sha256) return [];
    const document = asRecord(JSON.parse(bytes.toString('utf8')));
    if (document?.blueprint_id !== context.blueprintId || document.component_id !== componentId(context)) return [];
    return materializedScopeItems(document) as unknown as CurrentScopeItem[];
  } catch { return []; }
}

function materializationToReplace(context: SourceContext, latest?: ExternalDesignSource): ExternalDesignSource['replaced_materialization'] {
  const previous = latest?.replaced_materialization;
  const acquired = latest?.materialization && latest.materialization_content_sha256
    ? { path: latest.materialization, sha256: latest.materialization_content_sha256 } : undefined;
  if (!previous || !acquired) return previous ?? acquired;
  try {
    const bound = currentScopeItems(loadCanonicalBlueprint(context.projectRoot, context.blueprintId, { allowUnboundDraft: true }).blueprint);
    const incoming = materializationItems(context, acquired);
    const contains = (item: CurrentScopeItem) => bound.some(actual => sameCurrentScopeItem(actual, item));
    if (incoming.length && incoming.every(contains) && !materializationItems(context, previous).some(contains)) return acquired;
  } catch { /* The earlier batch is still the source preparation basis while this draft is unresolved. */ }
  return previous;
}

function verifySelection(context: SourceContext, source: ExternalDesignSource) {
  const accepted = context.intake?.design_intent;
  if (accepted?.blueprint_id !== context.blueprintId || accepted.source?.plugin_id !== source.plugin_id || accepted.source.locator !== source.locator) {
    throw new Error('原外部来源未核到本单真实取材授权，准备来源后重验');
  }
}

function receivedBatch(context: SourceContext, source: ExternalDesignSource, manifest: string) {
  const batch = path.dirname(realProjectPath(context.projectRoot, manifest, '物化清单'));
  const directory = sourceDirectory(context, source);
  if (path.dirname(batch) !== directory || !path.basename(batch).startsWith('batch-')) throw new Error('物化清单不属于本次取材批次');
  return batch;
}

export function verifyExternalDesignSource(context: SourceContext, source: ExternalDesignSource) {
  verifySelection(context, source);
  if (!source.materialization) throw new Error(source.waiting
    ? `${source.plugin_id} ${source.waiting.reason}。解除条件：${source.waiting.unlock_condition}`
    : `${source.plugin_id} 尚未交回本单必需材料，准备来源后重验`);
  const batch = receivedBatch(context, source, source.materialization);
  const material = materialReferences(context, batch, source);
  if (material.bindingSha !== source.materialization_sha256
    || source.materialization_content_sha256 && source.materialization_content_sha256 !== material.contentSha) {
    throw new Error('已受理的取材清单或辅助材料已变，准备来源后重验');
  }
  return material;
}

function publicationMaterials(root: string, directory: string, refs: unknown, engineering: Set<string>): PublicationOriginalIdentity[] {
  if (refs === undefined) return [];
  if (!Array.isArray(refs) || !refs.every(present)) throw new Error('publication_sources 必须为本批次文件路径数组');
  const identities = [...new Set(refs)].map(ref => {
    const actual = materialFile(root, directory, ref, `出版原件 ${ref}`);
    if (engineering.has(actual)) throw new Error(`出版原件与工程来源文件角色冲突：${ref}`);
    return publicationOriginalIdentity(root, ref);
  });
  return [...new Map(identities.map(identity => [identity.path, identity])).values()].sort((a, b) => a.path.localeCompare(b.path));
}

/** A new batch may change bytes and roles, but must account for each previously
 * accepted publication original at its stable location within that batch. */
function missingPublicationSources(root: string, directory: string, incoming: ExternalDesignSource, items: readonly CurrentScopeItem[], prior?: ExternalDesignSource): string[] {
  if (!prior?.publication_sources?.length) return [];
  const manifest = prior.publication_batch?.path ?? prior.materialization;
  if (!manifest) throw new Error('此前受理的出版原件缺少取材批次');
  const previousDirectory = path.posix.dirname(manifest);
  const receivedDirectory = relative(root, directory);
  const receivedPaths = [...incoming.publication_sources?.map(item => item.path) ?? [], ...incoming.material_sources ?? [],
    ...items.map(item => item.source_ref.split('#', 1)[0])];
  const received = new Set(receivedPaths.map(file => path.posix.relative(receivedDirectory, file.replace(/\\/g, '/'))));
  return prior.publication_sources.map(item => path.posix.relative(previousDirectory, item.path))
    .filter(file => !file || file.startsWith('../') || !received.has(file));
}

/** The separately acquired publication batch must still prove its own originals. */
export function verifyExternalPublicationSources(context: SourceContext, source: ExternalDesignSource): PublicationOriginalIdentity[] {
  verifySelection(context, source);
  if (!source.publication_sources?.length) return [];
  const root = context.projectRoot;
  const manifest = source.publication_batch?.path ?? source.materialization;
  if (!manifest) throw new Error('已受理出版原件缺少取材批次');
  const batch = receivedBatch(context, source, manifest);
  const file = materialFile(root, batch, manifest, '出版取材物化清单');
  const bytes = fs.readFileSync(file);
  if (digest(bytes) !== (source.publication_batch?.sha256 ?? source.materialization_content_sha256)) {
    throw new Error('已受理出版原件的取材批次已改变，准备来源后重验');
  }
  const document = asRecord(JSON.parse(bytes.toString('utf8')));
  if (document?.blueprint_id !== context.blueprintId || document.component_id !== componentId(context)) throw new Error('出版原件不属于本单');
  const engineering = new Set([file, ...materializedScopeItems(document).map(item =>
    realProjectPath(root, String(item.source_ref).split('#', 1)[0], '正式范围来源'))]);
  if (manifest === source.materialization) for (const ref of source.material_sources ?? []) {
    engineering.add(materialFile(root, batch, ref, '辅助材料'));
  }
  const actual = publicationMaterials(root, batch, source.publication_sources.map(entry => entry.path), engineering);
  if (stableStringify(actual) !== stableStringify(source.publication_sources)) {
    const changed = source.publication_sources.filter(entry => !actual.some(item => item.path === entry.path && item.sha256 === entry.sha256));
    throw new Error(`已受理出版原件已变化：${changed.map(item => item.path).join('、')}，准备来源后重验`);
  }
  if (source.waiting) throw new Error('本单出版来源仍有未完成的取材缺口');
  return actual;
}

/** Acquired batches have explicit source roles. In those directories an unlisted
 * neighboring image does not acquire an engineering role through passive scanning. */
export function externalEngineeringImageAllowed(source: ExternalDesignSource | undefined, engineeringRefs: readonly string[], file: string): boolean {
  if (!source?.materialization) return true;
  const directory = path.posix.dirname(source.materialization);
  const publicationDirectory = source.publication_batch && path.posix.dirname(source.publication_batch.path);
  const directories = [directory];
  if (publicationDirectory && path.posix.dirname(publicationDirectory) === path.posix.dirname(directory)
    && path.posix.basename(publicationDirectory).startsWith('batch-')) directories.push(publicationDirectory);
  if (!directories.some(directory => file.startsWith(directory + '/'))) return true;
  return [...engineeringRefs, ...source.material_sources ?? []].some(ref => ref.split('#', 1)[0] === file);
}

export async function acquireExternalDesignSource(context: SourceContext, input: {
  retained?: ExternalDesignSource; deadline?: string; signal?: AbortSignal;
  refreshPublication?: boolean;
  persist: (source: ExternalDesignSource) => void;
}): Promise<ExternalDesignSource | undefined> {
  const intent = context.intake?.design_intent;
  if (intent?.blueprint_id !== context.blueprintId || !intent.source) return undefined;
  const selected = { ...intent.source, user_id: intent.evidence.user_id };
  const sourceRoot = sourceDirectory(context, selected);
  const lockPath = path.join(sourceRoot, '.acquisition.lock');
  fs.mkdirSync(sourceRoot, { recursive: true });
  const lock = tryAcquireLock(lockPath, { run_mode: 'authoritative' });
  if (!lock) throw new Error(`${selected.plugin_id} 正在为同一原请求取材，等待该调用交回后接续`);
  try {
    const latest = fs.existsSync(context.requestFile)
      ? readExternalDesignSource(JSON.parse(fs.readFileSync(context.requestFile, 'utf8')).external_source) : input.retained;
    const retained = latest?.plugin_id === selected.plugin_id && latest.locator === selected.locator ? latest : undefined;
    let retainedEngineering: ReturnType<typeof verifyExternalDesignSource> | undefined;
    if (retained) try {
      const resumed = { ...retained, ...selected };
      retainedEngineering = verifyExternalDesignSource(context, resumed);
      if (input.refreshPublication) verifyExternalPublicationSources(context, resumed);
      return resumed;
    } catch { /* Reacquire invalid or unavailable inputs through the same request authority. */ }
    const replaced = materializationToReplace(context, latest);
    const retainedPublicationBatch = retained?.publication_batch ?? (retained?.materialization && retained.materialization_content_sha256
      ? { path: retained.materialization, sha256: retained.materialization_content_sha256 } : undefined);
    const pending: ExternalDesignSource = retainedEngineering && retained
      ? { ...retained, ...selected }
      : { ...selected, ...(retained?.remote_baseline ? { remote_baseline: retained.remote_baseline } : {}),
        ...(retained?.publication_sources?.length ? { publication_sources: retained.publication_sources,
          ...(retainedPublicationBatch ? { publication_batch: retainedPublicationBatch } : {}) } : {}),
        ...(replaced ? { replaced_materialization: replaced } : {}) };
    delete pending.waiting;
    const wait = (reason: string, unlock_condition: string): ExternalDesignSource => {
      const value = { ...pending, waiting: { reason, unlock_condition } };
      input.persist(value);
      return value;
    };
    const bindings = resolveDesignExtensionBindings(context.projectRoot, DESIGN_SOURCE_TIMING, selected.plugin_id, context.frameworkRoot)
      .filter(binding => binding.kind === 'action');
    const enabled = bindings.filter(binding => binding.enabled);
    if (enabled.length !== 1) return wait(bindings.map(binding => [binding.id, binding.reason].filter(Boolean).join(' ')).join('；') || '本单缺少可执行的取材绑定',
      '在宿主扩展配置启用该提供方的唯一取材绑定，再续办本单');
    input.persist(pending);
    const directory = fs.mkdtempSync(path.join(sourceRoot, 'batch-'));
    const cancellation = new AbortController();
    const signals: NodeJS.Signals[] = process.platform === 'win32' ? ['SIGINT', 'SIGTERM', 'SIGBREAK'] : ['SIGINT', 'SIGTERM'];
    const abort = () => cancellation.abort();
    const signal = input.signal ? AbortSignal.any([input.signal, cancellation.signal]) : cancellation.signal;
    for (const event of signals) process.once(event, abort);
    let result: Awaited<ReturnType<typeof runDesignExtensionAction>>;
    try {
      result = await runDesignExtensionAction(context.projectRoot, enabled[0], {
        project_root: context.projectRoot, plugin_id: selected.plugin_id, locator: selected.locator, request_ref: relative(context.projectRoot, context.requestFile),
        blueprint_id: context.blueprintId, component_id: componentId(context), material_dir: relative(context.projectRoot, directory),
      }, { deadline: input.deadline, signal, frameworkRoot: context.frameworkRoot });
    } finally {
      for (const event of signals) process.off(event, abort);
    }
    if (result.status !== 'success') return wait(result.reason, result.unlock_condition);
    let completed: ExternalDesignSource;
    try {
      const received = { ...selected, ...(replaced ? { replaced_materialization: replaced } : {}),
        materialization: result.materialization, material_sources: result.material_sources,
        materialization_sha256: '0'.repeat(64), remote_baseline: pending.remote_baseline ?? result.remote_baseline };
      const source = readExternalDesignSource(received)!;
      const validated = materialReferences(context, directory, source);
      source.materialization = relative(context.projectRoot, materialFile(context.projectRoot, directory, source.materialization, '物化清单'));
      source.material_sources = validated.materialSources;
      source.materialization_sha256 = validated.bindingSha;
      source.materialization_content_sha256 = validated.contentSha;
      const engineering = new Set([...validated.sourcePaths, ...validated.materialSources.map(ref => realProjectPath(context.projectRoot, ref, '辅助材料'))]);
      if (result.publication_sources !== undefined) {
        source.publication_sources = publicationMaterials(context.projectRoot, directory, result.publication_sources, engineering);
      }
      const omitted = missingPublicationSources(context.projectRoot, directory, source, validated.items, retained);
      const publicationWaiting = omitted.length ? {
        reason: `本次取材未交回此前受理的出版来源：${omitted.join('、')}`,
        unlock_condition: '由取材提供方恢复确切出版原件后续办同一原请求',
      } : undefined;
      if (publicationWaiting && input.refreshPublication) throw new Error(publicationWaiting.reason);
      if (Array.isArray(result.missing_materials)) source.missing_materials = result.missing_materials.flatMap(value => {
        const item = asRecord(value);
        return present(item?.kind) && present(item.reason) ? [{ kind: item.kind, reason: item.reason }] : [];
      });
      if (publicationWaiting) {
        // This request currently needs engineering material only. Accept the
        // verified new engineering batch, retain the older publication
        // identities and leave their acquisition gap visible for any later Story.
        completed = { ...source, publication_sources: retained!.publication_sources, publication_batch: retainedPublicationBatch,
          waiting: publicationWaiting };
      } else if (retainedEngineering && retained && retainedEngineering.engineeringIdentity === validated.engineeringIdentity) {
        // Keep the already validated engineering paths and scope identities. Only the new
        // publication batch is consumed, even though the provider delivered a full batch.
        completed = { ...pending, publication_sources: source.publication_sources ?? [],
          publication_batch: { path: source.materialization!, sha256: source.materialization_content_sha256! } };
        if (source.missing_materials) completed.missing_materials = source.missing_materials;
        else delete completed.missing_materials;
        delete completed.waiting;
      } else completed = source;
    } catch (error) {
      return wait(`取材提供方交回的单据材料未通过身份、目录或原件哈希核验：${(error as Error).message}`, '由取材提供方修正本单物化结果后，再续办同一原请求');
    }
    input.persist(completed);
    return completed;
  } finally { releaseLock(lockPath, lock.ownerId); }
}
