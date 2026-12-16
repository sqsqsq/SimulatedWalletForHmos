#!/usr/bin/env node
/**
 * 当前动作的知识任务：动笔或审查之前，把这一次要用的知识原文、已成立的判断与义务、完成条件和缺口一次交给模型。
 *
 *   node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs --project-root <根> --action <动作> --audience author|reviewer
 *        （--blueprint <蓝图 id> | --feature <原生 Feature id> [--requirement-file <文件> | --requirement <原文>]）
 *
 * 蓝图动作：discovery（蓝图可以还不存在）/ design / questioning（要有可读的草稿）。
 * Feature 动作：spec / plan / coding / review / ut / testing，按本阶段已有的原生输入取，不要求后继契约已经形成。
 * 执行范围未冻结时输出是预览：本阶段输入还没确定，不作为动笔依据。需求正文只在无 run 的 spec 恢复不出来源时给。
 *
 * 输出只读：作者与审查者任务、预览、蓝图动作及只读义务卡查询均不写入任何状态或使用记录（stage 计时由真实工作入口/闭环记入）。
 * 退出 0 输出完整任务；1 为坏身份、坏知识登记或所需来源缺失（stdout 不给半份，stderr 写对象、缺口、责任）；
 * 2 为参数或依赖错误。空清单合法，明示零项。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { activation, blueprintKnowledge, entryOf, featureKnowledge, knowledgeContext, knowledgeSource, rolesOf, unitContext,
  unitDuties } from './knowledge-application.mjs';
import { inspectScopeCandidate, loadNative, readBlueprint, readFeature, readSourceFiles, resolveFeatureArtifact } from './framework-access.mjs';
import { activeKnowledge, HALVES, knowledgeRegistrations, selfCheck } from './knowledge.mjs';
import { obligationsFromContracts, patternRolesFromContracts, verifyChoices } from './obligations.mjs';
import { designStatPoints, formatAcceptanceEntries, statDelivery } from './stat-points.mjs';
import { baseRoot, extensionRoot, featureRoot, relDisplay } from './paths.mjs';
import { canonicalStoryBytes } from '../../skills/story/scripts/core/figures.mjs';
import { basisDriftProblems, requiredAnswers, resolveAdoptedMaterials, resolveCuUxImages } from '../../skills/story/scripts/core/materials.mjs';
import { checkDeliverV1 } from '../../skills/story/scripts/core/publish.mjs';
import { loadStateForFeature, requirementContext, resolveProjectPaths } from '../../skills/story/scripts/core/next-driver.mjs';

const BLUEPRINT_ACTIONS = ['discovery', 'design', 'questioning'];
const FEATURE_ACTIONS = ['spec', 'plan', 'coding', 'review', 'ut', 'testing'];
const AUDIENCES = ['author', 'reviewer'];
/** 蓝图的设计动作：判断全局适用性，正文全部送。 */
const DESIGN_SIDE = new Set(['discovery', 'design', 'questioning']);
/** 上下篇知识送哪一篇：上篇给设计与行为验收（蓝图动作与 spec），下篇给实现侧。 */
const UPPER_HALF = new Set([...DESIGN_SIDE, 'spec']);

class TaskError extends Error {}
const stop = (object, gap, owner) => { throw new TaskError(`对象：${object}\n缺口：${gap}\n责任：${owner}`); };

/**
 * 这一登记在本动作送不送。Feature 阶段按 manifest 的受众语义：字符串登记给全部 Feature 阶段，对象登记给
 * `global` 或列出的阶段；蓝图的设计动作要看全局，登记的都送，相关与否由模型按「何时读」判断。
 */
const reaches = (registration, action) => !FEATURE_ACTIONS.includes(action) || registration.audience === null
  || registration.audience === 'global' || (Array.isArray(registration.audience) && registration.audience.includes(action));

/** 激活知识：读不出按知识维护者的缺口报。 */
function loadKnowledge(root) {
  try {
    return activeKnowledge(root);
  } catch (e) {
    return stop('扩展 manifest 的知识激活清单', e.message, '目标工程的知识维护者（按 devops/base/skills/story/reference/knowledge/protocol.md 修正登记或文件）');
  }
}

/**
 * 蓝图 `design` 动作需要展开全文的知识文件：当蓝图已有有效的 discovery 知识判断且 knowledge_context 在场时，
 * 只展开新增/变更、未判规约域、适用/待定/选中、已被事实引用或存在判断缺口的知识正文，其余整域不适用或已拒绝项留在索引按需回查；
 * 蓝图尚未建立、尚无判断或尚无有效输入身份时返回 null（全量展开供起步判断）。
 * `discovery` 与首次 `questioning` 始终返回 null（按 Q3 选 A 保留全部适用原文）。
 */
function designRelatedFiles(root, bp, checked, knowledge) {
  if (!bp || !checked || (!checked.rows.length && !checked.facts.length)) return null;
  const declared = bp.blueprint?.discovery?.inputs?.knowledge_context;
  if (!declared || !Array.isArray(declared.entries)) return null;
  const active = activation(root, knowledge);
  const was = new Map(declared.entries.map(e => [e.source_ref, e.sha256]));
  const files = new Set();
  for (const [ref, s] of active) {
    if (!was.has(ref) || was.get(ref) !== s.sha256) files.add(s.file);
  }
  const judgedConstraintFiles = new Set(checked.rows.filter(r => r.kind === 'constraints').map(r => r.file));
  for (const c of knowledge.constraints) {
    if (!judgedConstraintFiles.has(c.file)) files.add(c.file);
  }
  for (const r of checked.rows) {
    if (['applied', 'pending', 'selected'].includes(r.outcome)) files.add(r.file);
  }
  for (const f of checked.facts) {
    const src = knowledgeSource(active, f.provenance?.source_ref);
    if (src) files.add(src.file);
  }
  if (checked.problems.length) {
    const joined = checked.problems.join('\n');
    for (const [ref, s] of active) {
      if (joined.includes(s.file) || joined.includes(ref)) files.add(s.file);
    }
  }
  return files;
}

/**
 * Feature 本动作直接送正文的知识文件（扩展根相对路径）：本单位承担或判过的规约与模式、本单位设计引用的事实、
 * 需求级的评审动作与归属未定的判断，以及本阶段契约与验收实际引用的知识。蓝图动作由 `designRelatedFiles` 按动作定。
 * 平铺维护 Feature 没有承接范围，送它判过的全部；它还一条判断都没有时由作者起步判断，同样返回 null。
 */
function relatedFiles(root, action, judged, spec, kind, knowledge = null, preview = false) {
  if (DESIGN_SIDE.has(action)) return null;
  if (kind !== 'cu' && judged && !judged.rows.length && !judged.facts.length) return null;
  const files = new Set();
  if (!judged) return files;
  const active = activation(root, knowledge);
  const add = ref => { const source = ref ? knowledgeSource(active, ref) : null; if (source) files.add(source.file); };
  const context = unitContext(judged);
  for (const d of context.mine) files.add(d.file);
  for (const d of context.common) {
    if (d.outcome === 'pending' || (d.kind === 'constraints' && d.outcome === 'applied' && d.reviewAction)) files.add(d.file);
  }
  for (const f of context.facts) add(f.provenance?.source_ref);
  for (const m of obligationsFromContracts(spec?.contracts ?? null)) add(m.sourceRef);
  for (const r of patternRolesFromContracts(spec?.contracts ?? null)) add(r.patternRef);
  for (const c of [...(spec?.acceptance?.criteria ?? []), ...(spec?.acceptance?.boundaries ?? [])]) {
    for (const ref of Array.isArray(c?.knowledge_refs) ? c.knowledge_refs : []) add(ref);
  }
  if (kind === 'cu' && knowledge) {
    const needHalves = designStatPoints(judged).details.length > 0;
    for (const k of knowledge.facts) if (k.form === 'facets' || (needHalves && k.form === 'halves')) files.add(k.file);
  }
  return files;
}

/** 一份知识送给本动作的正文：规约与分面事实整份；上下篇送文件前言与本动作的那一篇。`part` 是全文或那一篇。 */
function bodyFor(k, body, action) {
  if (k.form !== 'halves' || !k.halves) return { text: body, note: '全文', part: '全文' };
  const half = UPPER_HALF.has(action) ? HALVES[0] : HALVES[1];
  const head = body.search(new RegExp(`^#\\s+${HALVES[0]}\\s*·`, 'm'));
  const preface = head > 0 ? body.slice(0, head).trim() : '';
  return { text: [preface, k.halves[half].trim()].filter(Boolean).join('\n\n'), note: `前言与${half}（另一篇按位置读原文）`, part: half };
}

/**
 * 第 4 块：全局知识索引（激活清单的每份一行，不按受众筛）加本动作直接送的正文。正文先按登记的受众取本动作可达的，
 * `related` 为 null 时这些都送，否则只送其中的文件；相关文件被受众挡在本动作之外时报登记与消费者冲突，不静默少送。
 * `starter` 为真表示 Feature 还没有知识判断，正文供作者起步判断。
 * `documents` 是送了正文的每份知识（工程相对路径与全文 / 上篇 / 下篇），与正文同一循环得出。
 */
function knowledgeBlock(root, action, knowledge, related, starter = false, cuCompact = false, cuLocateOnly = false) {
  const byFile = new Map([...knowledge.facts, ...knowledge.constraints, ...knowledge.patterns].map(k => [k.file, k]));
  const all = knowledgeRegistrations(root);
  const ordered = all.map(r => ({ ...byFile.get(r.file), registration: r })).filter(k => k.file);
  const rows = ['## 4. 激活知识：索引与本动作的原文', ''];
  const protocol = path.join(baseRoot(root), 'skills', 'story', 'reference', 'knowledge', 'protocol.md');
  const gaps = [...(related ?? [])].filter(f => !all.some(r => r.file === f && reaches(r, action)))
    .map(f => `知识 \`${f}\` 是本单位判断或契约实际引用的，登记的受众里却没有 ${action}：登记与消费者冲突，交知识维护者修正激活清单`);
  if (!ordered.length) {
    return { rows: [...rows, `激活清单为空：这个工程还没有登记知识（零项）。知识怎么写、怎么登记见 \`${relDisplay(root, protocol)}\`。`], gaps, documents: [] };
  }
  const sent = ordered.filter(k => reaches(k.registration, action) && (related === null || related.has(k.file)));
  const indexed = cuCompact && related !== null ? ordered.filter(k => related.has(k.file)) : ordered;
  const where = k => relDisplay(root, path.join(extensionRoot(root), ...k.file.split('/')));
  const bizManifestRel = relDisplay(root, path.join(path.dirname(baseRoot(root)), 'knowledge', 'manifest.yaml'));
  if (cuCompact && related !== null) {
    rows.push(`本单位相关知识 ${indexed.length} / ${ordered.length} 份（受众含 ${action} 的 ${sent.length} 份${cuLocateOnly ? '先看本 CU 决定、已选义务及影响当前决策的约束原文与有效出处（按下方位置必须打开读）' : '正文在下'}）；其余激活知识总入口见 \`${bizManifestRel}\`，遇争议或追溯时按需查（形态见 \`${relDisplay(root, protocol)}\`）。`, '');
  } else {
  rows.push(`激活 ${ordered.length} 份，按激活顺序；各列与形态怎么读见 \`${relDisplay(root, protocol)}\`。`
    + (starter ? `本 Feature 还没有知识判断：受众里有 ${action} 的 ${sent.length} 份正文都在下面，相关与否、适用与否由你判断，写进契约的 knowledge_facts。`
      : related === null ? `本动作判断全局适用性，受众里有 ${action} 的 ${sent.length} 份正文都在下面。`
        : `与本动作直接相关的 ${sent.length} 份正文在下面；其余按「何时读」判断，需要时按位置读原文。`), '');
  }
  for (const k of indexed) {
    rows.push(`- \`${where(k)}\` · ${k.name ?? k.id}（${k.kind ?? k.file.split('/')[1] ?? ''}，${k.form}）· 单元：${k.units.join('、')}`
      + ` · 何时读：${String(k.appliesWhen ?? '').trim().split(/\s*\n\s*/).join(' ')}`
      + (k.registration.audience === null ? ''
        : ` · 登记：受众 ${JSON.stringify(k.registration.audience)}${k.registration.summary ? `，摘要「${k.registration.summary}」` : ''}`)
      + (sent.includes(k) ? (cuLocateOnly ? '　（定位在下，影响当前决策时必须打开读原件）' : '　（正文在下）') : ''));
  }
  rows.push('');
  if (related !== null && !sent.length && !gaps.length) {
    rows.push(DESIGN_SIDE.has(action)
      ? '已有有效的 discovery 知识判断且当前无新增、变更、争议或待落实项：正文按索引位置按需回查。'
      : `本施工单位没有承接或判过的知识，契约与验收也没有引用知识：正文不送；其余激活知识见 \`${bizManifestRel}\`，发现设计漏判交设计负责方。`, '');
  }
  const documents = [];
  for (const k of sent) {
    const file = path.join(extensionRoot(root), ...k.file.split('/'));
    const body = fs.readFileSync(file, 'utf8').replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, '').trim();
    const { text, note, part } = bodyFor(k, body, action);
    documents.push({ path: where(k), part });
    const digest = crypto.createHash('sha256').update(text, 'utf8').digest('hex').slice(0, 12);
    rows.push(`### ${k.name ?? k.id}（${k.file.split('/')[1] ?? ''}，${k.form}）`, '',
      `- 位置：\`${where(k)}\`（适用性事实的 provenance.source_ref；规约条目引用写 \`<位置>#<编号>\`）`,
      `- 单元：${k.units.join('、')}`, `- 何时读：${k.appliesWhen}`,
      ...(cuLocateOnly
        ? [`- 下面是：${note}（按位置与小节直接打开原件读，不在此重复整篇正文；有效内容摘要 sha256:${digest}）`, '']
        : [`- 下面是：${note}`, '', '````markdown', text, '````', '']));
  }
  return { rows, gaps, documents };
}

const factLine = f => `- 事实 \`${f.fact_id}\`（${f.provenance?.source_ref}）：${JSON.stringify(f.value)}`;
/** 一条规约或模式判断：哪份知识的哪一条、判定、理由与落点。 */
const judgedLine = d => `- \`${d.source_ref}\`（${d.kind === 'patterns' ? '模式' : d.domain ? '整域' : d.unit}，事实 ${d.fact_id}）`
  + ` → ${d.outcome}：${d.rationale ?? ''}${d.target_refs.length ? `；落在 ${d.target_refs.join('、')}` : ''}`
  + `${d.roles?.length ? `；角色 ${d.roles.map(r => `${r.role} → ${r.target_ref}`).join('、')}` : ''}`;

/** 蓝图里与知识相关的判断与事实：按知识应用的读法列出，判断归模型。 */
function judgedOf(checked) {
  return [...checked.rows.map(judgedLine), ...checked.facts.map(factLine)];
}

/** 将同一知识文件、同理由的不适用/拒绝条目合并为一行，避免逐条重复铺陈无关排除项。 */
function compactBasisLines(basis) {
  const groups = [];
  const index = new Map();
  for (const d of basis) {
    const key = `${d.ref}\0${d.fact_id}\0${d.outcome}\0${d.rationale ?? ''}`;
    if (!d.domain && d.unit && index.has(key)) {
      index.get(key).units.push(d.unit);
    } else {
      const entry = { row: d, units: d.unit ? [d.unit] : [] };
      groups.push(entry);
      if (!d.domain && d.unit) index.set(key, entry);
    }
  }
  return groups.map(({ row: d, units }) => (units.length > 1
    ? `- ${units.map(u => `\`${d.ref}#${u}\``).join('、')}（事实 ${d.fact_id}） → ${d.outcome}：${d.rationale ?? ''}`
    : judgedLine(d)));
}

/**
 * 施工单位第 2 块：spec / plan 给出本单位相关判断、同因合并后的需求级公共依据与本单位引用的事实；
 * coding / review / ut / testing 保留本单位义务、本单位待定项与待核缺口，退出无关排除清单重复铺陈。
 */
function unitLines(judged, action) {
  const context = unitContext(judged);
  const { applied, selected } = unitDuties(judged);
  const own = context.mine.filter(d => !applied.includes(d) && !selected.includes(d));
  const ownPending = own.filter(d => d.outcome === 'pending');
  const ownOther = own.filter(d => d.outcome !== 'pending');
  const reviews = context.common.filter(d => d.kind === 'constraints' && d.outcome === 'applied' && d.reviewAction);
  const basis = context.common.filter(d => ['not_applicable', 'rejected'].includes(d.outcome));
  const other = context.common.filter(d => d.outcome !== 'pending' && !reviews.includes(d) && !basis.includes(d));
  const unowned = context.common.filter(d => d.outcome === 'pending');
  const designPhase = ['spec', 'plan'].includes(action);
  const lines = [
    ...(ownPending.length ? ['本单位待定知识项（尚未闭合，不作已生效义务或豁免，按待决依据与负责方处理）：', ...ownPending.map(judgedLine)] : []),
    ...(designPhase && ownOther.length ? ['本单位相关、不产生义务的判断（宿主扩展章引用其理由，不重判）：', ...ownOther.map(judgedLine)] : []),
    ...(reviews.length ? ['需求级评审动作（适用，指向原生决定或需求级对象，由评审承接执行；不产生代码 must 或验收条目，'
      + '本阶段核它要的评审材料与执行是否齐备）：', ...reviews.map(judgedLine)] : []),
    ...(designPhase && basis.length
      ? ['需求级公共依据（不适用或拒绝，没有落点，不产生本单位义务）：', ...compactBasisLines(basis)]
      : (!designPhase && basis.length
        ? [`其余 ${basis.length} 项已判不适用或拒绝的知识留在蓝图适用性事实，本阶段沿用已定决定、不重判。`] : [])),
    ...(other.length ? ['需求级判断（没有落点，按各行的判定读）：', ...other.map(judgedLine)] : []),
    ...(unowned.length ? ['归属待核的公共知识缺口（待定，只登记了原生决定或缺口，还没定由哪个设计对象承担）：核它是否落在本单位；'
      + '落在本单位的按决定此刻的效力处理，未决的照原生决定或缺口的负责方等待或回报，不当作已生效的义务，也不当作豁免：',
    ...unowned.map(judgedLine)] : []),
    ...context.facts.map(factLine),
    ...(context.located.length ? [`需求里另有知识事实，与本单位的关联未明，只给定位：${context.located
      .map(f => `\`${f.fact_id}\`（${f.subject ?? ''}）`).join('、')}`] : []),
  ];
  return { lines, gaps: [] };
}

/**
 * 候选这一版实际采用的来源：每条声明（原引用、片段与声明摘要）按原生规则核过原字节，声明落在需求材料版本里的，
 * 再按版本展开成完整的采用文件（原件、阅读正文、图、人工答复，摘要取材料索引）。任一份读不到、摘要不符或版本没登记，
 * 不交半份任务。
 */
/**
 * 人答原件：独立必读，蓝图还没建立时设计作者也取得；导出落后于流程记录时不交任务，不拿旧导出顶替。
 * 需求目录里还没有流程契约（不是 Story 需求）时为空。
 */
function answerRows(root, id) {
  const dir = featureRoot(root, id);
  const stLoad = loadStateForFeature({
    ...resolveProjectPaths(root, id),
    statePath: path.join(dir, 'AR', 'story-src', 'state.json'),
    legacyFlowPath: path.join(dir, 'AR', 'story-src', 'story-flow.json'),
    stateRel: relDisplay(root, path.join(dir, 'AR', 'story-src', 'state.json')),
    legacyFlowRel: relDisplay(root, path.join(dir, 'AR', 'story-src', 'story-flow.json')),
  });
  if (stLoad.ok && !stLoad.exists) return [];
  const answers = requiredAnswers(requirementContext(root, dir));
  if (answers.problems.length) {
    stop(`需求 ${id} 的人答原件`, answers.problems.join('；'), '需求负责方按提示重试派生，答复本身不用重答');
  }
  const read = readSourceFiles(root, answers.files);
  if (read.problems.length) stop(`需求 ${id} 的人答原件`, read.problems.join('；'), '需求负责方恢复人答导出');
  return answers.files.length
    ? ['人答原件（必读，不取决于需求条目或设计引用有没有写它；按时间陈列当时的问法与原话，现在按哪一句由你据来源、权限与当前蓝图判）：',
      ...answers.files.map(f => `- \`${f.path}\`（${f.role}），${f.sha256}`)]
    : [];
}

/**
 * 候选这一版实际依据的来源（读取结果的 `source_index`）：需求条目的声明按原生规则核原字节，设计依据（事实、设计对象、合同的 provenance）
 * 命中本需求登记文件的按版本展开成完整的采用文件；契约段引的权威文件由原生逐段核过，整份交读；冲突一方单列供核；人答原件独立必读。
 * 任一份读不到、摘要不符、引用不是登记文件或契约权威不完整，不交半份任务。
 */
function sourceIndex(root, id, bp) {
  const declared = bp.source_index;
  const read = readSourceFiles(root, [...declared.sources, ...declared.projectFiles]);
  const packs = declared.requirements.map(r => ({ ...r, ...readSourceFiles(root, [...r.files, ...r.conflictFiles]) }));
  const problems = [...declared.problems, ...read.problems, ...packs.flatMap(p => p.problems.map(x => `需求 ${p.requirement}：${x}`))];
  if (problems.length) {
    stop(`蓝图 ${id} 候选采用的来源`, problems.join('；'),
      '材料版本坏了由需求负责方恢复原件；设计记录、工程文件或引用变了由设计负责方按原生修订同步');
  }
  return [`候选声明 ${declared.sources.length} 条需求条目，原字节都与声明摘要一致：`,
    ...declared.sources.map(s => `- \`${s.item_id}\`（${s.kind}，${s.provenance?.evidence_strength ?? '未声明证据强度'}）：\`${s.path}\`，${s.sha256}`),
    ...(declared.support.length ? [`设计依据引用 ${declared.support.length} 处：`,
      ...declared.support.map(s => `- ${s.where}：\`${s.path}\``)] : []),
    ...(declared.projectFiles.length ? ['设计依据与冲突依据引用的工程文件与设计记录，逐份读：',
      ...declared.projectFiles.map(f => `- \`${f.path}\`（${f.role === 'design_file' ? '设计记录，' : ''}${f.use === 'conflict' ? '冲突依据' : '支撑依据'}，${f.where}），${f.sha256}`)] : []),
    ...(declared.authorityFiles.length ? ['契约段引用的权威文件（接口转写或映射；指针与内容由原生逐段核对），逐份读：',
      ...declared.authorityFiles.map(f => `- \`${f.path}\`，${f.sha256}，被 ${f.refs.length} 处引用（${f.refs.slice(0, 3).map(r => r.where).join('、')}${f.refs.length > 3 ? ' 等' : ''}）`)] : []),
    ...packs.flatMap(p => [`需求 \`${p.requirement}\` 采用的材料版本 ${p.versions.join('、') || '（没有）'}，共 ${p.files.length} 份，逐份读：`,
      ...p.files.map(f => `- \`${f.path}\`（${f.role}），${f.sha256}`),
      ...(p.conflictFiles.length ? ['冲突依据（蓝图登记的冲突一方，没被采用，核取舍）：', ...p.conflictFiles.map(f => `- \`${f.path}\`（${f.role}），${f.sha256}`)] : [])]),
    ...answerRows(root, id)];
}

function blueprintTask(root, id, action, knowledge) {
  let bp = readBlueprint(root, id, 'draft');
  const gaps = [];
  if (bp.status === 'missing') {
    if (action === 'questioning') stop(`蓝图 ${id}`, '还没有可读的蓝图草稿，质询无从进行', '设计作者先写出蓝图草稿');
    gaps.push(`蓝图 ${id} 还不存在：设计作者按原生 component-design 流程建立。`);
    bp = null;
  } else if (bp.status !== 'ok') {
    stop(`蓝图 ${id}`, bp.issues.map(i => `${i.code} ${i.message}`).join('；'), '设计作者按原生报错修正蓝图或身份');
  }
  const object = bp ? `蓝图 \`${id}\`（\`${bp.canonical_path}\`，revision ${bp.blueprint_ref.revision}，${bp.admitted ? '已准入' : '草稿，未准入'}）`
    : `蓝图 \`${id}\`（尚未建立）`;
  if (bp?.issues?.length) gaps.push(`蓝图原生校验有 ${bp.issues.length} 项：${bp.issues.slice(0, 5).map(i => i.id ?? i.code).join('、')}——设计作者处理。`);
  const sources = bp ? sourceIndex(root, id, bp)
    : ['蓝图尚未建立，还没有候选采用的来源：需求的当前阅读稿（`RR/prd.md`、`SR/design.md` 等）与登记的材料版本见材料索引 `AR/story-src/materials.json`，从那里起手。', ...answerRows(root, id)];
  const checked = bp ? blueprintKnowledge(root, bp.blueprint) : null;
  const decided = checked ? judgedOf(checked) : [];
  if (checked) gaps.push(...checked.problems.map(p => `${p}——设计作者处理。`));
  const duties = ['设计阶段还没有施工契约；知识的适用性写成蓝图的原生事实，适用规约的义务与模式角色写在承担它的设计对象上，'
    + '施工义务在施工单位的契约中承接。'];
  if (action !== 'questioning') {
    duties.push('先核实际采用原件及最新有效人答，再查工程已声明依赖与真实入口，按「触发 → 实体／参数 → 负责方 → 中间态与副作用 → 本端展示/禁止动作 → 恢复与终结凭据 → 共同验收」落实决定；区分正常受限、明确失败、已产生部分副作用与结果未知，外部执行不免除本端展示与禁止重复动作；现态不能证明在途写已结束，同键重试须请求、主体、对象、参数与幂等合同同时成立。指标仅源于 PRD/SR/SE 或有权裁决，埋点明细先写所数对象、分子/分母、窗口、排除、终态权威、去重/跨日归属与取数责任，再用可解析的蓝图设计对象地址承担归属。');
  }
  if (action === 'design') {
    duties.push('适用条目要求的可观察行为、统计指标与资源义务，在质询之前写成承担它的设计对象上的验收（knowledge_refs 与 must 列同一条目）、'
      + 'must 与真实的事件明细；共享义务可以在共同承担的契约或节点上写一次验收，由实际引用它的施工单位取得，依赖闭包不等于施工责任；'
      + '验收要覆盖这项义务的全部实际承担者、能观察和判断；零 CU 的业务送审同样以这份共同验收为准，Story 不临时补技术设计。');
  }
  if (action !== 'questioning') {
    duties.push('这一轮的知识输入身份，原样写进蓝图 `discovery.inputs.knowledge_context`（知识换了重取本任务、按新的一份替换）：', '',
      '```json', JSON.stringify(knowledgeContext(root), null, 2), '```');
  }
  const dispatch = [];
  if (action === 'questioning') {
    const revRuleRel = relDisplay(root, path.join(baseRoot(root), 'hooks', 'blueprint', 'reviewer.md'));
    const currentAnswers = answerRows(root, id);
    const cliRel = `${relDisplay(root, baseRoot(root))}/skills/story/scripts/core/story-cli.mjs`;
    const candRawSha = bp.blueprint_ref?.artifact_sha256 ?? bp.artifactSha256
      ?? crypto.createHash('sha256').update(fs.readFileSync(path.join(root, ...bp.canonical_path.split('/')))).digest('hex');
    const candSha = String(candRawSha).startsWith('sha256:') ? candRawSha : `sha256:${candRawSha}`;
    duties.push(
      `蓝图独立质询唯一派单入口为 \`node ${cliRel} review --prepare --feature ${id}\`（修订轮自动沿最近已收累计真源按受影响范围复派，禁止另起第二套派单或聊天回全文）。`,
      `独立质询者按 \`${revRuleRel}\` 与原生 \`/component-design\`（\`framework/skills/reference/app-component-blueprint-workflow.md\`）审阅，写操作核对四态（明确成功 / 明确拒绝 / 部分副作用 / 结果未知与恢复责任），只写入派单指定 \`reply.md\` 并返回短回执 JSON（只含 status、report_path、sha256、blocker_count 四字段）；结果未知的恢复须核真实外部端口说明（无查询能力时不强加查询，查询或同键重送只在请求、主体、对象、参数与合同同时成立时使用）。`,
    );
    dispatch.push(
      `当前被评对象：revision ${bp.blueprint_ref.revision}，候选摘要 \`${candSha}\`，同版投影 \`${bp.projection?.path ?? 'component-blueprint.review.md'}\`（${bp.projection?.status ?? 'missing'}）。唯一派单命令：\`node ${cliRel} review --prepare --feature ${id} --json\`；读规程 \`${revRuleRel}\`（修订轮默认按受影响 scopes 复用前轮累计真源，参考上轮回复）。`,
      currentAnswers.length
        ? `本轮有效人答绑定（质询必核，不可用旧版代判）：${currentAnswers.slice(1).join('；')}`
        : '本轮有效人答绑定：无（当前尚无导出人答）。',
    );
    if (bp.projection?.status !== 'valid') {
      gaps.push(`人读稿 \`${bp.projection?.path ?? 'component-blueprint.review.md'}\` ${bp.projection?.status === 'missing' ? '还没生成' : '与当前 revision 对不上'}：`
        + '质询先读人读稿——设计负责方先跑原生 `check:component-blueprint --write-review --json` 渲染，再重取本任务或直接运行 `story-cli review --prepare` 派审。');
    }
  }
  return {
    object,
    sources,
    facts: decided.length ? decided : [bp ? '蓝图里还没有知识的适用性事实。' : '蓝图尚未建立，没有已成立的判断。'],
    duties,
    dispatch,
    gaps,
    related: action === 'design' ? designRelatedFiles(root, bp, checked, knowledge) : null,
    page: `hooks/blueprint/${action === 'questioning' ? 'reviewer' : 'author'}.md`,
  };
}

/**
 * 本施工单位要履行的知识判断：承接的适用规约（带要求、落点与这条允许的 verify）与选中模式在本单位的角色，
 * 先于知识原文交给作者。判断不在这里重做，原文按条目在第 4 块。
 */
function carriedDuties(judged, action, knowledge) {
  const { applied, selected } = unitDuties(judged);
  const out = [`本施工单位承接 ${applied.length} 条适用规约条目、${selected.length} 个选中模式（位置见第 4 块）：`];
  for (const d of applied) {
    const entry = entryOf(knowledge, d);
    const { executor, allowed } = verifyChoices(entry);
    const quote = entry?.constraint ? `；规约原句：${String(entry.constraint).replace(/\s+/g, ' ').trim()}` : '';
    out.push(`- \`${d.source_ref}\`（事实 ${d.fact_id}）：${d.rationale ?? ''}${quote}；落在 ${d.target_refs.join('、')}`
      + (action === 'plan' ? `；承担它的实体写 must（source_ref 照抄这条），verify 取 ${allowed.join(' / ')}${executor ? `（规约声明要「${executor}」证据）` : ''}`
        + '；验收指标按原生选中的共同验收核本单位承接的条目，不另造、不反向覆盖蓝图共同真源' : '')
      + (action === 'spec' ? (judged.scope
        ? '；蓝图承担对象带的验收复用它（knowledge_refs 列这条），只做有据的局部细化；共同取舍要变交设计负责方；全蓝图别处出现同 ref 的验收不能代替本单位这条的承接，蓝图没有验收投影时由你写'
        : '；验收写出它要求的可观察行为与验证责任，knowledge_refs 列这条') : ''));
  }
  for (const d of selected) {
    out.push(`- 模式 \`${d.ref}\`（事实 ${d.fact_id}）：本单位承担的角色 ${rolesOf(d, judged.scope).map(r => `${r.role} → ${r.target_ref}`).join('、') || '（无）'}`
      + (action === 'plan' ? '；承担角色的实体写 pattern_roles（pattern_ref 照抄这个模式）' : ''));
  }
  return { duties: applied.length || selected.length ? out : ['本施工单位没有承接的适用规约与选中模式。'], gaps: judged.problems };
}

//: 独立 spec / plan 入口要物化的本阶段投影：阶段 → 本地文件与原生规格里的那一份
const STAGE_OUTPUT = { spec: ['acceptance.yaml', 'acceptance'], plan: ['contracts.yaml', 'contracts'] };

/**
 * 施工单位独立进入 spec / plan、范围还没冻结、本阶段所需的原生输入投影还没物化到本地时：冻结之前先用原生
 * `prepare-blueprint-design --phase <阶段>` 物化所需输入；冻结锁定本次输入身份（不再重冻），
 * 已冻结的 Plan 阶段在尚未产出本阶段契约时，仍可沿同一命令从绑定设计物化本阶段产物。
 */
function stagePreparation(root, f, feature, action) {
  const [file, part] = STAGE_OUTPUT[action] ?? [];
  if (f.identity.kind !== 'cu' || !file || f.scope !== 'not_frozen' || process.env.MAISON_GOAL_RUN_ID?.trim()) return null;
  const missing = f.spec?.[part] ? [] : [file];
  if (action === 'plan') {
    const n = loadNative(root);
    const p = n.module('scripts/utils/blueprint-skill-projection.ts').deriveBlueprintSkillInput(n.root, feature, n.frameworkRoot, 'contracts', 'pure');
    if (p?.state === 'invalid') return { blocked: `蓝图设计权威无效或缺失（${p.detail || 'invalid'}）——停止在准备与冻结之前，不要执行 prepare-blueprint-design 或冻结范围，保留已有产物与原请求，交设计负责方（component-design）补齐权威后再继续。` };
    if (!f.spec?.useCases && p?.state === 'resolved' && p?.artifacts?.['use-cases@1']) missing.push('use-cases.yaml');
  }
  return missing.length ? `冻结之前先物化本阶段的投影 ${missing.join('、')}：在 \`framework/harness\` 下跑`
    + ` \`npx ts-node scripts/prepare-blueprint-design.ts --feature ${feature} --phase ${action} --project-root <工程根>\`（只写本阶段所需投影，不覆盖已有合法产物）；` : null;
}

/**
 * 关联 Story 里与本施工单位相关的已定表达：写作设计里某一处的依据有原生地址落在本单位的设计责任内，
 * 就照录 Story 里那一处（标题之下的正文，含同节的图与表）与它的身份（需求、文件、章节名与内容摘要）。
 * 作者复用与审查核承诺用这同一份；身份不含行号，无关段落插入不改变它。
 *
 * 关联 Story 仅看原生 `f.requirement_path` 是否显式绑定已登记 Story，绝不按共享蓝图目录回捞 AR/story.md。
 */
const normPathKey = (p) => (process.platform === 'win32' ? path.resolve(p).toLowerCase() : path.resolve(p));
const sameProjectPath = (root, a, b) => Boolean(a && b && normPathKey(path.resolve(root, a)) === normPathKey(path.resolve(root, b)));

function storyRefFromAbsPath(absRoot, featuresDir, absFile) {
  if (!absFile || path.basename(absFile) !== 'story.md' || path.basename(path.dirname(absFile)) !== 'AR') return null;
  const sDir = path.dirname(path.dirname(absFile));
  const sId = path.relative(path.join(absRoot, ...featuresDir.split('/')), sDir).replace(/\\/g, '/');
  return sId && !sId.startsWith('..') ? { dir: sDir, id: sId, rel: relDisplay(absRoot, absFile) } : null;
}

/** 解析原生 `requirement_path` 的真实绑定：显式 Story（AR/story.md 或含 story_binding: registered 的请求卡）或无 Story 来源。 */
function inspectRequirementBinding(absRoot, featuresDir, reqRel) {
  if (!reqRel) return null;
  const normRel = String(reqRel).replace(/\\/g, '/');
  const reqAbs = path.resolve(absRoot, normRel);
  const direct = storyRefFromAbsPath(absRoot, featuresDir, reqAbs);
  if (direct) return { kind: 'story', storyId: direct.id, storyDir: direct.dir, storyRel: direct.rel, reqRel: normRel, reqAbs };
  try {
    const txt = fs.readFileSync(reqAbs, 'utf8');
    if (/^- story_binding:\s*registered\s*$/m.test(txt)) {
      const m = /^- story_path:\s*(.+)$/m.exec(txt);
      const ref = m ? storyRefFromAbsPath(absRoot, featuresDir, path.resolve(absRoot, m[1].trim())) : null;
      if (ref) return { kind: 'story', storyId: ref.id, storyDir: ref.dir, storyRel: ref.rel, reqRel: normRel, reqAbs };
    }
    if (/^- story_binding:\s*none\s*$/m.test(txt)) {
      const mOrig = /^- source_origin:\s*(.+)$/m.exec(txt);
      return { kind: 'non_story', origin: mOrig ? mOrig[1].trim() : normRel, reqRel: normRel, reqAbs };
    }
  } catch {}
  return { kind: 'non_story', origin: normRel, reqRel: normRel, reqAbs };
}

function storyExpression(root, feature, f, judged) {
  const absRoot = path.resolve(root);
  const featuresDir = loadNative(absRoot).module('config.ts').loadFrameworkConfig(absRoot).paths?.features_dir ?? 'doc/features';
  const bound = f?.requirement_path ? inspectRequirementBinding(absRoot, featuresDir, f.requirement_path) : null;
  if (!bound) {
    return { rows: ['本施工单位未通过原生 `requirement_path` 绑定到已登记 Story（不按共享蓝图目录回捞 Story 表达）。'], gaps: [] };
  }
  if (bound.kind !== 'story') {
    return { rows: [`本施工单位的输入不来自 Story（原生直接入口，\`requirement_path\` 为 \`${f.requirement_path}\`），不按共享蓝图目录回捞 Story 表达。`], gaps: [] };
  }
  const ctx = requirementContext(absRoot, bound.storyDir);
  const stRes = loadStateForFeature({ ...resolveProjectPaths(absRoot, bound.storyId), statePath: path.join(ctx.featureRoot, 'AR', 'story-src', 'state.json') });
  if (!stRes.ok) {
    const why = `${stRes.error?.path ?? 'AR/story-src/state.json'}：${stRes.error?.observed || stRes.error?.rule || '状态文件无效'}`;
    return { rows: [`- 需求 \`${bound.storyId}\` 的 Story 不可作为当前依据：${why}。`], gaps: [`关联需求 ${bound.storyId}：${why}`] };
  }
  const stateStory = stRes.state?.story;
  if (!stateStory) {
    return { rows: [`- 需求 \`${bound.storyId}\` 的 Story 不作为当前可复用的依据：Story 未登记。`], gaps: [] };
  }
  const canon = canonicalStoryBytes(ctx.featureRoot);
  const canHex = canon.bytes ? crypto.createHash('sha256').update(Buffer.from((canon.text ?? canon.bytes.toString('utf8')).replace(/^\uFEFF/, '').replace(/\r\n/g, '\n'), 'utf8')).digest('hex') : null;
  const digestDrift = canon.problems.length ? canon.problems : (canHex && stateStory.story_sha256 && canHex !== String(stateStory.story_sha256).replace(/^sha256:/, '') ? ['AR/story.md 在成文登记之后已改动'] : []);
  const stale = [...digestDrift, ...basisDriftProblems(ctx)];
  if (stale.length) {
    return { rows: [`- 需求 \`${bound.storyId}\` 的 Story 不作为当前可复用的依据，是旧表达：${stale.join('；')}。`], gaps: [] };
  }
  const storyRel = relDisplay(absRoot, ctx.storyPath);
  return {
    rows: [`- 需求 \`${bound.storyId}\` · 已登记原件 \`${storyRel}\` · 摘要 sha256:${canHex}（仅用于核对本 CU 原生绑定来源与登记一致性，禁止打开 Story 章节回捞补充内容）`],
    gaps: [],
  };
}

/** 直接按原生 `readFeature` 返回呈现当前范围持有者、实际 `phase_chain` 与 `facts.md` 归属。 */
function scopeFrontLines(f, action, { audience = 'author' } = {}) {
  const isAuthor = audience === 'author';
  if (f.scope !== 'frozen') {
    return [
      `- 当前范围持有者：未冻结（${isAuthor ? '先按预览准备再由范围负责方完成原生冻结，冻结后按原生返回定 `scope_owner` 与身份字段' : '待范围负责方冻结后核对正式身份与绑定'}）`,
      '- 实际 `phase_chain`：未冻结',
      ...(isAuthor ? ['- `facts.md` 归属：未冻结（冻结后按原生 `facts_context` 定 `established_by` 与身份字段）'] : []),
    ];
  }
  const ownerId = f.scope_owner === 'run'
    ? `\`run\`（\`run_id\`: \`${f.run_id}\`${isAuthor ? '，`facts.md` 写 `feature` + `run_id`，禁写 `frozen_scope_fingerprint`' : ''}）`
    : `\`feature\`（\`frozen_scope_fingerprint\`: \`${f.frozen_scope_fingerprint}\`${isAuthor ? '，`facts.md` 写 `feature` + `frozen_scope_fingerprint`，禁写 `run_id`' : ''}）`;
  const chainText = Array.isArray(f.phase_chain)
    ? (f.phase_chain.length ? f.phase_chain.map(p => `\`${p}\``).join(' → ') : '（空链 []）') : '（未取得）';
  const reqNote = f.requested_results?.length
    ? `；冻结请求 \`requested_results\`：${f.requested_results.map(r => `\`${r}\``).join('、')}` : '';
  if (!isAuthor) {
    return [`- 当前范围持有者：${ownerId}`, `- 实际 \`phase_chain\`：${chainText}${reqNote}`];
  }
  const fc = f.facts_context;
  let factsLine;
  if (!fc) {
    factsLine = '原生未返回 `facts_context`（缺值不得作建立者）';
  } else if (fc.has_baseline && fc.baseline_established_by) {
    factsLine = `承接已发布基线（\`established_by: ${fc.baseline_established_by}\`；保留基线并追加 \`## phase_delta: ${action}\`）`;
  } else if (fc.first_phase === action) {
    factsLine = `本阶段即原生首阶段（首次建立 \`facts.md\` 写 \`established_by: ${action}\` 与本冻结身份${fc.rebuild_reason ? `；原生提示：${fc.rebuild_reason}` : ''}）`;
  } else if (!f.phase_chain?.includes(action) && Array.isArray(f.required_outputs) && f.required_outputs.length) {
    factsLine = `原生 \`first_phase\`=${fc.first_phase ? `\`${fc.first_phase}\`` : '无（空链）'}、当前无已发布基线；本阶段（\`${action}\`）不在 \`phase_chain\` 但须交付获准产物（${f.required_outputs.map(o => `\`${o}\``).join('、')}），先独立闭环时以本冻结身份建 \`facts.md\`（\`established_by: ${action}\`）并发布证据后再转后续阶段承接；原生拒绝则原样交回`;
  } else if (fc.first_phase) {
    factsLine = `原生 \`first_phase\`=\`${fc.first_phase}\`、当前尚无已发布基线（需先由 \`${fc.first_phase}\` 或已发布前驱建立基线，不得跳过）`;
  } else {
    factsLine = '原生未返回 `first_phase` 或已发布基线（缺值不得作建立者）';
  }
  return [`- 当前范围持有者：${ownerId}`, `- 实际 \`phase_chain\`：${chainText}${reqNote}`, `- \`facts.md\` 归属：${factsLine}`];
}

/** 按原生 `inputs.acceptance` 绑定及真实可达路径呈现本阶段验收来源，不猜测物理文件或固定投影名。 */
function acceptanceBasis(root, feature, f) {
  const accSrc = f.inputs?.acceptance;
  const accVal = f.spec?.acceptance ?? (accSrc?.state === 'resolved' ? accSrc.value ?? null : null);
  const refs = accSrc?.binding?.source_refs?.length ? accSrc.binding.source_refs
    : (accSrc?.binding?.dependencies ?? []).filter(d => d.exists && d.path).map(d => relDisplay(root, d.path));
  const src = accSrc?.binding?.source;
  const sourceDesc = src ? `${src.kind}${src.artifact ? ` ${src.artifact}` : src.provider_id ? ` ${src.provider_id}` : ''}` : 'derived';
  const isArtifact = accSrc?.state === 'resolved' && src?.kind === 'artifact';
  let loc;
  if (accSrc?.state === 'resolved') {
    loc = isArtifact
      ? (refs.length ? refs.map(r => `\`${r}\``).join('、') : `\`${resolveFeatureArtifact(root, feature, 'acceptance.yaml').relPath}\``)
      : `原生 resolved acceptance（${sourceDesc}，蓝图 \`${f.identity.blueprintId}\`${refs.length ? `，真实来源 ${refs.map(r => `\`${r}\``).join('、')}` : ''}）`;
  } else if (f.scope === 'not_frozen') {
    const localAcc = resolveFeatureArtifact(root, feature, 'acceptance.yaml');
    loc = localAcc.exists ? `未决（执行范围未冻结，当前本地预览 \`${localAcc.relPath}\`）`
      : f.blueprint_path ? `未决（执行范围未冻结，蓝图 \`${f.blueprint_path}\`）`
        : '未决（执行范围未冻结，尚无本地或蓝图验收文件）';
  } else if (accSrc?.state === 'invalid') {
    loc = `未解析（${accSrc.detail ?? 'invalid'}${refs.length ? `；来源 ${refs.map(r => `\`${r}\``).join('、')}` : ''}）`;
  } else if (accVal) {
    const localAcc = resolveFeatureArtifact(root, feature, 'acceptance.yaml');
    loc = localAcc.exists ? `\`${localAcc.relPath}\`` : `\`${localAcc.canonicalRel}\``;
  } else {
    loc = `缺件（${accSrc?.state ?? 'absent'}${accSrc?.detail ? `：${accSrc.detail}` : ''}）`;
  }
  return { accSrc, accVal, refs, sourceDesc, isArtifact, loc };
}

function featureTask(root, feature, action, supplied, knowledge, audience = 'author') {
  const isAuthor = audience === 'author';
  const f = readFeature(root, feature, action, supplied);
  if (f.status !== 'ok') {
    stop(`Feature ${feature}（${action} 阶段）`, f.issues.map(i => `${i.code} ${i.message}`).join('；'),
      f.issues.some(i => i.code === 'requirement_stale') ? '需求来源在范围冻结后变了：范围负责方按原生修订路径处理，不换一份需求顶上'
        : f.issues.some(i => i.code === 'use_cases_invalid') ? '原生权威要求 use-cases.yaml 但投影缺失或无效：交设计负责方补齐并重新准备，不解释为“已复用”'
          : f.issues.some(i => i.code === 'requirement_text_needed') ? '调用方用 --requirement-file 或 --requirement 给出与范围候选同一份的原始需求正文后重取'
            : f.status === 'stale' ? '设计负责方重新准备该施工单位（蓝图已变）'
              : f.status === 'missing' ? '调用方按原生身份给出存在的 Feature'
                : '产出这份输入的阶段或设计负责方按原生报错修正');
  }
  const gaps = [];
  const kind = f.identity.kind === 'cu'
    ? `施工单位 \`${f.identity.changeUnitId}\`（蓝图 \`${f.identity.blueprintId}\` revision ${f.blueprint_ref?.revision}）` : '平铺维护 Feature';
  let facts = [];
  let judged = null;
  let sources = null;
  if (f.identity.kind === 'cu') {
    // 本命令只读一次蓝图、算一次判断：设计对象、承接义务、埋点与关联 Story 都用这一份
    judged = featureKnowledge(root, feature, f.spec?.contracts ?? null);
    if (['spec', 'plan'].includes(action) && judged?.source_index) {
      sources = sourceIndex(root, f.identity.blueprintId, { source_index: judged.source_index });
    }
    // spec / plan 在第 3 块逐条拿到本单位承接的判断；这里给本单位作用域里其余的判断、同因合并后的公共依据与本单位引用的事实，
    // 其余阶段只留本单位义务与待核缺口，不再铺陈无关排除清单
    if (judged.blueprint) {
      const own = unitLines(judged, action);
      facts = own.lines;
      gaps.push(...own.gaps);
      if (!['spec', 'plan'].includes(action)) {
        const { applied, selected } = unitDuties(judged);
        facts.unshift(...[...applied, ...selected].map(judgedLine));
      }
    } else gaps.push('蓝图读不到：设计负责方处理。');
    if (!facts.length) facts = ['本施工单位作用域里没有知识判断。'];
    facts.push(`本施工单位承担的设计对象：${f.design_refs.map(r => `${r?.target?.kind}:${r?.target?.id}`).join('、') || '（无）'}`);
    if (['spec', 'plan'].includes(action)) {
      const expression = storyExpression(root, feature, f, judged);
      facts.push('', '### 关联 Story 的已定表达', '',
        '仅当本施工单位原生 `requirement_path` 明确绑定已登记 Story 时呈现其原件路径与登记摘要以核一致性；'
        + '不按共享蓝图目录回捞 Story，也不打开 Story 章节回捞补充施工内容（与原生设计矛盾时以原生设计为准并回报）。', '', ...expression.rows);
      gaps.push(...expression.gaps.map(g => `${g}。`));
    }
  } else {
    judged = featureKnowledge(root, feature, f.spec?.contracts ?? null);
    facts = judgedOf(judged);
    if (!facts.length) facts = ['契约里还没有知识的适用性事实（knowledge_facts）。'];
    gaps.push(...judged.problems.map(p => `${p}——维护 Feature 的作者处理。`));
  }
  const front = [`- 阶段：${action}（${f.scope === 'frozen' ? '范围已冻结' : '未冻结预览'}）`, ...scopeFrontLines(f, action, { audience })];
  const accInfo = f.identity.kind === 'cu' ? acceptanceBasis(root, feature, f) : null;
  if (accInfo) {
    const { accVal, loc } = accInfo;
    const critIds = (accVal?.criteria ?? []).map(c => c?.id).filter(Boolean);
    const boundIds = (accVal?.boundaries ?? []).map(b => b?.id).filter(Boolean);
    const { applied: frontApplied, selected: frontSelected } = judged?.blueprint ? unitDuties(judged) : { applied: [], selected: [] };
    const reqText = f.scope !== 'frozen' ? '（未冻结，尚未锁定 requested_results）'
      : Array.isArray(f.required_outputs) ? (f.required_outputs.length ? f.required_outputs.map(o => `\`${o}\``).join('、') : '（无显式 requested_results）')
        : `（未取得：${f.required_outputs_reason ?? '原生未返回 required_outputs'}）`;
    front.push(
      `- 请求产物：${reqText}`,
      `- 验收条件与边界：${loc}；${accVal ? `criteria(${critIds.length}): ${critIds.join('、') || '（无）'}；boundaries(${boundIds.length}): ${boundIds.join('、') || '（无）'}` : '（暂无可列出 ID）'}`,
      `- 适用知识汇总：${frontApplied.length} 条规约（${frontApplied.map(d => `\`${d.source_ref}\``).join('、') || '无'}）、${frontSelected.length} 个模式（${frontSelected.map(d => `\`${d.ref}\``).join('、') || '无'}）`,
      `- 本 CU 承担对象：${f.design_refs.map(r => `${r?.target?.kind}:${r?.target?.id}`).join('、') || '（无）'}`,
    );
  }
  const duties = [];
  if (isAuthor && f.identity.kind !== 'cu' && action === 'plan') {
    duties.push('这一轮的知识输入身份，原样写进契约顶层 `knowledge_context`，与 `knowledge_facts` 并列（知识换了重取本任务、按新的一份替换）：', '',
      '```json', JSON.stringify(knowledgeContext(root), null, 2), '```');
  }
  // 本单位相关知识按本阶段实际要落实的契约与验收取：产物写出了取产物，还没写出取原生选中的输入
  let stageView = f.spec;
  if (isAuthor) {
    duties.push('沿本次请求获准的终点工作。只到 Plan 时，把组件缺陷及验法写入方案；原生输入缺失或已变，先回负责方取得同一需求的有效输入。没有合法接续身份，保住原件并停在写入前。');
  }
  if (['spec', 'plan'].includes(action)) {
    const carried = carriedDuties(judged, action, knowledge);
    duties.push(...carried.duties);
    if (f.identity.kind === 'cu') gaps.push(...carried.gaps.map(p => `${p}——设计负责方处理。`));
  }
  let hasAcceptance = false;
  if (f.scope === 'not_frozen') {
    duties.push(isAuthor
      ? '本阶段的原生选中输入还没有冻结绑定（上方已按蓝图与 CU 身份先送项目事实、适用规约与设计模式；写入真实接口、验收编号或契约实体前须先完成范围绑定），本任务只是预览，不作为正式写入绑定依据。'
      : '本阶段执行范围尚未冻结绑定（只读审查预览，不构成正式冻结结论）。');
    if (isAuthor) {
      const prep = stagePreparation(root, f, feature, action);
      gaps.push(prep?.blocked ?? `执行范围未冻结：待范围负责方按原生准备入口${prep ?? ''}完成投影准备与唯一一次冻结后重取本任务再动笔；原生失败交回责任方。`);
    } else {
      gaps.push('执行范围未冻结：待范围负责方完成原生冻结后再做正式独立审查。');
    }
  } else {
    // 契约与验收：本阶段的产物以原生 SpecLoader 读出的为准；产物还没写出时，按原生选中的输入列义务，并写明它还是输入
    const source = f.inputs.contracts;
    const written = f.spec?.contracts ?? null;
    const chosen = source?.state === 'resolved' ? source.value ?? null : null;
    const contracts = written ?? chosen;
    if (contracts) {
      const must = obligationsFromContracts(contracts);
      const origin = source?.binding?.source;
      const from = origin ? `${origin.kind}${origin.artifact ? ` ${origin.artifact}` : origin.provider_id ? ` ${origin.provider_id}` : ''}` : '本阶段产出';
      duties.push(written ? `契约来自 ${from}。`
        : (isAuthor && action === 'plan')
          ? `契约来自 ${from}（原生选中的输入）；本阶段尚未物化 \`contracts.yaml\` 时，可在 \`framework/harness\` 下跑 \`npx ts-node scripts/prepare-blueprint-design.ts --feature ${feature} --phase plan --project-root <工程根>\` 从本次绑定设计物化本阶段产物（不改冻结输入、不重冻），已有合法产物直接使用；下面的义务按选中输入列，写出后以产物为准。`
          : `契约来自 ${from}（原生选中的输入）；本阶段要交的 contracts.yaml 还没写出，下面的义务按选中的输入列，写出后以产物为准。`,
        ...(must.length ? must.map(m => `- \`${m.entityPath}\`：${m.sourceRef} ${m.text}（验证 ${m.verify || '未写'}）`) : ['契约里没有知识义务。']));
    } else if (isAuthor && action === 'plan' && source?.state === 'absent') {
      duties.push('设计没有给本施工单位的机器契约投影：在本阶段的 contracts.yaml 里按承担的设计对象写出契约，'
        + '把上面承接的适用条目落成实体上的 must、本单位的角色落成 pattern_roles；原生按设计权威核对，设计已有的权威内容照它写。');
    } else {
      duties.push(`本阶段没有可读的施工契约（${source?.state ?? '本阶段不读契约'}）${source?.detail ? `：${source.detail}` : ''}。`);
    }
    const accInput = f.inputs.acceptance;
    const acceptance = accInfo?.accVal ?? f.spec?.acceptance ?? (accInput?.state === 'resolved' ? accInput.value ?? null : null);
    if (['spec', 'plan'].includes(action) && accInfo) {
      if (accInfo.accSrc?.state === 'resolved' && accInfo.isArtifact) {
        duties.push(`本施工单位的有效验收来自原生绑定产物 ${accInfo.refs.length ? accInfo.refs.map(r => `\`${r}\``).join('、') : '`acceptance.yaml`'}。`);
      } else if (acceptance && accInfo.accSrc?.state === 'resolved') {
        const bp = f.identity.kind === 'cu' && f.identity.blueprintId ? `蓝图 \`${f.identity.blueprintId}\`` : '蓝图';
        duties.push(`本施工单位未单独生成物理 \`acceptance.yaml\`，有效验收来自原生派生（${accInfo.sourceDesc}，来源 ${bp}${accInfo.refs.length ? `，真实依据 ${accInfo.refs.map(r => `\`${r}\``).join('、')}` : ''}，详见原生 resolved acceptance）：引用真实验收编号与上述真实来源位置，不虚构本地 \`acceptance.yaml\` 路径。`);
      }
    }
    stageView = { ...(f.spec ?? {}), contracts, acceptance };
    const statLines = f.identity.kind === 'cu' ? statDelivery(judged, contracts) : [];
    const accLines = ['spec', 'plan'].includes(action) && acceptance ? formatAcceptanceEntries(acceptance) : [];
    hasAcceptance = accLines.length > 0;
    duties.push(...statLines, ...(accLines.length ? ['验收条目（完整字段）：', ...accLines] : []));
    const bridged = [...(acceptance?.criteria ?? []), ...(acceptance?.boundaries ?? [])].filter(c => Array.isArray(c?.knowledge_refs));
    duties.push(...bridged.map(c => `- 验收 \`${c.id}\` 承接 ${c.knowledge_refs.map(r => `\`${r}\``).join('、')}`));
    if (f.assurance === 'degraded') gaps.push('原生阶段解析为 degraded：有能力被裁剪，按原生报告核对本阶段可用的输入。');
  }
  return {
    object: `Feature \`${feature}\`，${kind}，位置 \`${f.feature_path}\``, sources, front, facts, duties, gaps, page: `hooks/${action}/author.md`,
    preview: f.scope === 'not_frozen', hasAcceptance, related: relatedFiles(root, action, judged, stageView, f.identity.kind, knowledge, f.scope === 'not_frozen'),
    starter: f.identity.kind !== 'cu' && Boolean(judged) && !judged.rows.length && !judged.facts.length,
    cuCompact: f.identity.kind === 'cu',
  };
}

/**
 * 任务正文、是不是预览（执行范围未冻结）、第 4 块送了正文的知识（`documents`：路径与全文 / 上篇 / 下篇）与缺口。
 * `unreachable` 是本单位相关的知识被登记受众挡在本动作之外（登记与消费者冲突）的那几条，单列出来；
 * Plan 审查的必审集合按 `documents` 取知识、把 `unreachable` 记成缺口，与送进同一份审查请求的任务正文同源。
 */
export function knowledgeTaskData(root, { action, audience, blueprint, feature, requirement, requirementFile }) {
  // 激活知识先读：读不出按知识维护者的缺口报，后面核判断时不再撞同一处；本动作送哪些正文按同一次取得的判断定
  const knowledge = loadKnowledge(root);
  const task = blueprint ? blueprintTask(root, blueprint, action, knowledge)
    : featureTask(root, feature, action, { requirement, requirementFile }, knowledge, audience);
  const cuLocateOnly = task.cuCompact === true && ['spec', 'plan'].includes(action);
  const { rows, gaps: routing, documents } = knowledgeBlock(root, action, knowledge, task.related ?? null, task.starter === true, task.cuCompact === true, cuLocateOnly);
  task.gaps.push(...routing);
  const problems = selfCheck(root, knowledge);
  const page = relDisplay(root, path.join(baseRoot(root), ...task.page.split('/')));
  const done = audience !== 'author' ? null : blueprint
    ? [`按 \`${page}\` 做本动作；知识方面：按第 4 块原文判与本需求相关的每份知识：相关的规约域逐条写适用性，`
      + '适用的把要求落到承担它的设计对象上，不适用写明本需求里使它不适用的条件；出现候选信号的模式写选与不选；已成立的判断直接承接，不重判。']
    : [`按 \`${page}\` 做本动作；先看本 CU 决定、已选义务及影响当前决策的约束原文与有效出处（必须打开读），其余激活库存在遇争议或追溯时按需查。`
      + '本单位的设计对象碰到了设计里没判过的知识，交设计负责方补判，不在本阶段自定。'];
  const review = [`${cuLocateOnly ? '按第 4 块位置与摘要直接打开相关知识原件' : '对照第 4 块原文'}核被审对象：相关知识有没有被判断、判断有没有依据、落点是不是真的承担这件事；`
    + '索引里没送正文的知识也可能被漏判，有疑点按位置读原文，漏判交设计负责方。'
    + `${blueprint ? `审查要求见 \`${page}\`。` : '判据按本阶段审查清单。'}`];
  const text = [`# 知识任务：${action}（${audience === 'author' ? '作者' : '审查者'}）${task.preview ? '——预览，执行范围未冻结' : ''}`, '',
    '## 1. 当前动作与对象', '', `- 动作：${action}`, `- 对象：${task.object}`, ...(task.front ?? []), '',
    ...(task.sources ? ['### 候选采用的来源', '', ...task.sources, ''] : []),
    '## 2. 有效事实与决定', '', ...task.facts, '',
    '## 3. 当前契约与义务', '', ...task.duties, '',
    ...rows, '',
    '## 5. 本次完成条件', '', ...(done ?? review), '',
    '## 6. 缺口与责任', '',
    ...([...task.gaps, ...problems.map(p => `知识自检：${p}——目标工程的知识维护者处理。`)].map(g => `- ${g}`)),
    ...(!task.gaps.length && !problems.length ? ['- 无。'] : []), '',
    ...(task.dispatch?.length ? ['## 7. 派审与留存（主执行者）', '', ...task.dispatch, ''] : [])].join('\n');
  return { text, preview: task.preview === true, hasAcceptance: task.hasAcceptance === true, documents, unreachable: routing,
    gaps: [...task.gaps, ...problems.map(p => `知识自检：${p}`)] };
}

const CU_REQ_LIMIT = 3000, CARD_CHUNK_LIMIT = 4096, CARD_LINE_LIMIT = 160;
const wrap160 = (line) => {
  const s = String(line ?? '');
  if (s.length <= CARD_LINE_LIMIT) return [s];
  if (s.startsWith('|')) return [s];
  const out = [];
  let rest = s;
  while (rest.length > CARD_LINE_LIMIT) {
    let cut = -1;
    for (let i = CARD_LINE_LIMIT; i >= Math.floor(CARD_LINE_LIMIT / 2); i -= 1) {
      if ([' ', '、', '，', ',', ';', '；', '|'].includes(rest[i - 1])) { cut = i; break; }
    }
    if (cut < 0) cut = CARD_LINE_LIMIT;
    out.push(rest.slice(0, cut).trimEnd());
    rest = rest.slice(cut).trimStart();
  }
  if (rest) out.push(rest);
  return out;
};

function collectCuOps(bp, unit, selected = null) {
  const refs = new Set();
  for (const r of unit?.design_refs ?? []) {
    if (typeof r === 'string') refs.add(r);
    else if (r?.target?.kind && r?.target?.id) {
      refs.add(`${r.target.kind}:${r.target.id}`);
      if (r.target.view_id) refs.add(`view:${r.target.view_id}/${r.target.kind}:${r.target.id}`);
    }
  }
  for (const s of Array.isArray(selected) ? selected : []) {
    if (s?.ref) refs.add(s.ref);
    if (s?.target?.contract_id) refs.add(`contract:${s.target.contract_id}`);
    if (s?.target?.flow_id) refs.add(`view:runtime/flow:${s.target.flow_id}`);
    if (s?.target?.decision_id) refs.add(`decision:${s.target.decision_id}`);
    if (s?.target?.node_id && s?.view_id) refs.add(`view:${s.view_id}/node:${s.target.node_id}`);
  }
  if (!refs.size) return [];
  const hit = (owner, targetRef) => refs.has(owner) || (targetRef && refs.has(targetRef)), ops = [];
  const pushOp = (owner, op, sub = '') => {
    const active = (Array.isArray(op?.outcomes) ? op.outcomes : []).filter(o => o?.applicability === 'applies')
      .map(o => ({
        kind: o.kind,
        visible_result: String(o.visible_result ?? '').replace(/\s+/g, ' ').trim() || '-',
        allowed: (o.allowed_actions ?? []).join(',') || '-',
        forbidden: (o.forbidden_actions ?? []).join(',') || '-',
        recovery_owner: o.recovery_owner ?? '-',
        authority_source: String(o.authority_source ?? '').replace(/\s+/g, ' ').trim() || '-',
      }));
    const summary = active.map(a => `${a.kind}[vis=${a.visible_result};allow=${a.allowed};forbid=${a.forbidden};rec=${a.recovery_owner};auth=${a.authority_source}]`).join(' | ') || 'not_applicable';
    ops.push({ owner: sub ? `${owner}/${sub}` : owner, operation_id: op?.operation_id ?? 'op', active, summary });
  };
  for (const c of bp?.contracts ?? []) {
    const owner = `contract:${c?.contract_id ?? c?.id}`;
    if (hit(owner, c?.target_ref)) for (const op of c?.operation_outcomes ?? []) pushOp(owner, op);
  }
  for (const v of bp?.design_views ?? []) {
    for (const fl of v?.runtime_data_flows ?? []) {
      const owner = `view:runtime/flow:${fl?.flow_id ?? fl?.id}`;
      for (const mut of fl?.mutations ?? []) if (hit(owner, mut?.target_ref)) for (const op of mut?.operation_outcomes ?? []) pushOp(owner, op, mut?.mutation_id ?? mut?.id ?? '');
    }
  }
  for (const d of bp?.decisions_and_gaps?.decisions ?? []) {
    const owner = `decision:${d?.decision_id ?? d?.id}`;
    if (hit(owner, d?.target_ref)) for (const op of d?.operation_outcomes ?? []) pushOp(owner, op, d?.target_ref ?? '');
  }
  return ops;
}

const collectCuUxImages = (root, bpFeatureDir, n, bp, unit, selected, explicitUx, ctx = {}) => {
  try { return resolveCuUxImages(root, bpFeatureDir, n, bp, unit, selected, explicitUx, ctx); }
  catch (e) { stop(`CU ${unit?.change_unit_id ?? unit?.id ?? ''} UX 原型`, e?.message ?? String(e), '设计或取材责任方补齐真实可解析的图片原件'); }
};

function verifyRequirementImages(projectRoot, feature, { requirementFile = null, requirement = null, expectedImages = [] } = {}) {
  const n = loadNative(projectRoot);
  const { resolveRequirementInput } = n.module('scripts/utils/goal-manifest.ts');
  const { resolveRequirementReferenceImages } = n.module('scripts/utils/fidelity-shared.ts');
  const reqInput = resolveRequirementInput({
    ...(requirementFile ? { requirementFile } : {}),
    ...(requirement ? { requirement } : {}),
    projectRoot: n.root,
  });
  const discoveredAbs = resolveRequirementReferenceImages(n.root, feature, reqInput.text, {
    requirementSourceFiles: reqInput.sources,
  });
  const discovered = discoveredAbs.map(abs => relDisplay(n.root, abs));
  const expectedSet = new Set((expectedImages ?? []).map(u => relDisplay(n.root, path.isAbsolute(u.path ?? u) ? (u.path ?? u) : path.resolve(n.root, u.path ?? u))));
  const discoveredSet = new Set(discovered);
  const gaps = [];
  for (const p of discovered) {
    if (!expectedSet.has(p)) {
      gaps.push({
        kind: 'extra_unadopted_image',
        path: p,
        reason: `原生图片发现多出未采用图片 ${p}（可能来自目录引用、同目录旁图或空集回退 ux-reference）`,
        return_to: 'story',
      });
    }
  }
  for (const p of expectedSet) {
    if (!discoveredSet.has(p)) {
      gaps.push({
        kind: 'missing_discovered_image',
        path: p,
        reason: `已采用原型图 ${p} 未进入原生图片发现集合`,
        return_to: 'story',
      });
    }
  }
  return { reqInput, discovered, gaps };
}

export function verifyDispatchUxAndImages(projectRoot, feature, {
  requirementFile = null, requirement = null, uxPaths = undefined, parentFeature = null,
} = {}) {
  const absRoot = path.resolve(projectRoot);
  const n = loadNative(absRoot);
  const { classifyFeatureId, featureRelativePath } = n.module('scripts/utils/feature-identity.js');
  const { loadFrameworkConfig } = n.module('config.ts');
  const featuresDir = loadFrameworkConfig(n.root).paths?.features_dir ?? 'doc/features';
  const isImg = p => /\.(png|jpe?g|webp|gif)$/i.test(String(p ?? ''));
  const normRel = p => relDisplay(n.root, path.isAbsolute(p) ? p : path.resolve(n.root, p));
  const gaps = [];
  const pushGap = g => {
    if (!gaps.some(x => x.kind === g.kind && x.path === g.path && x.object_ref === g.object_ref)) gaps.push(g);
  };
  const kind = classifyFeatureId(feature);
  let expectedImages = [];

  if (kind.kind === 'cu') {
    const { loadCanonicalChangeUnit } = n.module('scripts/utils/change-unit-path.ts');
    const { selectBlueprintSkillContent } = n.module('scripts/utils/blueprint-skill-projection.ts');
    const bpId = kind.blueprintId;
    const bpDir = path.join(n.root, ...featuresDir.split('/'), ...String(featureRelativePath(bpId)).split('/'));
    const loadedUnit = loadCanonicalChangeUnit(n.root, bpId, kind.changeUnitId);
    const unit = loadedUnit.changeUnit;
    const bpRead = readBlueprint(n.root, bpId, 'delivery');
    if (bpRead.status !== 'ok' || !bpRead.blueprint || !bpRead.admitted) {
      pushGap({ kind: 'blueprint_not_admitted', path: bpId, reason: `canonical 蓝图未通过准入或不可读（${bpRead.status}）`, return_to: 'design' });
      return { ok: false, ux_expected: [], discovered: [], gaps };
    }
    const bundle = selectBlueprintSkillContent(bpRead.blueprint, unit);
    const hasStory = fs.existsSync(path.join(bpDir, 'AR', 'story.md'));
    const uxRes = resolveCuUxImages(n.root, bpDir, n, bpRead.blueprint, unit, bundle.selected ?? [], uxPaths, {
      bpRead, parentFeature: parentFeature || bpId, hasStory,
    });
    for (const g of uxRes.gaps ?? []) pushGap(g);
    expectedImages = uxRes.images ?? [];
  } else if (Array.isArray(uxPaths)) {
    for (const rawUx of uxPaths.map(s => String(s ?? '').trim()).filter(Boolean)) {
      const relUx = normRel(rawUx);
      const absUx = path.resolve(n.root, relUx);
      if (relUx.startsWith('..') || !fs.existsSync(absUx) || !fs.statSync(absUx).isFile() || !isImg(relUx)) {
        pushGap({ kind: 'missing_ux_file', path: relUx, reason: `显式 --ux 原型图盘上缺失或非法：${rawUx}`, return_to: 'story' });
        continue;
      }
      if (!expectedImages.some(x => x.path === relUx)) expectedImages.push({ path: relUx });
    }
  }

  let discovered = [];
  if (requirementFile || requirement) {
    const imgRes = verifyRequirementImages(n.root, feature, {
      requirementFile: requirementFile || null,
      requirement: requirementFile ? null : (requirement || null),
      expectedImages,
    });
    discovered = imgRes.discovered;
    for (const g of imgRes.gaps ?? []) pushGap(g);
  }
  return {
    ok: gaps.length === 0,
    ux_expected: expectedImages.map(u => (typeof u === 'string' ? u : u.path)),
    ux_images: expectedImages,
    discovered,
    gaps,
  };
}

export function prepareCuRequirement(root, feature, opts = {}) {
  const absRoot = path.resolve(root);
  const n = loadNative(absRoot);
  const { classifyFeatureId, featureRelativePath } = n.module('scripts/utils/feature-identity.js');
  const { loadFrameworkConfig } = n.module('config.ts');
  const { loadCanonicalChangeUnit } = n.module('scripts/utils/change-unit-path.ts');
  const { selectBlueprintSkillContent } = n.module('scripts/utils/blueprint-skill-projection.ts');
  const kind = classifyFeatureId(feature);
  if (kind.kind !== 'cu') stop(feature, '仅施工单位 CU 生成短 CU 请求（cu-requirement.md）', '调用方确认 Feature ID');
  const featuresDir = loadFrameworkConfig(n.root).paths?.features_dir ?? 'doc/features';
  const cuDir = path.join(n.root, ...featuresDir.split('/'), ...String(featureRelativePath(feature)).split('/'));
  const bpDir = path.join(n.root, ...featuresDir.split('/'), ...String(featureRelativePath(kind.blueprintId)).split('/'));
  const loadedUnit = loadCanonicalChangeUnit(n.root, kind.blueprintId, kind.changeUnitId);
  const unit = loadedUnit.changeUnit;
  const bpRead = readBlueprint(n.root, kind.blueprintId, 'delivery');
  if (bpRead.status !== 'ok' || !bpRead.blueprint || !bpRead.admitted) {
    stop(`CU ${feature}`, `canonical 蓝图未通过准入或读取失败（${bpRead.status}）`, '设计负责方先完成 S3 质询并准入 canonical 蓝图');
  }
  const bp = bpRead.blueprint;
  const bpRev = bp.revision;
  const bpSha = bpRead.blueprint_ref?.artifact_sha256 ?? unit.component_blueprint_ref?.artifact_sha256 ?? '';

  // F1/R07 Story 归属：原生 requirement_path 已绑定时以原生绑定为唯一权威，拒绝冲突 --story-feature / 侧挂 --requirement-file / --requirement 覆盖；
  // 仅当原生未绑定时才依次使用显式 --story-feature / --requirement-file，仍严禁凭共享蓝图目录存在 AR/story.md 猜归属
  const fResolved = readFeature(n.root, feature, opts.phase || unit.phases?.[0] || 'plan');
  const nativeBoundRel = fResolved?.requirement_path ?? null;
  const nativeBound = nativeBoundRel ? inspectRequirementBinding(n.root, featuresDir, nativeBoundRel) : null;
  const isStoryMd = abs => Boolean(abs && path.basename(abs) === 'story.md' && path.basename(path.dirname(abs)) === 'AR');
  const reqFileAbs = opts.requirementFile ? path.resolve(n.root, opts.requirementFile) : null;
  let storyFeatureDir = null;
  let storyFeatureId = null;
  let nonStoryOrigin = null;
  if (nativeBound?.kind === 'story') {
    if (opts.storyFeature && opts.storyFeature !== nativeBound.storyId) {
      stop(`CU ${feature}`, `施工单位已绑定原生需求来源 ${nativeBoundRel}（Story ${nativeBound.storyId}），拒绝用 --story-feature ${opts.storyFeature} 覆写归属`, '按原生绑定 Story 重派，或由范围负责方重定原生绑定');
    }
    if (opts.requirement) {
      stop(`CU ${feature}`, `施工单位已绑定原生需求来源 ${nativeBoundRel}（Story ${nativeBound.storyId}），拒绝用 --requirement 原话覆盖`, '去掉 --requirement 按原生绑定重派');
    }
    if (reqFileAbs && !sameProjectPath(n.root, reqFileAbs, nativeBound.reqAbs) && !sameProjectPath(n.root, reqFileAbs, path.join(nativeBound.storyDir, 'AR', 'story.md'))) {
      stop(`CU ${feature}`, `施工单位已绑定原生需求来源 ${nativeBoundRel}（Story ${nativeBound.storyId}），拒绝用侧挂 --requirement-file ${opts.requirementFile} 覆盖`, '去掉冲突 --requirement-file 按原生绑定重派，或由范围负责方修订原生绑定');
    }
    storyFeatureDir = nativeBound.storyDir;
    storyFeatureId = nativeBound.storyId;
  } else if (nativeBound?.kind === 'non_story') {
    if (opts.storyFeature) {
      stop(`CU ${feature}`, `施工单位已受原生契约绑定为无 Story 需求来源 ${nativeBoundRel}（source_origin=${nativeBound.origin}），拒绝用 --story-feature ${opts.storyFeature} 改绑 Story`, '去掉 --story-feature 按原生绑定重派，或由范围负责方修订原生绑定');
    }
    if (opts.requirement && nativeBound.origin !== 'inline-user-request') {
      stop(`CU ${feature}`, `施工单位已绑定无 Story 原件 ${nativeBoundRel}（source_origin=${nativeBound.origin}），拒绝用 --requirement 覆盖`, '去掉 --requirement 按原生绑定重派');
    }
    if (reqFileAbs) {
      const sameBound = sameProjectPath(n.root, reqFileAbs, nativeBound.reqAbs);
      const sameOrig = nativeBound.origin !== 'inline-user-request' && sameProjectPath(n.root, reqFileAbs, nativeBound.origin);
      if (!sameBound && !sameOrig) {
        stop(`CU ${feature}`, `施工单位已绑定无 Story 原件 ${nativeBoundRel}（source_origin=${nativeBound.origin}），拒绝用侧挂材料 ${opts.requirementFile} 覆盖`, '去掉冲突 --requirement-file 按原生绑定重派，或由范围负责方修订原生绑定');
      }
      if (!fs.existsSync(reqFileAbs)) {
        stop(`CU ${feature}`, `指定的无 Story 原件不存在：${relDisplay(n.root, reqFileAbs)}`, '传入真实存在的原件路径');
      }
    }
    nonStoryOrigin = nativeBound.origin || nativeBoundRel;
  } else if (opts.storyFeature) {
    storyFeatureId = opts.storyFeature;
    storyFeatureDir = path.join(n.root, ...featuresDir.split('/'), ...String(featureRelativePath(opts.storyFeature)).split('/'));
  } else if (reqFileAbs) {
    if (!fs.existsSync(reqFileAbs)) {
      stop(`CU ${feature}`, `指定的无 Story 原件不存在：${relDisplay(n.root, reqFileAbs)}`, '传入真实存在的原件路径');
    }
    if (isStoryMd(reqFileAbs)) {
      storyFeatureDir = path.dirname(path.dirname(reqFileAbs));
      storyFeatureId = path.relative(path.join(n.root, ...featuresDir.split('/')), storyFeatureDir).replace(/\\/g, '/');
    } else {
      const parsed = inspectRequirementBinding(n.root, featuresDir, relDisplay(n.root, reqFileAbs));
      if (parsed?.kind === 'story') { storyFeatureDir = parsed.storyDir; storyFeatureId = parsed.storyId; }
      else nonStoryOrigin = parsed?.origin || relDisplay(n.root, reqFileAbs);
    }
  }
  const storyAbs = storyFeatureDir ? path.join(storyFeatureDir, 'AR', 'story.md') : null;
  const stateAbs = storyFeatureDir ? path.join(storyFeatureDir, 'AR', 'story-src', 'state.json') : null;
  let storyLines = [];
  if (storyFeatureDir) {
    const stLoad = loadStateForFeature({ feature: storyFeatureId, featureRoot: storyFeatureDir, statePath: stateAbs, legacyFlowPath: path.join(storyFeatureDir, 'AR', 'story-src', 'story-flow.json'), stateRel: relDisplay(n.root, stateAbs), legacyFlowRel: relDisplay(n.root, path.join(storyFeatureDir, 'AR', 'story-src', 'story-flow.json')) });
    if (!stLoad.ok || !stLoad.exists) {
      stop(`CU ${feature}`, stLoad.error?.observed || `关联 Story ${storyFeatureId} 状态不可读或尚未初始化`, '先完成 Story S4 审查与 publish --register');
    }
    const st = stLoad.state;
    const deliv = checkDeliverV1(n.root, storyFeatureId);
    if (!deliv.deliverable || !deliv.registration_current) {
      stop(`CU ${feature}`, `关联 Story ${storyFeatureId} 尚未处于当前有效交付/登记状态：${(deliv.problems ?? []).join('；') || '未通过交付门'}`, '先回 Story S4 完成独立审查/单图复核并通过 story-cli publish --register 登记');
    }
    const canon = canonicalStoryBytes(storyFeatureDir);
    const canonSha = canon?.bytes ? `sha256:${crypto.createHash('sha256').update(canon.bytes).digest('hex')}` : null;
    if (!canonSha) stop(`CU ${feature}`, '关联 AR/story.md 正式字节不可读', '检查 AR/story.md 并重新登记');
    storyLines = [
      '- story_binding: registered',
      `- story_path: ${relDisplay(n.root, storyAbs)}`,
      `- story_sha256: ${canonSha}`,
    ];
  } else {
    const reqFileRel = opts.requirementFile ? relDisplay(n.root, path.resolve(n.root, opts.requirementFile)) : null;
    if (reqFileRel && !fs.existsSync(path.resolve(n.root, reqFileRel))) {
      stop(`CU ${feature}`, `指定的无 Story 原件不存在：${reqFileRel}`, '传入真实存在的原件路径');
    }
    const origin = nonStoryOrigin || reqFileRel || nativeBoundRel || (bpRead.source_index?.sources?.[0]?.path) || (opts.requirement ? 'inline-user-request' : null);
    if (!origin) stop(`CU ${feature}`, '无 Story 的合法本地 CU 缺少需求原件或用户原话来源', '通过 --requirement-file 或 --requirement 提供真实来源');
    storyLines = ['- story_binding: none', `- source_origin: ${origin}`];
  }

  // R2/Q2: CU-scoped projection (purpose, design_refs acceptance/boundaries, authoritative UX images)
  const skillBundle = selectBlueprintSkillContent(bp, unit);
  const uxResolved = collectCuUxImages(n.root, bpDir, n, bp, unit, skillBundle.selected, opts.uxPaths, {
    bpRead,
    parentFeature: storyFeatureId || kind.blueprintId,
    hasStory: Boolean(storyFeatureDir),
  });
  const uxImages = uxResolved.images ?? [];
  const uxGaps = [...(uxResolved.gaps ?? [])];
  const { resolveContextAdapterImageInput } = n.module('scripts/utils/multimodal-probe.ts');
  const { resolveFidelityRoutingDecision } = n.module('scripts/utils/fidelity-shared.ts');
  const probe = resolveContextAdapterImageInput(n.root, n.frameworkRoot, opts.adapter);
  const summarySeed = String(unit.purpose || opts.requirement || unit.change_unit_id || kind.changeUnitId).trim();

  const selAccepts = (skillBundle.selected ?? []).map(s => s?.target?.acceptance).filter(Boolean);
  const allCriteria = [...(skillBundle.acceptance?.criteria ?? []), ...selAccepts.flatMap(a => a?.criteria ?? [])];
  const allBoundaries = [...(skillBundle.acceptance?.boundaries ?? []), ...selAccepts.flatMap(a => a?.boundaries ?? [])];
  const acIds = [...new Set(allCriteria.map(c => c?.id).filter(Boolean))];
  const seenBd = new Set();
  const boundaries = [];
  for (const b of allBoundaries) {
    if (!b?.id || seenBd.has(b.id)) continue;
    seenBd.add(b.id);
    boundaries.push(`${b.id}:${String(b.boundary ?? b.description ?? '').replace(/\s+/g, ' ').trim()}`);
  }
  const ops = collectCuOps(bp, unit, skillBundle.selected);
  const nonGoals = (unit.non_goals ?? []).map(g => String(g).replace(/\s+/g, ' ').trim()).filter(Boolean);
  const isImagePath = p => /\.(png|jpe?g|webp|gif)$/i.test(String(p ?? ''));
  const uxExpectedSet = new Set(uxImages.map(u => u.path));
  const refFiles = (bpRead.source_index?.sources ?? [])
    .filter(s => !isImagePath(s.path) || uxExpectedSet.has(relDisplay(n.root, path.resolve(n.root, String(s.path)))))
    .map(s => `${s.item_id}:${s.path}`);

  const preFidelity = resolveFidelityRoutingDecision({
    requirementText: summarySeed,
    capability: { hasVision: Boolean(probe.supported), ocrAvailable: false },
    manifestFidelity: opts.fidelity,
    executionIdentity: `cu:${feature}`,
    requirementSha: crypto.createHash('sha256').update(summarySeed, 'utf8').digest('hex'),
  });
  const header = [`# CU 请求：${feature}`, '', `- cu_id: ${unit.change_unit_id ?? unit.id ?? kind.changeUnitId}`, `- blueprint_id: ${kind.blueprintId}`, `- blueprint_revision: ${bpRev}`, `- blueprint_sha256: ${bpSha}`, ...storyLines, `- ux_probe: adapter=${probe.adapter} image_input=${probe.imageInput} supported=${probe.supported} fidelity=${preFidelity.effective}`];
  const uxBlock = uxImages.length
    ? ['## UX 原型', ...uxImages.flatMap(u => {
      const occs = Array.isArray(u.occurrences) && u.occurrences.length ? u.occurrences : [{
        source_id: u.source_id ?? null, owner: u.owner, version: u.version ?? null, path: u.path, ref: u.path, object_ref: u.owner, behavior: u.behavior,
      }];
      return [
        ...occs.map(occ => `- ux_owner: ${occ.owner}${occ.object_ref ? ` | object=${occ.object_ref}` : ''}${occ.ref ? ` | ref=${occ.ref}` : ''} (${occ.behavior})`),
        `  path: ${u.path}`,
      ];
    })]
    : ['## 原型与附件', '- ux_prototypes: none（本 CU 无适用原型义务）'];
  const fullDetails = [
    '## 目标与边界', `- 目标：${summarySeed.replace(/\s+/g, ' ')}`, `- 非目标：${nonGoals.join('；') || '按蓝图边界不越界扩改'}`,
    `- 承担设计对象：${(unit.design_refs ?? []).map(r => (typeof r === 'string' ? r : `${r?.target?.kind}:${r?.target?.id}`)).join('、') || '（无）'}`,
    `- 验收编号：${acIds.join('、') || '（见蓝图或本 CU spec）'}`, ...(boundaries.length ? [`- 边界条款：${boundaries.join('；')}`] : []), '',
    '## 写操作四态义务', ...(ops.length ? ops.map(o => `- ${o.owner} / ${o.operation_id}: ${o.summary}`) : ['- 本 CU 无额外外部或持久化四态写操作义务']), '',
    '## 来源与人答定位', ...(refFiles.length ? refFiles.map(r => `- ${r}`) : ['- 见蓝图 source_index 与原生输入']), ...(stateAbs && fs.existsSync(stateAbs) ? [`- 人答记录：${relDisplay(n.root, stateAbs)}`] : []),
  ];

  // R6.2 / R6.3 Rev16: 存在已知 UX/采用缺口时零写盘（不写 cu-detail-*.md 或 cu-requirement.md）
  if (uxGaps.length) {
    return {
      ok: false, feature, path: null, sha256: null, bytes: 0,
      detail_path: null, ux_images: uxImages, ux_discovered_images: [], ux_gaps: uxGaps,
      probe, fidelity: preFidelity,
    };
  }

  let bodyText = [...header, '', ...uxBlock, '', ...fullDetails].join('\n').trim(), detailRel = null;
  if (Buffer.byteLength(bodyText, 'utf8') > CU_REQ_LIMIT) {
    const detailText = [`# CU 扩展明细：${feature}`, '', ...fullDetails].join('\n') + '\n';
    const detailSha = crypto.createHash('sha256').update(detailText, 'utf8').digest('hex');
    const detailAbs = path.join(cuDir, 'context', `cu-detail-${detailSha.slice(0, 12)}.md`);
    fs.mkdirSync(path.dirname(detailAbs), { recursive: true });
    if (!fs.existsSync(detailAbs)) fs.writeFileSync(detailAbs, detailText, 'utf8');
    detailRel = relDisplay(n.root, detailAbs);
    const compactBody = [`目标：${summarySeed.replace(/\s+/g, ' ').slice(0, 140)}`, `AC：${acIds.join(',') || '按蓝图'} | 四态：${ops.map(o => `${o.owner}/${o.operation_id}`).join(',') || 'none'}`, `完整边界/四态/材料明细（零删减）：${detailRel} (sha256:${detailSha})`];
    bodyText = [...header, '', ...uxBlock, '', '## 义务与明细指针', ...compactBody.map(l => `- ${l}`)].join('\n').trim();
  }
  const finalBytes = Buffer.byteLength(bodyText, 'utf8');
  const sha = crypto.createHash('sha256').update(bodyText, 'utf8').digest('hex'), primaryAbs = path.join(cuDir, 'cu-requirement.md'), primaryRel = relDisplay(n.root, primaryAbs);
  const cuDirHasSiblingImages = fs.existsSync(cuDir)
    && fs.readdirSync(cuDir, { withFileTypes: true }).some(e => e.isFile() && isImagePath(e.name));
  const finalizeResult = (writtenRel, extra = {}) => {
    const verify = verifyRequirementImages(n.root, feature, { requirementFile: writtenRel, expectedImages: uxImages });
    const allUxGaps = [...uxGaps, ...verify.gaps];
    const finalFidelity = resolveFidelityRoutingDecision({
      requirementText: verify.reqInput.text,
      capability: { hasVision: Boolean(probe.supported), ocrAvailable: false },
      manifestFidelity: opts.fidelity,
      executionIdentity: `cu:${feature}`,
      requirementSha: crypto.createHash('sha256').update(verify.reqInput.text, 'utf8').digest('hex'),
    });
    return {
      ok: allUxGaps.length === 0, feature, path: writtenRel, sha256: sha, bytes: finalBytes,
      detail_path: detailRel, ux_images: uxImages, ux_discovered_images: verify.discovered, ux_gaps: allUxGaps,
      probe, fidelity: finalFidelity, ...extra,
    };
  };
  if (cuDirHasSiblingImages) {
    const revAbs = path.join(cuDir, 'context', sha, 'cu-requirement.md');
    fs.mkdirSync(path.dirname(revAbs), { recursive: true });
    if (!fs.existsSync(revAbs)) fs.writeFileSync(revAbs, bodyText, 'utf8');
    return finalizeResult(relDisplay(n.root, revAbs), { versioned: true, avoided_sibling_images: true });
  }
  if (!fs.existsSync(primaryAbs)) {
    fs.mkdirSync(path.dirname(primaryAbs), { recursive: true });
    fs.writeFileSync(primaryAbs, bodyText, 'utf8');
    return finalizeResult(primaryRel, { versioned: false });
  }
  const existingSha = crypto.createHash('sha256').update(fs.readFileSync(primaryAbs)).digest('hex');
  if (existingSha === sha) return finalizeResult(primaryRel, { reused: true, versioned: false });
  // R6.3 Rev16: 凭原生 inspectScopeCandidate / readFeature 判已绑定，不再用文件名或目录存在猜测绑定
  const nativeCand = inspectScopeCandidate(n.root, feature);
  const isBound = Boolean(opts.preserveExisting || nativeCand.exists || fResolved?.scope === 'frozen' || fResolved?.requirement_path);
  if (!isBound) {
    fs.writeFileSync(primaryAbs, bodyText, 'utf8');
    return finalizeResult(primaryRel, { versioned: false });
  }
  const revAbs = path.join(cuDir, 'context', sha, 'cu-requirement.md');
  fs.mkdirSync(path.dirname(revAbs), { recursive: true });
  if (!fs.existsSync(revAbs)) fs.writeFileSync(revAbs, bodyText, 'utf8');
  return finalizeResult(relDisplay(n.root, revAbs), { preserved_path: primaryRel, preserved_sha256: existingSha, versioned: true });
}

function extractSignedExecutionContext(issued, runId) {
  const req = issued.request;
  const ctx = req.context ?? {};
  const wb = req.write_boundary ?? null;
  const materialPurpose = ctx.workInput?.material?.purpose ?? req.purpose ?? null;
  const signedChain = Array.isArray(ctx.chain) ? [...ctx.chain] : [];
  return {
    run_id: ctx.runId || runId,
    attempt_id: ctx.attemptId ?? null,
    invoke_id: req.invoke_id ?? null,
    actor: ctx.phase ?? null,
    purpose: materialPurpose,
    applicable_check_families: signedChain,
    write_boundary_role: wb?.executionRole ?? null,
    write_boundary: wb ? {
      execution_role: wb.executionRole ?? null,
      ...(Array.isArray(wb.allowedRoots) ? { allowed_roots: wb.allowedRoots } : {}),
      ...(Array.isArray(wb.allowed_roots) ? { allowed_roots: wb.allowed_roots } : {}),
    } : null,
    request_reference: issued.reference ? { path: issued.reference.path, sha256: issued.reference.sha256 } : null,
    facts_context_native: ctx.factsContext ?? null,
  };
}

function findSignedExecutionForAttempt(n, runDir, feature, runId, attemptId) {
  const { executionRequestForInvoke } = n.module('scripts/utils/session-execution-handoff.ts');
  const { loadEventsJsonlStrict } = n.module('scripts/utils/goal-runner-phase.ts');
  const loaded = loadEventsJsonlStrict(path.join(runDir, 'events.jsonl'));
  if (loaded.missing) return null;
  for (const ev of [...(loaded.events ?? [])].reverse()) {
    if (!['agent_invoke_start', 'phase_start'].includes(ev?.type) || !ev?.invoke_id) continue;
    let issued = null;
    try { issued = executionRequestForInvoke(runDir, ev.invoke_id); } catch { issued = null; }
    const ctx = issued?.request?.context;
    if (!ctx) continue;
    if (ctx.runId === runId && ctx.feature === feature && ctx.attemptId === attemptId) {
      return issued;
    }
  }
  return null;
}

function resolveRunAttemptExecution(absRoot, f, phase, { runId = null, attemptId = null, env = process.env } = {}) {
  const envRunId = String(env?.MAISON_GOAL_RUN_ID ?? '').trim() || null;
  const envPhase = String(env?.MAISON_GOAL_ATTEMPT_PHASE ?? '').trim() || null;
  const envAttempt = String(env?.MAISON_GOAL_ATTEMPT ?? '').trim() || null;
  const hasAnyEnv = Boolean(envRunId || envPhase || envAttempt);

  if (envRunId && runId && envRunId !== runId) {
    stop(`run ${runId}`, `命令行 --run-id（${runId}）与宿主注入 MAISON_GOAL_RUN_ID（${envRunId}）冲突`, '在受管会话内使用与当前宿主一致的 run 身份，或清除冲突参数');
  }
  if (envAttempt && attemptId && envAttempt !== attemptId) {
    stop(`attempt ${attemptId}`, `命令行 --attempt-id（${attemptId}）与宿主注入 MAISON_GOAL_ATTEMPT（${envAttempt}）冲突`, '使用当前受管调用注入的 MAISON_GOAL_ATTEMPT，禁止跨 attempt 读取');
  }
  if (hasAnyEnv && (!envRunId || !envPhase || !envAttempt)) {
    stop(`Feature ${f.identity.feature}`, '宿主受管环境变量不完整：须同时提供 MAISON_GOAL_RUN_ID、MAISON_GOAL_ATTEMPT_PHASE 与 MAISON_GOAL_ATTEMPT', '检查宿主注入或以无环境变量的显式预览模式调用');
  }

  const effRunId = envRunId || runId || null;
  const effAttemptId = envAttempt || attemptId || null;
  if (effAttemptId && !effRunId) {
    stop(`Feature ${f.identity.feature}`, '传入 --attempt-id 时必须同时指定 --run-id', '补传 --run-id <runId> 或按无 run 独立模式去掉 --attempt-id');
  }
  if (!effRunId) {
    return { mode: 'standalone', execCtx: null, navigation: null };
  }

  const n = loadNative(absRoot);
  const runDir = path.join(n.root, ...f.feature_path.split('/'), 'goal-runs', effRunId);
  if (!fs.existsSync(runDir)) {
    stop(`run ${effRunId}`, `找不到 run 目录：${relDisplay(n.root, runDir)}`, '核对 --run-id 是否属于当前 Feature');
  }

  // 1) 受管宿主调用：走原生 resolveManagedGoalInvocation + executionRequestForInvoke 核当次签发原件
  if (hasAnyEnv) {
    const { resolveManagedGoalInvocation } = n.module('scripts/utils/managed-goal-invocation.ts');
    const { executionRequestForInvoke } = n.module('scripts/utils/session-execution-handoff.ts');
    const matched = resolveManagedGoalInvocation({ projectRoot: n.root, feature: f.identity.feature, phase, env });
    if (!matched) {
      const anyMatch = resolveManagedGoalInvocation({ projectRoot: n.root, feature: f.identity.feature, env });
      if (anyMatch) {
        const orig = executionRequestForInvoke(anyMatch.run_dir, anyMatch.invoke_id);
        const signedChain = Array.isArray(orig?.request?.context?.chain) ? orig.request.context.chain : [];
        stop(
          `run ${effRunId} attempt ${effAttemptId} action ${phase}`,
          `当前受管签发（actor=${anyMatch.phase}，attempt=${anyMatch.attempt_id}，适用职责=${signedChain.join(',') || '无'}）不包含 ${phase} 职责；没有相应职责时返回当前签发查看负责方`,
          '仅取用本次签发所列职责的义务，或返回当前签发查看负责方',
        );
      }
      stop(`run ${effRunId} attempt ${effAttemptId}`, `宿主环境变量无法匹配任何已签发的原生执行原件（feature=${f.identity.feature}，run=${effRunId}，phase=${envPhase}，attempt=${effAttemptId}）`, '核对当前签发原件与宿主环境变量');
    }
    const issued = executionRequestForInvoke(matched.run_dir, matched.invoke_id);
    if (!issued?.request) {
      stop(`run ${effRunId} invoke ${matched.invoke_id}`, '找不到或读不出对应的已签发执行请求原件', '检查 run 目录下的 handoff 原件');
    }
    return { mode: 'managed_author', execCtx: extractSignedExecutionContext(issued, effRunId), navigation: null };
  }

  // 2) 主会话只读预览：仅给 --run-id 而无 --attempt-id 时只返回运行层导航，不据 runId 冒认 attempt 或给作者行动
  if (!effAttemptId) {
    const statusCmd = `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-status.ts --project-root . --feature ${f.identity.feature} --run-id ${effRunId}`;
    return {
      mode: 'navigation_only',
      execCtx: null,
      navigation: {
        run_id: effRunId,
        feature: f.identity.feature,
        scope: f.scope,
        scope_owner: f.scope_owner ?? null,
        phase_chain: Array.isArray(f.phase_chain) ? [...f.phase_chain] : [],
        status_command: statusCmd,
        note: '主会话仅提供 --run-id 而未绑定当次签发原件（--attempt-id），仅返回运行层导航；不声称已验 attempt，也不输出作者行动指令。',
      },
    };
  }

  // 3) 主会话带 --run-id + --attempt-id：从 events.jsonl 与 executionRequestForInvoke 核同一签发原件、SHA 与适用职责
  const issued = findSignedExecutionForAttempt(n, runDir, f.identity.feature, effRunId, effAttemptId);
  if (!issued?.request) {
    stop(
      `run ${effRunId} attempt ${effAttemptId}`,
      `--attempt-id ${effAttemptId} 在 run ${effRunId} 中找不到匹配的已签发原生执行原件，拒绝跨 attempt 或伪造 attempt 读取`,
      '使用原生签发原件中的真实 --run-id 与 --attempt-id 重试',
    );
  }
  const execCtx = extractSignedExecutionContext(issued, effRunId);
  const allowedDuties = execCtx.applicable_check_families;
  if (execCtx.actor !== phase && !allowedDuties.includes(phase)) {
    stop(
      `run ${effRunId} attempt ${effAttemptId} action ${phase}`,
      `签发原件（actor=${execCtx.actor || '-'}，attempt=${effAttemptId}，适用职责=${allowedDuties.join(',') || '无'}）不包含 ${phase} 职责；没有相应职责时返回当前签发查看负责方`,
      '按本次签发所列职责取用义务，或返回当前签发查看负责方',
    );
  }
  return { mode: 'signed_preview', execCtx, navigation: null };
}

function latestBoundCuRequirementRel(absRoot, f, opts = {}) {
  if (opts.cuRequirementPath) return String(opts.cuRequirementPath).replace(/\\/g, '/');
  return f.requirement_path || null;
}

function buildCuObligationData(absRoot, feature, phase, opts = {}) {
  if (!FEATURE_ACTIONS.includes(phase)) stop(feature, `非法阶段：${phase}`, `应为 ${FEATURE_ACTIONS.join('/')}`);
  const envRunId = String(process.env.MAISON_GOAL_RUN_ID ?? '').trim() || null;
  const effRunId = opts.runId || envRunId || null;
  if (opts.attemptId && !effRunId) {
    stop(feature, '传入 --attempt-id 时必须同时指定 --run-id', '补传 --run-id <runId> 或按无 run 独立模式去掉 --attempt-id');
  }
  if (opts.requirementFile && opts.requirement) {
    stop(feature, '--requirement-file 与 --requirement 互斥，禁止同时传入', '仅保留其中一项来源输入');
  }
  if ((effRunId || opts.attemptId) && (opts.requirementFile || opts.requirement)) {
    stop(feature, '受管 run/attempt 取用不得与 --requirement-file 或 --requirement 混传', '受管运行直接读取 run 绑定原件，去掉外部 --requirement-file / --requirement');
  }
  const supplied = {
    ...(effRunId ? { goalRunId: effRunId } : {}),
    ...(opts.requirementFile ? { requirementFile: opts.requirementFile } : {}),
    ...(opts.requirement ? { requirement: opts.requirement } : {}),
  };
  const f = readFeature(absRoot, feature, phase, supplied);
  if (f.status !== 'ok') stop(`CU ${feature}`, f.issues.map(i => `${i.code}:${i.message}`).join('；'), '检查原生 Feature/CU 状态');
  const { mode, execCtx, navigation } = resolveRunAttemptExecution(absRoot, f, phase, {
    runId: opts.runId || null,
    attemptId: opts.attemptId || null,
  });
  const reqRel = f.identity.kind === 'cu' ? latestBoundCuRequirementRel(absRoot, f, opts) : null;
  const factsSubject = {
    schema_version: '1.1',
    subject: f.run_id
      ? { feature, run_id: f.run_id }
      : (f.frozen_scope_fingerprint ? { feature, frozen_scope_fingerprint: f.frozen_scope_fingerprint } : { feature }),
    scope_owner: f.scope_owner ?? null,
    established_by: execCtx?.facts_context_native?.first_phase
      ?? f.facts_context?.expected_establishing
      ?? f.facts_context?.first_phase
      ?? null,
  };
  if (mode === 'navigation_only') {
    const navLines = [
      `# 运行层只读导航：${feature} · run ${navigation.run_id}`,
      `- 归属：${feature} | 类型：${f.identity.kind} | scope：${f.scope}${f.scope_owner ? ` (${f.scope_owner})` : ''} | run_id：${navigation.run_id}`,
      `- 当前阶段链：${navigation.phase_chain.join(', ') || '（空链）'}`,
      `- 状态查询：\`${navigation.status_command}\``,
      `- 边界说明：${navigation.note}`,
      `- 绑定原件查看：传入当次签发原件的 \`--run-id ${navigation.run_id} --attempt-id <attemptId>\` 或在受管调用环境内执行。`,
    ];
    return { f, reqRel, mode, execCtx: null, navigation, factsSubject, topHead: navLines, obligationItems: [], tailNav: [] };
  }
  loadKnowledge(absRoot);
  const judged = featureKnowledge(absRoot, feature, f.spec?.contracts ?? null);
  const { applied, selected } = judged.blueprint ? unitDuties(judged) : { applied: [], selected: [] };
  const bpOps = f.identity.kind === 'cu' && judged.blueprint ? collectCuOps(judged.blueprint, { id: f.identity.changeUnitId, design_refs: f.design_refs }) : [];
  const contracts = f.spec?.contracts ?? (f.inputs?.contracts?.state === 'resolved' ? f.inputs.contracts.value : null);
  const musts = contracts ? obligationsFromContracts(contracts) : [];
  const statLines = f.identity.kind === 'cu' ? statDelivery(judged, contracts) : [];
  const acceptance = f.spec?.acceptance ?? (f.inputs?.acceptance?.state === 'resolved' ? f.inputs.acceptance.value : null);
  const acItems = [...(acceptance?.criteria ?? []), ...(acceptance?.boundaries ?? []), ...(acceptance?.performance ?? [])];
  const acLines = acceptance ? formatAcceptanceEntries(acceptance) : [];
  const reqExit = f.scope === 'frozen' && Array.isArray(f.required_outputs) ? f.required_outputs.join('、') : '待准备/冻结后定';
  const subjectText = f.run_id
    ? `feature=${feature}, run_id=${f.run_id}`
    : (f.frozen_scope_fingerprint ? `feature=${feature}, frozen_scope_fingerprint=${f.frozen_scope_fingerprint}` : `feature=${feature}（未冻结）`);

  const topHead = [
    `# 阶段义务摘要：${feature} · ${phase}`,
    `- 归属：${feature} | 类型：${f.identity.kind} | scope：${f.scope}${f.scope_owner ? ` (${f.scope_owner})` : ''}${f.run_id ? ` | run_id：${f.run_id}` : ''} | 出口：${reqExit}`,
    `- Facts 1.1：schema_version="1.1" | ${subjectText} | established_by=${factsSubject.established_by || '待定'}`,
    ...(execCtx ? [
      `- 执行上下文：actor=${execCtx.actor || '-'} | purpose=${execCtx.purpose || '-'} | attempt_id=${execCtx.attempt_id || '-'} | 检查族=${execCtx.applicable_check_families.join(',') || '-'} | 写界角色=${execCtx.write_boundary_role || '未声明'}`,
    ] : []),
    `- 统计：适用规约 ${applied.length} 条 | 选中模式 ${selected.length} 个 | 四态 ${bpOps.length} | must ${musts.length} | AC ${acItems.length}`,
  ];
  const obligationItems = [
    ...applied.map(d => `- [规约] ${d.source_ref} | 落点=${d.target_refs.join(',') || '-'} | ${String(d.rationale ?? '').replace(/\s+/g, ' ')}`),
    ...selected.map(s => `- [模式] ${s.ref} | ${(s.roles ?? []).map(r => `${r.role}->${r.target_ref}`).join(', ') || '无角色'}`),
    ...bpOps.flatMap(o => (o.active.length
      ? o.active.map(a => `- [四态] ${o.owner}/${o.operation_id} (${a.kind}): 可见=${a.visible_result} | 允许=${a.allowed} | 禁止=${a.forbidden} | 恢复=${a.recovery_owner} | 权威=${a.authority_source}`)
      : [`- [四态] ${o.owner}/${o.operation_id}: not_applicable`])),
    ...musts.map(m => `- [must] ${m.entityPath} <- ${m.sourceRef} (${m.verify || '-'}) : ${String(m.text ?? '').replace(/\s+/g, ' ')}`),
    ...statLines.flatMap(s => String(s ?? '').split(/\r?\n/).filter(l => l.trim()).map(l => (l.trimStart().startsWith('|') ? l : `- [埋点] ${l.trim()}`))),
    ...acLines,
  ];
  const tailNav = [
    '## 原生输入与交付边界',
    f.identity.kind === 'cu'
      ? `- 必读原件：${reqRel ? `\`${reqRel}\`` : '本次原生绑定需求（内联原话或当前原生来源）'}`
      : '- 必读原件：当前原生需求 / contracts.yaml',
    `- 必读指引：hooks/${phase}/author.md 与命中 devops/knowledge/ 原件`,
    '- 交付边界：按本次签发所列职责取用义务，只在本次写界内交付。没有相应职责时返回当前签发查看负责方；不重派、不自审、不代执行 verifier 或关闭阶段，按返回的作者检查入口交原件并接回反馈。',
  ];
  return { f, reqRel, mode, execCtx, navigation: null, factsSubject, topHead, obligationItems, tailNav };
}

function renderCuObligationsReadOnly(root, feature, phase, opts = {}) {
  const absRoot = path.resolve(root), { f, reqRel, mode, execCtx, navigation, factsSubject, topHead, obligationItems, tailNav } = buildCuObligationData(absRoot, feature, phase, opts);
  const lines = mode === 'navigation_only'
    ? topHead.flatMap(wrap160)
    : [...topHead, '## 核心义务', ...(obligationItems.length ? obligationItems : ['- 本阶段无额外扩展知识义务']), ...tailNav].flatMap(wrap160);
  return {
    ok: true, feature, phase, kind: f.identity.kind, scope: f.scope,
    scope_owner: f.scope_owner ?? null, run_id: f.run_id ?? null,
    mode,
    attempt_id: execCtx?.attempt_id ?? null,
    execution_context: execCtx,
    ...(navigation ? { navigation } : {}),
    facts_subject: factsSubject,
    requirement_path: reqRel ?? null,
    read_only: true, text: `${lines.join('\n')}\n`,
  };
}

function packLinesToLimit(titleLine, lines, maxBytes = CARD_CHUNK_LIMIT) {
  const titleLines = wrap160(titleLine), chunks = []; let cur = [];
  for (const rawLine of lines) {
    const wrapped = wrap160(rawLine);
    if (cur.length && Buffer.byteLength(`${[...titleLines, ...cur, ...wrapped].join('\n')}\n`, 'utf8') > maxBytes) { chunks.push(cur); cur = [...wrapped]; }
    else cur.push(...wrapped);
  }
  if (cur.length) chunks.push(cur);
  return chunks;
}

export function writeCuObligationCard(root, feature, phase, opts = {}) {
  const absRoot = path.resolve(root), { f, topHead, obligationItems, tailNav } = buildCuObligationData(absRoot, feature, phase, opts);
  const cuDir = path.join(absRoot, ...f.feature_path.split('/'));
  const targetAbs = opts.out ? path.resolve(absRoot, opts.out) : path.join(cuDir, 'context', `cu-obligations-${phase}.md`);
  fs.mkdirSync(path.dirname(targetAbs), { recursive: true });
  const baseName = path.basename(targetAbs, '.md'), partPrefix = `${baseName}-part`;
  for (const entry of fs.readdirSync(path.dirname(targetAbs))) if (entry.startsWith(partPrefix) && entry.endsWith('.md')) fs.unlinkSync(path.join(path.dirname(targetAbs), entry));

  const wrappedObs = (obligationItems.length ? obligationItems : ['- 本阶段无额外扩展知识义务']).flatMap(wrap160);
  const singleText = `${[...topHead, '## 核心义务', ...wrappedObs, ...tailNav].flatMap(wrap160).join('\n')}\n`;
  if (Buffer.byteLength(singleText, 'utf8') <= CARD_CHUNK_LIMIT) {
    fs.writeFileSync(targetAbs, singleText, 'utf8');
    return { ok: true, feature, phase, scope: f.scope, scope_owner: f.scope_owner ?? null, files: [{ path: relDisplay(absRoot, targetAbs), sha256: crypto.createHash('sha256').update(singleText, 'utf8').digest('hex'), bytes: Buffer.byteLength(singleText, 'utf8') }], partCount: 1 };
  }
  const buildLayout = (firstCount) => {
    const firstItems = wrappedObs.slice(0, firstCount), restItems = wrappedObs.slice(firstCount);
    const extraChunks = restItems.length ? packLinesToLimit(`# 阶段义务分块 99：${feature} · ${phase}`, restItems, CARD_CHUNK_LIMIT - 32) : [];
    const extraMeta = extraChunks.map((lines, idx) => {
      const pNo = idx + 2, pAbs = path.join(path.dirname(targetAbs), `${baseName}-part${pNo}.md`);
      const pText = `${[`# 阶段义务分块 ${pNo}：${feature} · ${phase}`, ...lines].flatMap(wrap160).join('\n')}\n`;
      return { abs: pAbs, rel: relDisplay(absRoot, pAbs), text: pText, sha: crypto.createHash('sha256').update(pText, 'utf8').digest('hex'), bytes: Buffer.byteLength(pText, 'utf8') };
    });
    let indexLines = extraMeta.map((e, i) => `- 分块${i + 2}: \`${e.rel}\` (${e.sha.slice(0, 12)})`);
    const renderP1 = (idxLns) => `${[...topHead, '## 核心义务', ...firstItems, '## 后续分块索引', ...idxLns, ...tailNav].flatMap(wrap160).join('\n')}\n`;
    const p1Text = renderP1(indexLines);
    return { extraMeta, p1Text, p1Bytes: Buffer.byteLength(p1Text, 'utf8') };
  };
  let lo = 1, hi = wrappedObs.length, best = null;
  while (lo <= hi) { const mid = (lo + hi) >> 1, cand = buildLayout(mid); if (cand.p1Bytes <= CARD_CHUNK_LIMIT) { best = cand; lo = mid + 1; } else hi = mid - 1; }
  const chosen = best || buildLayout(0);
  const writtenExtras = chosen.extraMeta.map(e => { fs.writeFileSync(e.abs, e.text, 'utf8'); return { path: e.rel, sha256: e.sha, bytes: e.bytes }; });
  fs.writeFileSync(targetAbs, chosen.p1Text, 'utf8');
  return { ok: true, feature, phase, scope: f.scope, scope_owner: f.scope_owner ?? null, files: [{ path: relDisplay(absRoot, targetAbs), sha256: crypto.createHash('sha256').update(chosen.p1Text, 'utf8').digest('hex'), bytes: chosen.p1Bytes }, ...writtenExtras], partCount: 1 + writtenExtras.length };
}

const isKtMain = process.argv[1] && (() => {
  try {
    const a = fs.realpathSync(path.resolve(process.argv[1])), b = fs.realpathSync(fileURLToPath(import.meta.url));
    return process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b;
  } catch { return false; }
})();
if (isKtMain) {
  const argv = process.argv.slice(2), opt = k => { const i = argv.indexOf(k); return i >= 0 ? argv[i + 1] : undefined; };
  const root = opt('--project-root'), feature = opt('--feature'), outArg = opt('--out'), absRoot = root ? path.resolve(root) : '';
  if (argv.includes('--prepare-cu-request')) {
    if (!root || !feature) { process.stderr.write('用法：--project-root <根> --feature <cuFID> --prepare-cu-request [--ux <p1,p2>] [--adapter <name>] [--fidelity <f>] [--requirement-file <f>] [--preserve-existing]\n'); process.exit(2); }
    try {
      const uxArg = opt('--ux');
      const res = prepareCuRequirement(absRoot, feature, {
        uxPaths: uxArg !== undefined ? uxArg.split(',').map(s => s.trim()).filter(Boolean) : undefined,
        adapter: opt('--adapter'), fidelity: opt('--fidelity'),
        storyFeature: opt('--story-feature'),
        requirementFile: opt('--requirement-file'), requirement: opt('--requirement'),
        preserveExisting: argv.includes('--preserve-existing'),
      });
      process.stdout.write(`${JSON.stringify(res, null, 1)}\n`); process.exit(0);
    } catch (e) { process.stderr.write(`[knowledge-task]\n${e?.message ?? e}\n`); process.exit(e instanceof TaskError ? 1 : 2); }
  }
  if (argv.includes('--read-obligations')) {
    const action = opt('--action');
    if (!root || !feature || !action || !FEATURE_ACTIONS.includes(action)) {
      process.stderr.write(`用法：--project-root <根> --feature <FID> --action <${FEATURE_ACTIONS.join('|')}> --read-obligations [--run-id <id> [--attempt-id <attemptId>]] [--requirement-file <f> | --requirement <原文>] [--json]\n`);
      process.exit(2);
    }
    try {
      const res = renderCuObligationsReadOnly(absRoot, feature, action, {
        runId: opt('--run-id') || null,
        attemptId: opt('--attempt-id') || null,
        requirementFile: opt('--requirement-file') || null,
        requirement: opt('--requirement') || null,
      });
      process.stdout.write(argv.includes('--json') ? `${JSON.stringify(res, null, 1)}\n` : res.text);
      process.exit(0);
    } catch (e) { process.stderr.write(`[knowledge-task]\n${e?.message ?? e}\n`); process.exit(e instanceof TaskError ? 1 : 2); }
  }
  if (argv.includes('--write-obligations')) {
    const action = opt('--action') || 'spec';
    if (!root || !feature) { process.stderr.write('用法：--project-root <根> --feature <cuFID> --action <phase> --write-obligations [--out <工程内相对路径>]\n'); process.exit(2); }
    try {
      const outTarget = outArg ? loadNative(absRoot).module('scripts/utils/project-relative-path.ts').realProjectPath(absRoot, outArg, '--out') : null;
      const res = writeCuObligationCard(absRoot, feature, action, { out: outTarget ? relDisplay(absRoot, outTarget) : null });
      process.stdout.write(`${JSON.stringify(res, null, 1)}\n`); process.exit(0);
    } catch (e) { process.stderr.write(`[knowledge-task]\n${e?.message ?? e}\n`); process.exit(e instanceof TaskError ? 1 : 2); }
  }
  if (argv.includes('--freeze-scope')) {
    if (!root || !feature) { process.stderr.write('用法：--project-root <根> --feature <id> --freeze-scope\n'); process.exit(2); }
    try {
      const n = loadNative(absRoot), r = n.module('scripts/utils/feature-execution-scope.ts').ensureFeatureExecutionScopeFrozen({ projectRoot: n.root, frameworkRoot: n.frameworkRoot, feature });
      process.stdout.write(`${JSON.stringify(r, null, 1)}\n`); process.exit(['frozen', 'reused'].includes(r?.status) ? 0 : 1);
    } catch (e) { process.stderr.write(`[knowledge-task]\n${e?.message ?? e}\n`); process.exit(2); }
  }
  const args = { action: opt('--action'), audience: opt('--audience'), blueprint: opt('--blueprint'), feature, requirement: opt('--requirement'), requirementFile: opt('--requirement-file') };
  if (!root || !AUDIENCES.includes(args.audience) || !!args.blueprint === !!args.feature || !(args.blueprint ? BLUEPRINT_ACTIONS : FEATURE_ACTIONS).includes(args.action)) {
    process.stderr.write(`用法：--project-root <根> --action <动作> --audience author|reviewer（--blueprint <id> | --feature <id> [--requirement-file <文件> | --requirement <原文>]）[--out <工程内相对路径>]\n  蓝图动作：${BLUEPRINT_ACTIONS.join(' / ')}；Feature 动作：${FEATURE_ACTIONS.join(' / ')}\n`); process.exit(2);
  }
  try {
    const outTarget = argv.includes('--out')
      ? loadNative(absRoot).module('scripts/utils/project-relative-path.ts').realProjectPath(absRoot, outArg ?? '', '--out')
      : null;
    const task = knowledgeTaskData(absRoot, args);
    if (outTarget) {
      fs.mkdirSync(path.dirname(outTarget), { recursive: true }); fs.writeFileSync(outTarget, task.text, 'utf8');
      process.stdout.write(`已写入 ${relDisplay(absRoot, outTarget)}（${Buffer.byteLength(task.text, 'utf8')} 字节）\n`);
    } else process.stdout.write(task.text);
  } catch (e) { process.stderr.write(`[knowledge-task]\n${e?.message ?? e}\n`); process.exit(e instanceof TaskError ? 1 : 2); }
}
