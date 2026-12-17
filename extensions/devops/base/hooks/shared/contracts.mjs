/**
 * 契约访问器 —— 读 contracts / acceptance，解析实体引用。
 *
 * 义务本身不在这里：它挂在契约实体上，由 `obligations.mjs` 运行期派生。
 * 本模块只负责**读取与解析**，判据在各阶段的 post_check。
 */
import * as fs from 'node:fs';
import { featureDir, readFeature, resolveFeatureArtifact } from './framework-access.mjs';
import { relDisplay } from './paths.mjs';

/**
 * 实体引用语法：`<集合>.<实体>[.<成员>]`。
 * 集合名对齐 contracts.yaml 既有章节——**不自造平行命名空间**。
 */
const ENTITY_KINDS = [
  'data_models',
  'interfaces',
  'components',
  'state_management',
  'navigation',
  'resource_keys',
];

/**
 * 按原生 `inputs.<id>.binding.source`（Testing 取 `cases`，其余阶段取 `acceptance`）与真实可达路径
 * 投影当前阶段的有效验收/用例来源；供 `phaseArtifacts` 与 `knowledge-task.mjs` 共用，不按解析值或默认文件名猜路径。
 */
export function describeAcceptanceSource(projectRoot, feature, f) {
  const inputId = f?.phase === 'testing' && f?.inputs?.cases ? 'cases' : 'acceptance';
  const accSrc = f?.inputs?.[inputId] ?? null;
  const src = accSrc?.binding?.source ?? null;
  const sourceDesc = src
    ? (src.kind === 'artifact' ? `artifact ${src.artifact ?? inputId}` : `${src.kind} ${src.provider_id ?? inputId}`)
    : null;
  const rawRefs = Array.isArray(accSrc?.binding?.source_refs) && accSrc.binding.source_refs.length
    ? accSrc.binding.source_refs.filter(Boolean)
    : (accSrc?.binding?.dependencies ?? []).filter(d => d?.exists && d?.path).map(d => relDisplay(projectRoot, d.path));
  const refs = [...new Set(rawRefs.map(r => String(r).replace(/\\/g, '/')))];
  const isArtifact = accSrc?.state === 'resolved' && src?.kind === 'artifact';
  const resolvedObj = accSrc?.state === 'resolved' && accSrc.value && typeof accSrc.value === 'object' && !Array.isArray(accSrc.value)
    ? accSrc.value
    : null;
  let accVal = null;
  let label;
  let loc;
  if (accSrc?.state === 'resolved') {
    accVal = resolvedObj;
    if (isArtifact) {
      if (refs.length) {
        label = refs[0];
        loc = refs.map(r => `\`${r}\``).join('、');
      } else {
        const localAcc = inputId === 'acceptance' && accVal ? resolveFeatureArtifact(projectRoot, feature, 'acceptance.yaml') : null;
        label = localAcc?.exists ? localAcc.relPath : `原生 artifact 绑定（${sourceDesc}，未提供真实路径）`;
        loc = localAcc?.exists ? `\`${localAcc.relPath}\`` : `原生 artifact 绑定（${sourceDesc}，但绑定未提供真实路径）`;
      }
    } else {
      const bpRef = f?.blueprint_path || f?.identity?.blueprintId || null;
      label = `原生派生验收（${sourceDesc ?? 'derived'}${f?.blueprint_path ? `，蓝图 ${f.blueprint_path}` : refs.length ? `，来源 ${refs[0]}` : '，无独立落盘路径'}）`;
      loc = `原生 resolved ${inputId}（${sourceDesc ?? 'derived'}${bpRef ? `，蓝图 \`${bpRef}\`` : ''}${refs.length ? `，真实来源 ${refs.map(r => `\`${r}\``).join('、')}` : '，无独立落盘文件'}）`;
    }
  } else if (f?.scope === 'not_frozen') {
    // 独立无运行 Feature 本地只读预览：仅在当前 readFeature 实际读出解析值且原生确认物理路径存在时给本地路径，并显式标明预览身份
    accVal = f?.spec?.acceptance ?? null;
    const localAcc = accVal ? resolveFeatureArtifact(projectRoot, feature, 'acceptance.yaml') : null;
    label = localAcc?.exists ? `未冻结只读预览（本地 ${localAcc.relPath}）`
      : f?.blueprint_path ? `未冻结只读预览（蓝图 ${f.blueprint_path}）`
        : '未冻结只读预览（尚无本地验收文件）';
    loc = localAcc?.exists ? `未决（执行范围未冻结，只读预览，本地 \`${localAcc.relPath}\`）`
      : f?.blueprint_path ? `未决（执行范围未冻结，只读预览，蓝图 \`${f.blueprint_path}\`）`
        : '未决（执行范围未冻结，只读预览，尚无本地或蓝图验收文件）';
  } else if (accSrc?.state === 'invalid') {
    accVal = f?.phase === 'spec' && inputId === 'acceptance' ? (f?.spec?.acceptance ?? null) : null;
    label = `未解析（${inputId}=${accSrc.detail ?? 'invalid'}）`;
    loc = `未解析（${accSrc.detail ?? 'invalid'}${refs.length ? `；来源 ${refs.map(r => `\`${r}\``).join('、')}` : ''}）`;
  } else if (!accSrc && f?.spec?.acceptance) {
    // 本阶段自身产生的本地文件（如 spec 阶段产出 acceptance.yaml）：仅在非派生且原生返回真实存在路径时给路径
    accVal = f.spec.acceptance;
    const isDerivedVal = String(f.spec.acceptance.source ?? '').startsWith('derive.');
    const localAcc = !isDerivedVal ? resolveFeatureArtifact(projectRoot, feature, 'acceptance.yaml') : null;
    label = localAcc?.exists ? localAcc.relPath : `当前阶段验收（${sourceDesc ? `绑定 ${sourceDesc}，` : ''}无独立本地路径）`;
    loc = localAcc?.exists ? `\`${localAcc.relPath}\`` : `当前阶段已产出验收值（${sourceDesc ? `绑定 ${sourceDesc}，` : ''}无独立本地路径）`;
  } else {
    label = `缺件（${inputId}=${accSrc?.state ?? 'absent'}${accSrc?.detail ? `：${accSrc.detail}` : ''}）`;
    loc = `缺件（${accSrc?.state ?? 'absent'}${accSrc?.detail ? `：${accSrc.detail}` : ''}）`;
  }
  return { inputId, accSrc, accVal, refs, sourceDesc: sourceDesc ?? 'derived', isArtifact, label, loc };
}

/**
 * 本阶段要核的契约、验收与用例 —— 原生检查器看到的同一份规格（`readFeature(...).spec`）：
 * 范围冻结后是原生解析器选定的输入加本阶段自己的产出（派生、复用、物化都由原生定），没冻结时是原生按本地文件读出的规格。
 * 扩展不另读 YAML、不按文件有无选来源；原生对这个 Feature 与本阶段输入报的问题（身份、过期、形状、缺必需输入）原样带回。
 *
 * @returns {{dir: string|null, contracts: object|null, acceptance: object|null, useCases: object|null,
 *   cases: object|null, scope: string, requiredOutputs: string[]|null, outputsReason: string|null,
 *   acceptanceSource: string, acceptanceRefs: string[], artifact: (name: string) => object, problems: string[], why: string}}
 */
export function phaseArtifacts(projectRoot, feature, phase, runId = null) {
  const f = readFeature(projectRoot, feature, phase, runId ? { goalRunId: runId } : {});
  const problems = (f.issues ?? []).map(i => `原生 ${i.code ?? i.id ?? '问题'}：${i.message ?? ''}`);
  const accInfo = describeAcceptanceSource(projectRoot, feature, f);
  return {
    dir: featureDir(projectRoot, feature),
    contracts: f.spec?.contracts ?? null,
    acceptance: accInfo.accVal,
    useCases: f.spec?.useCases ?? null,
    cases: f.inputs?.cases ?? null,
    scope: f.scope ?? 'not_frozen',
    scopeOwner: f.scope_owner ?? null,
    runId: f.run_id ?? runId ?? null,
    requiredOutputs: Array.isArray(f.required_outputs) ? f.required_outputs : null,
    outputsReason: f.required_outputs_reason ?? null,
    acceptanceSource: accInfo.label,
    acceptanceLoc: accInfo.loc,
    acceptanceIsArtifact: accInfo.isArtifact,
    acceptanceRefs: accInfo.refs,
    artifact: name => resolveFeatureArtifact(projectRoot, feature, name),
    problems,
    why: problems.length ? problems.join('；') : f.scope === 'frozen' ? `原生 ${phase} 阶段解析没有给出这一份` : '本地还没有这一份',
  };
}


function asArray(v) {
  if (Array.isArray(v)) return v;
  if (v === null || v === undefined || v === '') return [];
  return [v];
}

/** 原生契约各集合的身份字段（`framework/harness/scripts/utils/types.ts` 的 ContractsSpec）：接口按 class 认，状态管理按 data 认。 */
const ID_FIELD = { interfaces: 'class', state_management: 'data' };

/**
 * 契约实体的原生身份：接口是 `class`，数据模型、组件、模块是 `name`，状态管理是 `data`；缺这个字段为空串。
 * 义务、模式角色、引用解析、plan 责任方法与送达输出都按它拼地址 `<集合>.<身份>[.<成员 name>]`。
 */
export function entityId(kind, item) {
  if (!item || typeof item !== 'object') return '';
  return String(item[ID_FIELD[kind] ?? 'name'] ?? '').trim();
}

/** 成员的名字：字段、方法、状态、属性、事件按 `name`，子组件是字符串。 */
const memberName = (m) => String(typeof m === 'string' ? m : m?.name ?? '').trim();

/** 条目的成员名集合（字段 / 方法 / 状态 / 属性）。 */
function memberNames(item) {
  if (!item || typeof item !== 'object') return [];
  const out = [];
  for (const key of ['fields', 'methods', 'state', 'props', 'events', 'children']) {
    for (const m of asArray(item[key])) {
      const n = memberName(m);
      if (n) out.push(n);
    }
  }
  return out;
}

/**
 * 解析一个实体引用。
 *
 * @returns {{ok: boolean, reason: string, tail: string}}
 *   `tail` 是引用的末段标识符，coding 阶段拿它去源码里找。
 */
export function resolveEntityRef(contracts, ref) {
  const raw = String(ref ?? '').trim();
  if (!raw) return { ok: false, reason: '空引用', tail: '' };
  const parts = raw.split('.');
  const kind = parts[0];
  const tail = parts[parts.length - 1];
  if (!ENTITY_KINDS.includes(kind)) {
    return {
      ok: false,
      reason: `集合名「${kind}」不在契约章节里（可用：${ENTITY_KINDS.join(' / ')}）`,
      tail,
    };
  }
  if (parts.length < 2) {
    return { ok: false, reason: `引用只写了集合名，没指到具体实体`, tail };
  }
  // resource_keys 是两层对象不是列表：先按两层读法摊成条目，再判空
  const bucket = kind === 'resource_keys' ? resourceEntries(contracts).entries : asArray(contracts?.[kind]);
  if (!bucket.length) {
    return { ok: false, reason: `契约里没有 ${kind} 这一节或它是空的`, tail };
  }

  // resource_keys 是两层对象，引用只认完整的 `resource_keys.<模块>.<分类>.<key>`：
  // key 本身可以带点，所以按整串比，不按段比
  if (kind === 'resource_keys') {
    const hit = bucket.find(e => e.ref === raw);
    return hit
      ? { ok: true, reason: '', tail: hit.key }
      : { ok: false,
          reason: `resource_keys 里没有「${parts.slice(1).join('.')}」（引用写完整的 resource_keys.<模块>.<分类>.<key>）`,
          tail };
  }
  const entity = parts[1];
  const item = bucket.find(it => entityId(kind, it) === entity);
  if (!item) {
    return { ok: false, reason: `${kind} 里没有「${entity}」`, tail };
  }
  if (parts.length === 2) return { ok: true, reason: '', tail: entity };

  const member = parts.slice(2).join('.');
  const members = memberNames(item);
  if (!members.includes(member)) {
    return {
      ok: false,
      reason: `${kind}.${entity} 里没有成员「${member}」`
        + (members.length ? `（现有：${members.slice(0, 6).join('、')}）` : '（该实体没登记任何成员）'),
      tail: member,
    };
  }
  return { ok: true, reason: '', tail: member };
}

/**
 * `resource_keys` 按 framework 的合同读：两层对象 `resource_keys.<模块>.<分类>` 下是资源条目列表
 * （`framework/harness/scripts/utils/types.ts` 的 `Record<string, Record<string, ResourceEntry[]>>`）。
 * 每条资源的引用是完整的 `resource_keys.<模块>.<分类>.<key>`；模块与分类名来自实际键，不硬编码。
 *
 * 缺这一节返回空；形状不是两层对象时报到具体模块或分类——按平铺列表读它，会把每条资源当成
 * 模块名，作者按报错改成两层后，义务反而挂不上。
 *
 * @returns {{entries: {module: string, category: string, key: string, node: object, ref: string}[], problems: string[]}}
 */
export function resourceEntries(contracts) {
  const entries = [];
  const problems = [];
  const rk = contracts?.resource_keys;
  if (rk === undefined || rk === null || rk === '') return { entries, problems };
  const shape = '——framework 合同按两层对象读 resource_keys，形态是 `resource_keys:` → `<模块>:` → `<分类>:` → `- key: …`';
  if (typeof rk !== 'object' || Array.isArray(rk)) {
    problems.push(`contracts.yaml 的 resource_keys 不是「模块 → 分类 → 资源列表」的两层对象（读到${Array.isArray(rk) ? '列表' : typeof rk}）${shape}`);
    return { entries, problems };
  }
  for (const [module, cats] of Object.entries(rk)) {
    if (!cats || typeof cats !== 'object' || Array.isArray(cats)) {
      problems.push(`contracts.yaml 的 resource_keys.${module}：下一层不是「分类 → 资源列表」（读到${Array.isArray(cats) ? '列表' : typeof cats}）${shape}`);
      continue;
    }
    for (const [category, list] of Object.entries(cats)) {
      if (!Array.isArray(list)) {
        problems.push(`contracts.yaml 的 resource_keys.${module}.${category}：不是资源条目列表（读到 ${typeof list}）${shape}`);
        continue;
      }
      list.forEach((node, i) => {
        const key = String(node?.key ?? '').trim();
        if (!key) {
          problems.push(`contracts.yaml 的 resource_keys.${module}.${category} 第 ${i + 1} 条：没有 key——资源条目按 key 认，引用写作 resource_keys.<模块>.<分类>.<key>，must 按这个引用挂`);
          return;
        }
        entries.push({ module, category, key, node, ref: `resource_keys.${module}.${category}.${key}` });
      });
    }
  }
  return { entries, problems };
}

/** 契约预测的实现文件（`files` 与实体自己的 `file`）：实际实现定位的线索，不是写授权，也不是唯一检索范围。 */
export function contractFiles(contracts) {
  const out = new Set();
  for (const it of asArray(contracts?.files)) {
    if (typeof it === 'string' && it) out.add(it.replace(/\\/g, '/'));
  }
  for (const kind of ['data_models', 'interfaces', 'components']) {
    for (const it of asArray(contracts?.[kind])) {
      const f = it && typeof it === 'object' ? it.file : null;
      if (f) out.add(String(f).replace(/\\/g, '/'));
    }
  }
  return [...out];
}

/** 验收编号的形态：唯一定义在章节合同 `id_shapes.acceptance`。 */
const STORY_CONTRACT = new URL('../../skills/story/contracts/story-chapters.json', import.meta.url);
/** \u7AE0\u8282\u5408\u540C\u5168\u6587\uFF1A\u7F16\u53F7\u5F62\u6001\u4E0E\u6765\u6E90\u767B\u8BB0\u90FD\u4ECE\u5B83\u53D6\u3002 */
const storyContract = () => JSON.parse(fs.readFileSync(STORY_CONTRACT, 'utf-8').replace(/^\uFEFF/, ''));

const idShape = kind => new RegExp(`\\b(?:${storyContract().id_shapes[kind].join('|')})\\b`, 'g');
export const acceptanceIdRe = () => idShape('acceptance');
/** 验收编号全集：acceptance 顶层各列表条目的 `id`，不认前缀。 */
export const acceptanceIds = (acceptance) => new Set(Object.values(acceptance ?? {}).filter(Array.isArray).flat()
  .map(c => c?.id).filter(Boolean).map(String));

/** 验收里能桥接规约的集合：spec 核承接、UT/testing 按承接分派，读的是同一组。 */
const ACCEPTANCE_SECTIONS = ['criteria', 'boundaries'];

/**
 * 规约条目 → 承接它的**全部**验收条目 —— 各阶段桥接前的唯一入口。
 *
 * 验收条目的 `knowledge_refs: [<知识文件>#<编号>, …]` 列它承接的规约条目；一条规约常有多个验收条目
 * （正常路径、边界、异常恢复），下游逐条覆盖，所以按条目收全部，不按单条覆盖。没写 `knowledge_refs` 的是普通业务验收。
 * 校验与分组同一次遍历做完；只读解析结果，不改输入对象，不落盘。
 *
 * @param {object|null} acceptance phaseArtifacts 给出的 acceptance（原生组装的那一份）
 * @param {string[]} [sections] 桥接所在的集合名，默认 `ACCEPTANCE_SECTIONS`
 * @returns {{byRef: Map<string, object[]>, problems: string[]}}
 *   `knowledge_refs` 不是非空的条目引用列表，或还写着旧的 `knowledge_rule` / `knowledge_decision_id`，报明集合与条目。
 *   消费者先处理 `problems` 再查 `byRef`，不能过滤非法行后以「剩余为空」放行。
 */
export function knowledgeCriteria(acceptance, sections = ACCEPTANCE_SECTIONS) {
  const problems = [];
  const byRef = new Map();
  // 集合不是列表、条目不是映射由原生规格读取报（feature_spec_shape），交到这里的已经是规范化后的条目
  for (const section of sections) {
    (Array.isArray(acceptance?.[section]) ? acceptance[section] : []).forEach((row) => {
      if (!row || typeof row !== 'object') return;
      const at = `acceptance.yaml 的 ${section}「${String(row.id ?? '（没写 id）')}」`;
      if ('knowledge_rule' in row || 'knowledge_decision_id' in row) {
        problems.push(`${at}：写的是 knowledge_rule / knowledge_decision_id——验收按 knowledge_refs 列它承接的规约条目（<知识文件>#<编号>），形状见 spec 作者页`);
        return;
      }
      if (!('knowledge_refs' in row)) return;
      const refs = row.knowledge_refs;
      if (!Array.isArray(refs) || !refs.length || refs.some(r => typeof r !== 'string' || !r.trim())) {
        problems.push(`${at}：knowledge_refs 不是条目引用列表——写成 [<知识文件>#<编号>, …]，下游按条目分派场景`);
        return;
      }
      for (const ref of new Set(refs.map(r => r.trim()))) byRef.set(ref, [...(byRef.get(ref) ?? []), row]);
    });
  }
  return { byRef, problems };
}
