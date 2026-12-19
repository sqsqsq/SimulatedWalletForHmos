import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { markdownLinks } from '../../skills/story/scripts/core/story-check.mjs';


const loaded = new Map();

/**
 * @param {string} projectRoot 消费工程根（含 framework.config.json 与 framework/）
 * @returns {{ root: string, frameworkRoot: string, harness: string, require: (id: string) => any, module: (rel: string) => any }}
 */
export function loadNative(projectRoot) {
  const root = path.resolve(projectRoot);
  if (loaded.has(root)) return loaded.get(root);
  const frameworkRoot = path.join(root, 'framework');
  const harness = path.join(frameworkRoot, 'harness');
  const pkg = path.join(harness, 'package.json');
  if (!fs.existsSync(pkg)) throw new Error(`${root} 没有接入 Framework（缺 framework/harness/package.json）`);
  const req = createRequire(pkg);
  try {
    req('ts-node').register({ project: path.join(harness, 'tsconfig.json'), transpileOnly: true });
  } catch (e) {
    throw new Error(`Framework harness 的依赖不可用（${e?.code ?? e?.message ?? e}）：先在 ${harness} 下跑 npm install`);
  }
  const api = {
    root, frameworkRoot, harness,
    require: req,
    module: rel => req(path.join(harness, ...rel.split('/'))),
  };
  loaded.set(root, api);
  return api;
}

const rel = (root, p) => path.relative(root, p).split(path.sep).join('/');
const failure = (status, error) => ({ status, issues: [{ code: error?.code ?? 'error', message: String(error?.message ?? error) }] });

/** 蓝图的原生完整引用：整蓝图为目标，指向读到的那一版字节。 */
function blueprintRef(loaded, blueprintId) {
  const b = loaded.blueprint;
  return {
    artifact: 'component-blueprint@1', component_id: b.component_id, blueprint_id: blueprintId,
    revision: b.revision, source_fingerprint: b.source_fingerprint, artifact_sha256: loaded.artifactSha256,
    target: { kind: 'blueprint', id: blueprintId },
  };
}

/** 证据强度的高低：蓝图声明的不能高于来源本身能证明的。材料与人的原话都只证明读到了这些字节，
 *  不因整份是人工答复就升为 authoritative——原话支持什么、批准什么由实际内容与权限核。 */
const STRENGTH = { unknown: 0, inferred: 1, observed: 2, authoritative: 3 };

/**
 * 这一版蓝图采用了这个需求的来源没有：需求条目或设计依据至少引了一份本需求登记的材料，引用落在需求目录里的都是登记文件，
 * 声明来源的原字节与声明摘要一致、采用版本的文件与登记摘要一致，条目声明的证据强度不高于来源能证明的。
 * 支撑材料不必成为需求条目；需求内容是否被设计落实、没引的材料是不是漏了，由独立质询与审查判断。
 * `adopted` 是同一次读取得到的来源索引（`source_index`）。
 */
function scopeConsumption(projectRoot, adopted, requirement) {
  const issues = adopted.problems.map(message => ({ code: 'scope_source_invalid', message }));
  issues.push(...readSourceFiles(projectRoot, adopted.sources).problems.map(message => ({ code: 'scope_source_unreadable', message })));
  const own = adopted.requirements[0];
  issues.push(...readSourceFiles(projectRoot, [...(own?.files ?? []), ...adopted.projectFiles]).problems
    .map(message => ({ code: 'adopted_source_unreadable', message })));
  if (!own?.versions.length) {
    issues.push({ code: 'scope_item_not_consumed', message: `蓝图的需求条目与设计依据没有引用需求 ${requirement} 登记的材料` });
  } else {
    const roles = new Map(own.files.map(f => [f.path, f.role]));
    const guard = loadNative(projectRoot).module('scripts/utils/project-relative-path.ts');
    for (const s of adopted.sources) {
      let file;
      try {
        file = path.posix.normalize(guard.validateProjectRelativePath(loadNative(projectRoot).root, s.path.split('#')[0], 'source_ref'));
      } catch {
        continue;
      }
      if (!roles.has(file)) continue;
      // 人答文件在这里只作原话证据：条目或设计依据声明的强度高于 observed 时，
      // 不能由「整份是 answer」拿到授权，回真实原话与权限核。
      const most = 'observed';
      if ((STRENGTH[s.provenance?.evidence_strength] ?? 0) > STRENGTH[most]) {
        issues.push({ code: 'scope_item_not_consumed', item_id: s.item_id,
          message: `条目 ${s.item_id} 声明为 ${s.provenance?.evidence_strength}，来源 ${file} 只能证明 ${most}` });
      }
    }
  }
  return { status: issues.length ? 'unconsumed' : 'ok', issues };
}

/**
 * 读蓝图：draft 可返回未准入草稿与原生 issues，delivery 要求已准入。每次调用都按此刻的字节读，同一命令里的读者共用这一份结果。
 * 前后两次读到的蓝图或契约权威文件字节不同（期间被改写）报 stale，不消费混合对象。
 * `source_index` 是这一版蓝图实际依据的来源（`sourcesOf`，契约权威取这次原生完整检查的结论）；
 * 给了需求 id 时按它认采用版本，并一并回答 `consumption`：这一版蓝图的需求条目与设计依据引用了这个需求登记的材料没有。
 * 已准入时列出活动施工单位 `units`（原生枚举、去掉已被取代的）：身份、Feature 标识与原生目录（工程相对）；
 * 给了 `reportPhases` 时每个单位另带 `phase_reports: [{phase, dir}|{phase, error}]`（phaseReportsDir 的原生结果）。
 */
export function readBlueprint(projectRoot, blueprintId, purpose = 'draft', consume = null, reportPhases = null) {
  const native = loadNative(projectRoot);
  const paths = native.module('scripts/utils/component-blueprint-path.ts');
  const check = native.module('scripts/check-component-blueprint.ts');
  let first;
  let checked;
  let bytes;
  try {
    first = paths.loadCanonicalBlueprint(native.root, blueprintId);
    bytes = authorityBytes(native, first.blueprint);
    checked = check.checkCanonicalComponentBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure(e?.code === 'component_blueprint_missing' ? 'missing' : 'invalid', e);
  }
  if (checked.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  const admitted = !(checked.issues ?? []).some(i => i?.severity === 'BLOCKER');
  let last;
  try {
    last = paths.loadCanonicalBlueprint(native.root, blueprintId);
  } catch (e) {
    return failure('stale', e);
  }
  if (last.artifactSha256 !== first.artifactSha256) {
    return { status: 'stale', issues: [{ code: 'blueprint_changed_while_reading', message: '读取期间蓝图被改写，重新读取' }] };
  }
  if (!sameBytes(bytes, authorityBytes(native, last.blueprint))) {
    return { status: 'stale', issues: [{ code: 'contract_authority_changed_while_reading', message: '读取期间契约权威文件被改写，重新读取' }] };
  }
  const requirement = consume ?? blueprintId;
  const sourceIndex = sourcesOf(native, checked.blueprint, requirement,
    { issues: checked.issues ?? [], bytes, canonicalPath: checked.canonicalPath });
  const out = {
    status: 'ok', canonical_path: rel(native.root, checked.canonicalPath), blueprint: checked.blueprint,
    blueprint_ref: blueprintRef(checked, blueprintId), admitted, issues: checked.issues ?? [],
    projection: readProjection(native, checked, blueprintId), units: admitted ? activeUnits(native, projectRoot, blueprintId, reportPhases) : [],
    source_index: sourceIndex,
    ...(consume ? { consumption: scopeConsumption(projectRoot, sourceIndex, consume) } : {}),
  };
  if (purpose === 'delivery' && !admitted) out.status = 'not_admitted';
  return out;
}
function activeUnits(native, projectRoot, blueprintId, reportPhases) {
  const retired = native.module('scripts/utils/component-closure-inputs.ts').retiredChangeUnitIds(native.root, blueprintId);
  const encode = native.module('scripts/utils/feature-identity.js').encodeCuFeatureId;
  return native.module('scripts/utils/change-unit-path.ts').enumerateCanonicalChangeUnits(native.root, blueprintId)
    .map(u => String(u.changeUnit.change_unit_id)).filter(id => !retired.has(id)).sort()
    .map(id => {
      const featureId = encode(blueprintId, id);
      const dir = featureDir(projectRoot, featureId);
      return { change_unit_id: id, feature_id: featureId, path: dir ? rel(native.root, dir) : null,
        ...(reportPhases ? { phase_reports: reportPhases.map(phase => ({ phase, ...phaseReportsDir(projectRoot, featureId, phase) })) } : {}) };
    });
}

/** 蓝图旁的原生评审投影：没有、与这一版 canonical 的确定性派生对不上（stale）、有效。 */
function readProjection(native, checked, blueprintId) {
  const file = path.join(path.dirname(checked.canonicalPath), 'component-blueprint.review.md');
  const out = { path: rel(native.root, file) };
  if (!fs.existsSync(file)) return { ...out, status: 'missing', issues: [] };
  const issues = native.module('scripts/utils/blueprint-host-seams.ts')
    .validateBlueprintReviewPublication(fs.readFileSync(file, 'utf8'), native.root, String(blueprintId));
  return { ...out, status: issues.length ? 'stale' : 'valid', issues };
}
function resolveIdentityParts(native, feature) {
  const identity = native.module('scripts/utils/feature-identity.js');
  const { loadFrameworkConfig } = native.module('config.ts');
  const kind = identity.classifyFeatureId(feature);
  const relPath = identity.featureRelativePath(feature);
  const featuresDir = loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  const dir = path.join(native.root, ...featuresDir.split('/'), ...String(relPath).split('/'));
  return { kind, relPath, featuresDir, dir };
}
export function featureIdentity(projectRoot, feature) {
  const native = loadNative(projectRoot);
  let parts;
  try {
    parts = resolveIdentityParts(native, feature);
  } catch (e) {
    return failure('invalid', e);
  }
  const out = { status: 'ok', ...parts.kind, dir: parts.dir, design_refs: [], blueprint_ref: null, issues: [] };
  if (parts.kind.kind !== 'cu') return out;
  try {
    const unit = native.module('scripts/utils/change-unit-path.ts').loadCanonicalChangeUnit(native.root, parts.kind.blueprintId, parts.kind.changeUnitId).changeUnit;
    return { ...out, design_refs: unit.design_refs ?? [], blueprint_ref: unit.component_blueprint_ref };
  } catch (e) {
    return { ...out, ...failure('invalid', e) };
  }
}
export function phaseReportsDir(projectRoot, feature, phase) {
  try {
    const native = loadNative(projectRoot);
    return { dir: native.module('config.ts').featurePhaseReportsDir(native.root, feature, phase, native.frameworkRoot) };
  } catch (e) {
    return { error: String(e?.message ?? e).split(/\r?\n/)[0] };
  }
}

/** 本阶段产物所在的目录，取原生身份给出的位置；身份认不出时为 null，由调用方报原生给的问题，不自拼目录。 */
export function featureDir(projectRoot, feature) {
  return featureIdentity(projectRoot, feature).dir ?? null;
}
function requirementIndex(native, root) {
  let index;
  try {
    index = JSON.parse(fs.readFileSync(path.join(native.root, ...root.split('/'), 'AR', 'story-src', 'materials.json'), 'utf8'));
  } catch {
    return null;
  }
  if (Array.isArray(index?.files) && Array.isArray(index?.sources)) return index;
  if (index?.schema !== 1 || !Array.isArray(index?.items)) return null;
  const files = [], bySource = new Map();
  for (const top of index.items) {
    const sid = String(top?.id ?? top?.source_id ?? '');
    for (const it of [...(Array.isArray(top?.history) ? top.history : []), top]) {
      const ver = Number(it?.version ?? top?.version ?? 1), kind = String(it?.kind ?? top?.kind ?? 'local');
      const sp = typeof it?.source === 'string' ? it.source : (it?.source?.path ?? ''), dir = it?.dir ?? top?.dir ?? (sp.includes('/') ? sp.slice(0, sp.lastIndexOf('/')) : null);
      const origSha = it?.source?.sha256 ?? it?.sha256;
      if (sp && origSha) files.push({ path: sp, sha256: origSha, role: 'original', source_id: sid, version: ver, kind, dir });
      if (it?.reading?.path && it?.reading?.sha256) files.push({ path: it.reading.path, sha256: it.reading.sha256, role: 'text', source_id: sid, version: ver, kind, dir });
      for (const a of (Array.isArray(it?.assets) ? it.assets : [])) if (a?.path && a?.sha256) files.push({ path: a.path, sha256: a.sha256, role: 'image', source_id: sid, version: ver, kind, dir });
      bySource.set(sid, [...(bySource.get(sid) ?? []), { version: ver, kind, original: sp && origSha ? { path: sp, sha256: origSha } : null, readable: it?.reading ?? null }]);
    }
  }
  for (const [dp, d] of Object.entries(index.drafts ?? {})) {
    const versions = [];
    for (const v of d?.versions ?? []) {
      if (!v?.readable?.path || !v?.readable?.sha256) continue;
      files.push({
        path: v.readable.path, sha256: v.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: v.version, kind: 'draft',
        components: Array.isArray(v.components) ? v.components : [],
        dir: v.readable.path.includes('/') ? v.readable.path.slice(0, v.readable.path.lastIndexOf('/')) : null,
      });
      versions.push({ version: v.version, kind: 'draft', original: null, readable: v.readable });
    }
    const last = d?.versions?.at(-1);
    if (last?.readable?.path) {
      files.push({
        path: dp, sha256: last.current_sha256 ?? last.readable.sha256, role: 'text',
        source_id: `draft:${dp}`, version: last.version, kind: 'draft',
        components: Array.isArray(last.components) ? last.components : [],
        reference: { path: last.readable.path, sha256: last.readable.sha256 },
      });
    }
    if (versions.length) bySource.set(`draft:${dp}`, versions);
  }
  return { ...index, files, sources: [...bySource.entries()].map(([source_id, versions]) => ({ source_id, kind: versions[0]?.kind ?? 'local', versions })) };
}

/** 一行登记文件换成工程相对路径与 `sha256:<64 位>`。 */
const fileOf = (root, row) => ({ path: `${root}/${row.path}`, sha256: `sha256:${row.sha256}`, role: row.role,
  source_id: row.source_id, version: row.version, kind: row.kind, dir: row.dir });

/** Markdown 正文里的本地链接与图片目标（相对它自己），按 `markdownLinks` 的完整目标读法；外部链接与文内锚点不算。 */
function localTargets(text, fromDir) {
  const out = [];
  for (const line of String(text).split(/\r?\n/)) {
    for (const { target } of markdownLinks(line).links) {
      if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target) || /^[#/]/.test(target)) continue;
      let file;
      try { file = decodeURIComponent(target.split(/[?#]/)[0]); } catch { continue; }
      if (file) out.push(path.posix.normalize(path.posix.join(fromDir, file)));
    }
  }
  return out;
}

/** 来源引用连同它在蓝图里的位置：provenance 取 source_ref（原生 validateOwnedCollections 覆盖的各集合，含合同对象自身）。
 * 设计实体（视图节点与运行数据流、关系、决定与缺口、合同对象）自身的 provenance 标 `design`：它说这个设计对象依据什么形成，
 * 可以指登记的材料，也可以指本蓝图设计目录里的设计记录；蓝图根与 discovery 事实的来源是事实材料。
 * 合同各段的 source_ref 是契约权威，见 `authorityRefs`。 */
function refsOf(blueprint) {
  const support = [];
  const conflicts = [];
  const put = (list, ref, where, provenance = null, design = false) => {
    if (typeof ref === 'string' && ref.trim()) list.push({ path: ref.trim(), where, provenance, design });
  };
  const prov = (list, obj, where, design = false) => put(list, obj?.provenance?.source_ref, where, obj?.provenance ?? null, design);
  prov(support, blueprint, 'provenance');
  (blueprint?.discovery?.inputs?.current_scope_items ?? []).forEach((it, i) => {
    put(support, it?.source_ref ?? it?.provenance?.source_ref, `discovery.inputs.current_scope_items[${it?.item_id ?? i}]`, it?.provenance ?? null);
  });
  (blueprint?.discovery?.requirement_traceability ?? []).forEach((t, i) => {
    put(support, t?.source_ref ?? t?.provenance?.source_ref, `discovery.requirement_traceability[${t?.item_id ?? i}]`, t?.provenance ?? null);
  });
  (blueprint?.design_views ?? []).forEach((v, i) => {
    (v?.nodes ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].nodes[${n?.node_id ?? j}]`, true));
    (v?.runtime_data_flows ?? []).forEach((n, j) => prov(support, n, `design_views[${v?.view_id ?? i}].runtime_data_flows[${j}]`, true));
  });
  (blueprint?.relations ?? []).forEach((r, i) => prov(support, r, `relations[${r?.relation_id ?? i}]`, true));
  for (const key of ['decisions', 'gaps']) {
    (blueprint?.decisions_and_gaps?.[key] ?? []).forEach((d, i) =>
      prov(support, d, `decisions_and_gaps.${key}[${d?.decision_id ?? d?.gap_id ?? i}]`, true));
  }
  (blueprint?.contracts ?? []).forEach((c, i) => prov(support, c, `contracts[${c?.contract_id ?? i}]`, true));
  (blueprint?.discovery?.conflicts ?? []).forEach((c, i) => {
    prov(conflicts, c, `discovery.conflicts[${i}]`);
    (c?.sources ?? []).forEach((s, j) => (typeof s === 'string'
      ? put(conflicts, s, `discovery.conflicts[${i}].sources[${j}]`)
      : put(conflicts, s?.source_ref ?? s?.provenance?.source_ref, `discovery.conflicts[${i}].sources[${j}]`)));
  });
  return { support, conflicts };
}

/** 契约各段的权威引用，位置与原生 `validateBlueprintContracts` 逐段核对的相同：operation、DTO 及字段、mappings、errors、idempotency、nfr。 */
function authorityRefs(blueprint) {
  const out = [];
  (blueprint?.contracts ?? []).forEach((c, i) => {
    const id = c?.contract_id ?? i;
    const parts = [['operation', c?.operation], ['request_dto', c?.request_dto], ['response_dto', c?.response_dto],
      ...(c?.request_dto?.fields ?? []).map((f, j) => [`request_dto.fields[${j}]`, f]),
      ...(c?.response_dto?.fields ?? []).map((f, j) => [`response_dto.fields[${j}]`, f]),
      ...(c?.mappings ?? []).map((m, j) => [`mappings[${j}]`, m]),
      ['errors', c?.errors], ['idempotency', c?.idempotency], ['nfr', c?.nfr]];
    for (const [at, part] of parts) {
      if (typeof part?.source_ref === 'string' && part.source_ref.trim()) out.push({ ref: part.source_ref.trim(), where: `contracts[${id}].${at}` });
    }
  });
  return out;
}

/** 无片段的规范工程相对路径；越出工程根或不是相对路径为 null（原生按自己的规则报）。 */
function projectFile(native, ref) {
  try {
    return path.posix.normalize(native.module('scripts/utils/project-relative-path.ts')
      .validateProjectRelativePath(native.root, String(ref ?? '').split('#')[0], 'source_ref'));
  } catch {
    return null;
  }
}

/** 带 scheme 前缀的出处（如 `interview:…`）：原生合法的非文件出处，不按工程文件读。 */
const withScheme = ref => /^[A-Za-z][A-Za-z0-9+.-]*:/.test(String(ref ?? ''));

/**
 * 契约权威文件的规范工程相对路径，按原生契约 loader 的同一读法：相对路径解析到工程根之下即可（含 `a/../b` 这类等价写法），
 * 绝对路径、带协议或越出工程根为 null（原生对它们报问题）。
 */
function authorityFile(native, ref) {
  const rel = String(ref ?? '').split('#')[0];
  if (!rel.trim() || path.isAbsolute(rel) || withScheme(rel)) return null;
  const inside = path.relative(native.root, path.resolve(native.root, rel));
  if (!inside || inside === '..' || inside.startsWith(`..${path.sep}`) || path.isAbsolute(inside)) return null;
  return inside.split(path.sep).join('/');
}

/** 契约权威文件此刻的原始字节：文件 → 字节（读不到为 null）。原生核对前后各取一次，判读取期间有没有被改写。 */
function authorityBytes(native, blueprint) {
  const out = new Map();
  for (const { ref } of authorityRefs(blueprint)) {
    const file = authorityFile(native, ref);
    if (!file || out.has(file)) continue;
    try { out.set(file, fs.readFileSync(path.join(native.root, ...file.split('/')))); } catch { out.set(file, null); }
  }
  return out;
}

const sameBytes = (a, b) => a.size === b.size && [...a].every(([f, x]) => {
  const y = b.get(f);
  return x === null ? y === null : Boolean(y) && x.equals(y);
});

/**
 * 契约权威：原生已逐段核过的引用与它们所在的文件。原生对契约权威没有报问题时，每份文件给出这次核对时的原字节摘要；
 * 有问题时整组不完整（`sha256` 为 null），原生问题原样保留，不按段落拆开放行。
 */
function authorityOf(native, blueprint, checked) {
  const refs = authorityRefs(blueprint);
  const issues = checked.issues.filter(i => String(i?.id ?? '').startsWith('blueprint_contract_authority_'))
    .map(i => ({ id: i.id, path: i.path, message: i.message }));
  const exact = new Map();
  const files = new Map();
  for (const r of refs) {
    const file = authorityFile(native, r.ref);
    if (!file) continue;
    exact.set(r.ref, file);
    if (!files.has(file)) files.set(file, { path: file, sha256: null, role: 'contract_authority', refs: [] });
    files.get(file).refs.push({ ref: r.ref, where: r.where });
  }
  if (!issues.length) {
    for (const f of files.values()) {
      const bytes = checked.bytes.get(f.path);
      if (bytes) f.sha256 = `sha256:${crypto.createHash('sha256').update(bytes).digest('hex')}`;
    }
  }
  return { exact, files, issues };
}

/**
 * 蓝图实际依据的来源与本需求的采用版本 —— 真实需求条目、支撑依据、冲突核源与必读人答各自分开，不保存第二份采用清单。
 *
 * - `sources`：原生 `currentScopeItems` 的声明（原引用连同片段、声明摘要、条目身份与 provenance）——真实需求、目标、约束与风险；
 *   说明文字、reader_guide 指针、示例与被否方案里的同名字段不算；
 * - `conflicts`：`discovery.conflicts` 引的来源，供核源，不算已采用；
 * - `authorityFiles`：合同各段 `source_ref` 指向的契约权威文件（`{path, sha256, role: 'contract_authority', refs: [{ref, where}]}`），
 *   JSON Pointer 与内容由原生契约校验核对，这里不再按材料或文字片段核；原生对契约权威报了问题时整组不完整，问题原样在
 *   `authorityIssues`（`{id, path, message}`）与 `problems` 里，`sha256` 为 null。依据或冲突引用与某段的引用完全相同时就是这一段权威，
 *   记进那份文件的 `refs`；落在权威文件里、却不是原生核过的那一段的引用逐条报出；
 * - 需求 `requirement`（默认蓝图标识，蓝图与需求同根）的材料索引 `files` 视图登记的稳定文件：被需求条目、依据与冲突引用命中的来源版本
 *   就是采用的版本，按版本展开成全部文件（原件、阅读稿、图、会议的 raw/纠偏/阅读件），聚合稿按它那一版固定的组成展开，
 *   Markdown 阅读稿引的登记文件一并加入；图是资源叶子，只取被引的那一份。引用会换版的当前位置（带 `reference` 的别名行）
 *   不算依据，报出它此刻对应的稳定文件；几个版本共用的留存按 provenance 的 `source_revision` 认版本，认不出就报候选；
 *   最新一版人工答复作为独立必读（`answers`），不取决于有没有被引用。
 * - `projectFiles`：支撑与冲突依据引用的需求目录以外的工程文件（`role: 'project_file'`），以及设计实体引用的、
 *   本蓝图 canonical 所在设计目录里的设计记录（`role: 'design_file'`），按原生来源解析（片段要在文件里）读出原始字节摘要，
 *   作为设计来源身份的一部分交给读者；它们不算采用了本需求的材料。带 scheme 前缀的引用（如 `interview:…`，原生合法的非文件出处）
 *   按原生合同保留在 `support`，不当材料。工程文件与设计记录不在或片段不在，逐条报出。
 * 支撑与冲突引用带片段时按原生来源解析核片段。引用落在需求目录里、却既不是登记文件也不是设计目录里设计实体引的设计记录的（含冲突依据），
 * 逐条报出，不静默过滤。
 * 采用版本的 Markdown 阅读稿链到的登记文件，连同它所在的整个版本一起加入，沿着读下去它的图也在。
 *
 * 只在 `readBlueprint` 里随原生完整检查算一次，读者都用读取结果的 `source_index`，不另核一遍。
 *
 * @returns {{status: 'ok'|'incomplete', sources: object[], support: object[], conflicts: object[], projectFiles: object[],
 *   authorityFiles: object[], authorityIssues: object[],
 *   requirements: {requirement: string, root: string, versions: string[], files: object[], answers: object[], conflictFiles: object[]}[],
 *   problems: string[]}}
 */
function sourcesOf(native, blueprint, requirement, checked) {
  const out = { status: 'ok', sources: [], support: [], conflicts: [], projectFiles: [], authorityFiles: [], authorityIssues: [],
    requirements: [], problems: [] };
  const featuresDir = native.module('config.ts').loadFrameworkConfig(native.root).paths?.features_dir ?? 'doc/features';
  const root = `${path.posix.normalize(featuresDir)}/${requirement}`;
  const fileAt = ref => projectFile(native, ref);
  // 本蓝图 canonical 所在的设计目录：取原生这次加载的路径，不按需求名拼
  const designDir = checked.canonicalPath ? `${path.posix.dirname(rel(native.root, checked.canonicalPath))}/` : null;
  const designRecord = (r, file) => Boolean(r.design && designDir && file?.startsWith(designDir));
  for (const item of native.module('scripts/utils/blueprint-requirement-traceability.ts').currentScopeItems(blueprint)) {
    if (!fileAt(item.source_ref)) {
      out.problems.push(`蓝图条目 ${item.item_id} 的来源 ${item.source_ref} 不是工程内路径——设计负责方处理`);
      continue;
    }
    out.sources.push({ path: String(item.source_ref), sha256: String(item.source_sha256 ?? ''), item_id: String(item.item_id),
      kind: item.kind, provenance: item.provenance ?? null, where: `discovery.inputs.current_scope_items[${item.item_id}]` });
  }
  const authority = authorityOf(native, blueprint, checked);
  if (authority.issues.length) {
    out.status = 'incomplete';
    out.authorityIssues = authority.issues;
    out.problems.push(...authority.issues.map(i => `契约权威 ${i.path}：${i.message}——设计负责方按原生问题修正契约段或权威文件`));
  }
  // 依据与冲突引用里的契约权威：与某段引用完全相同的就是那一段，同文件的其它位置原生没有核过
  const notAuthority = (r) => {
    const exact = authority.exact.get(r.path);
    if (exact) {
      authority.files.get(exact).refs.push({ ref: r.path, where: r.where });
      return false;
    }
    const file = authorityFile(native, r.path);
    if (file && authority.files.has(file)) {
      out.problems.push(`${r.where} 引用的 ${r.path} 落在契约权威文件 ${file}，不是 contracts 里原生核过的那一段：`
        + '权威文件的内容只经契约段的 source_ref 由原生核对——设计负责方处理');
      return false;
    }
    return true;
  };
  const inRoot = (file) => file && file.startsWith(`${root}/`);
  const index = requirementIndex(native, root);
  const registered = file => Boolean(index?.files?.some(x => `${root}/${x.path}` === file));
  const refs = refsOf(blueprint);
  for (const r of [...refs.support, ...refs.conflicts]) {
    const file = fileAt(r.path) ?? authorityFile(native, r.path), badKind = r.provenance?.source_kind === 'human', badStrength = r.provenance?.evidence_strength === 'authoritative';
    if (inRoot(file) && !registered(file) && (badKind || badStrength)) {
      out.problems.push(`${r.where} 引用的未登记本地文件 ${file} 不得声明 ${badKind ? 'source_kind=human' : 'evidence_strength=authoritative'}：本需求未登记自建记录最高仅认 observed，人工裁决须走正式人答或 /story update`);
    }
  }
  const support = refs.support.filter(notAuthority);
  const conflicts = refs.conflicts.filter(notAuthority);
  out.support = support;
  out.conflicts = conflicts;
  out.authorityFiles = [...authority.files.values()].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
  // 支撑与冲突引用按原生来源解析：片段要在文件里；需求目录以外的现存工程文件读出摘要，进来源身份
  const resolve = native.module('scripts/utils/blueprint-requirement-traceability.ts').resolveCurrentScopeSource;
  const exists = (file) => { try { return fs.statSync(path.join(native.root, ...file.split('/'))).isFile(); } catch { return false; } };
  const design = new Set();
  for (const [use, list] of [['support', support], ['conflict', conflicts]]) {
    for (const r of list) {
      const file = fileAt(r.path);
      const record = designRecord(r, file) && !registered(file);
      if (record) design.add(r);
      if (!file || withScheme(r.path)) continue;
      if (!exists(file)) {
        // 需求目录里别的文件由下面按材料索引核；设计记录与需求目录以外的工程文件在这里报
        if (record || !inRoot(file)) {
          out.problems.push(`${r.where} 引用的${record ? '设计记录' : '工程文件'} ${r.path} 不在——设计负责方补上这份文件或改正引用`);
        }
        continue;
      }
      try {
        const got = resolve(native.root, r.path);
        if (!inRoot(file)) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'project_file', use, where: r.where });
        else if (record) out.projectFiles.push({ path: file, sha256: got.source_sha256, role: 'design_file', use, where: r.where });
      } catch (e) {
        out.problems.push(`${r.where} 引用的 ${r.path} 解析不了：${String(e?.message ?? e).split(/\r?\n/)[0]}——设计负责方按原文修正片段`);
      }
    }
  }
  const cited = [...out.sources, ...support.filter(r => !design.has(r))].map(r => ({ ...r, file: fileAt(r.path) }));
  if (!index) {
    if (cited.some(r => inRoot(r.file))) out.problems.push(`需求 ${requirement} 的材料索引读不出来（或不是本版带 files 视图的索引）——重跑 \`story-cli import\` 重建`);
    return out;
  }
  // 同一路径可以是几个来源版本共用的留存（同字节的原件、共享的图）：按路径分组，不让最后一行盖掉来源身份
  const versionKey = r => `${r.source_id}@${r.version}`;
  const rows = new Map();
  for (const r of index.files) {
    const at = `${root}/${r.path}`;
    const group = rows.get(at) ?? [];
    if (!group.some(x => versionKey(x) === versionKey(r))) group.push(r);
    rows.set(at, group);
  }
  const stable = index.files.filter(r => !r.reference);
  const isImage = group => group.every(r => r.role === 'image');
  const versionOf = r => (index.sources ?? []).find(s => s?.source_id === r.source_id)?.versions?.find(x => x?.version === r.version);
  const reading = (r) => {
    const v = versionOf(r);
    return `${root}/${(v?.readable ?? v?.original)?.path ?? r.path}`;
  };
  // 图作资源叶子：只取这份文件，不声称采用了含它的版本；单独一份界面图本身就是一个来源版本，引它就是采用它
  const leaf = group => ({ ...fileOf(root, group[0]), dir: null, ...(group.length > 1 ? { source_id: null, version: null } : {}) });
  const ownImage = group => group.length === 1 && versionOf(group[0])?.original?.path === group[0].path;
  // 一处引用落到哪个来源版本：当前位置（别名）不是依据，报出对应的稳定文件；几个版本共用的留存按 provenance 写明的版本认，
  // 认不出就列候选阅读稿；图是资源叶子，只取这份文件、不把含它的版本都算采用。叶子按用途各自归集（采用、冲突核源）
  const pick = (r, file, label, leaves) => {
    const group = rows.get(file);
    if (!group) {
      out.problems.push(`${r.where} 引用的${label} ${file} 不是需求 ${requirement} 材料索引登记的文件（不在或没导入）——设计负责方按材料索引 files 同步`);
      return null;
    }
    const alias = group.find(x => x.reference);
    if (alias) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是会换版的当前位置，不是依据：它此刻对应 ${root}/${alias.reference.path}`
        + `（${versionKey(alias)}）——设计负责方把引用改成这份稳定文件`);
      return null;
    }
    const named = String(r.provenance?.source_revision ?? '').trim();
    const explicitMatVer = (() => {
      const mv = r.provenance?.material_version;
      if (mv !== undefined && mv !== null && String(mv).trim()) {
        const cleanVer = String(mv).trim().replace(/^v/i, '');
        return { source_id: group.length === 1 ? group[0].source_id : null, version: cleanVer, raw: `v${cleanVer}` };
      }
      const m = named.match(/^(.+)@v?(\d+)$/i);
      if (!m) return null;
      const knownIds = new Set(index.files.map(x => x.source_id).filter(Boolean));
      return (knownIds.has(m[1]) || group.some(x => x.source_id === m[1]))
        ? { source_id: m[1], version: m[2], raw: named }
        : null;
    })();
    if (explicitMatVer) {
      const matched = group.find(x => (!explicitMatVer.source_id || x.source_id === explicitMatVer.source_id) && String(x.version) === explicitMatVer.version);
      if (!matched) {
        out.problems.push(`${r.where} 引用的${label} ${file} 声明材料版本 ${explicitMatVer.raw} 与导入记录稳定版本 ${group.map(x => `${x.source_id}@v${x.version}`).join('、')} 不一致——设计负责方改引实际已导入版本或先重新导入`);
        return null;
      }
      if (isImage(group) && !ownImage(group)) {
        if (!leaves.has(file)) leaves.set(file, leaf([matched]));
        return null;
      }
      return versionKey(matched);
    }
    if (isImage(group) && !ownImage(group)) {
      if (!leaves.has(file)) leaves.set(file, leaf(group));
      return null;
    }
    const hit = group.length === 1 ? group[0] : group.find(x => `${x.source_id}@v${x.version}` === named);
    if (!hit) {
      out.problems.push(`${r.where} 引用的${label} ${file} 是 ${group.map(versionKey).join('、')} 共用的留存，认不出是哪一版`
        + `——设计负责方改引那一版的阅读稿：${[...new Set(group.map(reading))].join('、')}`);
      return null;
    }
    return versionKey(hit);
  };
  const adopted = new Set();
  const conflicted = new Set();
  const adoptedLeaves = new Map();
  const conflictLeaves = new Map();
  for (const r of cited) {
    if (!inRoot(r.file)) continue;
    const key = pick(r, r.file, '', adoptedLeaves);
    if (key) adopted.add(key);
  }
  for (const r of conflicts) {
    const file = fileAt(r.path);
    if (!inRoot(file) || design.has(r)) continue;
    const key = pick(r, file, '冲突依据', conflictLeaves);
    if (key) conflicted.add(key);
  }
  // 版本展开：只取稳定行。聚合稿按它这一版固定的组成展开；阅读稿链到的登记文件连同它的整个版本加入（图只取那一份），
  // 新加入的阅读稿接着读，直到没有新版本；末尾补上这一用途直接引的与链到的图。阅读稿链到会换版的当前位置是生产缺口，报出来
  const expand = (seed, use, leaves) => {
    const keys = new Set(seed);
    const queue = [...keys];
    const files = [];
    while (queue.length) {
      const key = queue.shift();
      for (const r of stable.filter(x => versionKey(x) === key)) {
        const f = fileOf(root, r);
        files.push(f);
        for (const c of r.components ?? []) {
          const k = String(c);
          if (!keys.has(k)) { keys.add(k); queue.push(k); }
        }
        if (f.role !== 'text' || !/\.md$/i.test(f.path)) continue;
        let text;
        try { text = fs.readFileSync(path.join(native.root, ...f.path.split('/')), 'utf8'); } catch { continue; }
        for (const target of localTargets(text, path.posix.dirname(f.path))) {
          const group = rows.get(target);
          if (!group) continue;
          if (group.some(x => x.reference)) {
            if (use) out.problems.push(`${f.path} 链到会换版的当前位置 ${target}：稳定阅读稿要链当时那一份，重跑导入改写`);
            continue;
          }
          if (isImage(group)) {
            if (!files.some(x => x.path === target) && !leaves.has(target)) leaves.set(target, leaf(group));
            continue;
          }
          for (const row of group) {
            if (!keys.has(versionKey(row))) { keys.add(versionKey(row)); queue.push(versionKey(row)); }
          }
        }
      }
    }
    for (const [file, f] of leaves) if (!files.some(x => x.path === file)) files.push(f);
    return files;
  };
  const files = expand(adopted, true, adoptedLeaves);
  const answers = (() => {
    const mine = (index.sources ?? []).find(s => s?.kind === 'answer');
    const last = mine?.versions?.at(-1);
    return last ? index.files.filter(r => r.source_id === mine.source_id && r.version === last.version).map(r => fileOf(root, r)) : [];
  })();
  out.requirements.push({ requirement, root,
    versions: [...new Set(files.map(f => f.dir).filter(Boolean))].sort(), files, answers,
    conflictFiles: expand(new Set([...conflicted].filter(k => !adopted.has(k))), false, conflictLeaves) });
  return out;
}

/** 设计来源的身份：给定的 [来源, 摘要] 去重排序后的 SHA-256。成文登记与视觉裁定传「采用来源＋必读人答」，按它认依据换没换。 */
export function sourcesIdentity(sources) {
  const rows = [...new Map(sources.map(s => [`${s.path}\0${s.sha256}`, [String(s.path), String(s.sha256)]])).values()]
    .sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
  return crypto.createHash('sha256').update(JSON.stringify(rows)).digest('hex');
}

/**
 * 读声明了摘要的来源：每项的原引用（可带片段）交原生 `resolveCurrentScopeSource`（工程内路径、原字节、片段定位、摘要），
 * 实际摘要要等于声明的 `sha256:<64 位十六进制>`。成功项保留输入的字段，加原生校验后的无片段工程路径 `file_path` 与原字节；
 * 失败项不给字节，按原引用记进 `excluded`（原因）与 `problems`。同一引用同一声明本次只读一次。
 *
 * @param {{path: string, sha256: string}[]} entries
 * @returns {{files: object[], excluded: Map<string,string>, problems: string[]}}
 */
export function readSourceFiles(projectRoot, entries) {
  const native = loadNative(projectRoot);
  const resolve = native.module('scripts/utils/blueprint-requirement-traceability.ts').resolveCurrentScopeSource;
  const guard = native.module('scripts/utils/project-relative-path.ts');
  const out = { files: [], excluded: new Map(), problems: [] };
  const seen = new Map();
  for (const entry of entries) {
    const key = `${entry.path}\0${entry.sha256}`;
    if (!seen.has(key)) {
      const got = {};
      if (!/^sha256:[0-9a-f]{64}$/.test(String(entry.sha256 ?? ''))) {
        got.why = `声明的摘要 ${entry.sha256 || '（空）'} 不是 sha256:<64 位十六进制>`;
      } else {
        try {
          const r = resolve(native.root, String(entry.path));
          if (r.source_sha256 === entry.sha256) {
            got.bytes = r.bytes;
            got.file = path.posix.normalize(guard.validateProjectRelativePath(native.root, String(entry.path).split('#')[0], 'source_ref'));
          } else got.why = `原始字节摘要 ${r.source_sha256} 与声明的 ${entry.sha256} 不符`;
        } catch (e) {
          got.why = String(e?.message ?? e).split(/\r?\n/)[0];
        }
      }
      seen.set(key, got);
      if (got.why) out.problems.push(`${entry.path}：${got.why}`);
    }
    const got = seen.get(key);
    if (got.bytes) out.files.push({ ...entry, file_path: got.file, bytes: got.bytes });
    else out.excluded.set(entry.path, got.why);
  }
  return out;
}
