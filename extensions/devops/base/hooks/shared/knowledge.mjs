/**
 * 知识激活清单派生 —— 三类知识的唯一读取入口。
 *
 * **确定性激活**：只读 `manifest.yaml > provides.knowledge` 列出的文件，
 * 不扫描知识目录、不读未启用文件。目录里放一个未登记的知识文件，阶段读不到它。
 * 每个文件属于哪类知识，由它自己 frontmatter 的 `kind` 决定——清单只有一份。
 *
 * **零硬编码**：域前缀、条目清单、模式标识与角色，全部运行期从激活文件的 frontmatter 与正文派生。
 * 代码里没有任何域名、编号或模式名的字面量——新增一个域只改知识与清单，不改这里。
 *
 * 三类知识的读写规则见 `skills/story/reference/knowledge/protocol.md`；这里只解析结构，不定义知识。
 *
 * **派生为空必须出声**：清单登记了却读不到、条目表解析出零行，一律 `throw`。
 * 返回空集会让所有「集合包含」类判据恒真，那是比报错危险得多的静默失效。
 *
 * **「还没配置」是另一件事**：清单本身缺失或为空，说明这个仓尚未配置知识——那是新装
 * 的仓的正常状态，返回四类皆空的集合，链条照走。两件事的区别在于**登记过没有**：
 * 没登记就没有要读的东西，登记了读不到才是读取失败被吞成空。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { extensionRoot, lines, readTextOrNull, relDisplay } from './paths.mjs';
import { parseYaml } from './yaml.mjs';

/** 三类知识的类型键——封闭集合。 */
const KNOWLEDGE_KINDS = ['facts', 'constraints', 'patterns'];

/**
 * 形态：机器读的正文结构，封闭集合；与类型组成四个合法格。
 * facets 分面（二级标题一面）、halves 上下篇（两个一级标题分篇）、entries 条目表。
 */
const FORMS = { facts: ['facets', 'halves'], constraints: ['entries'], patterns: ['halves'] };

/** 上下篇的两个篇名：halves 形态的登记单元就是它们。 */
export const HALVES = ['上篇', '下篇'];

/** 读写规则与适配方法的位置（相对扩展根）：知识任务、审查与报错都指向这里。 */
const PROTOCOL_DOC = 'devops/base/skills/story/reference/knowledge/protocol.md';
/** 机制自有的阶段前置知识绑定入口（挂在 provides.knowledge 供 phase_bindings 引用，不属业务三类知识）。 */
const KNOWLEDGE_SKILL_ENTRY = 'base/skills/story-knowledge/SKILL.md';

/** 激活清单文件名（相对扩展根）。 */
const MANIFEST_NAME = 'manifest.yaml';

/** 处置列以此开头的条目是纯评审动作：不产生代码要求。 */
const REVIEW_ACTION_MARK = '（评审动作）';

/** 强制力值域：未满足时怎么处理——红线阻断不许豁免，基线可豁免须补偿，建议可不做。 */
const FORCES = ['红线', '基线', '建议'];

/** 执行体值域：证据从哪来。验证列写成若干段「<执行体>：<怎么验>」，各段共同必需。 */
const EXECUTORS = ['模型', '构建', '实机', '人工'];

/** 探针列的前缀：知识作者声明「这个形态本身就是要求」。不带它的探针只是取证线索。 */
const BLOCKING_MARK = '阻断：';

class KnowledgeError extends Error {}

function fail(msg) {
  throw new KnowledgeError(msg);
}

/** 切 frontmatter 与正文。无 frontmatter 时 fm 为空字符串。 */
function splitFrontmatter(text) {
  const m = String(text ?? '').match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/);
  if (!m) return { frontmatter: '', body: String(text ?? '') };
  return { frontmatter: m[1], body: m[2] };
}

/**
 * frontmatter 按 YAML 读成映射：与 manifest 同一读取器，引号、转义、折叠与保留换行都按 YAML 的真实含义取值。
 * 读不出或不是映射时抛 KnowledgeError，由调用方记在该文件名下。
 */
function frontmatterOf(fm) {
  let value;
  try {
    value = parseYaml(fm);
  } catch (e) {
    if (e?.name !== 'YAMLParseError') throw e;
    fail(`frontmatter 不是合法 YAML（${e.message.split(/\r?\n/)[0]}）——frontmatter 按 YAML 读成映射，kind、form、name、applies_when 从中取值`);
  }
  if (typeof value !== 'object' || Array.isArray(value)) fail('frontmatter 读出来不是「键: 值」映射——kind、form、name、applies_when 按键从这个映射取值');
  return value;
}

/** frontmatter 的标量取成去空白的字符串；没写为空串。 */
function fmText(value) {
  return value === undefined || value === null ? '' : String(value).trim();
}

/** frontmatter 的列表值：YAML 列表逐项取字符串，单个标量当一项。 */
function fmList(value) {
  if (Array.isArray(value)) return value.map(fmText).filter(Boolean);
  const s = fmText(value);
  return s ? [s] : [];
}

/**
 * 一行拆成单元格。
 *
 * markdown 里 `\|` 是**字面竖线**，不是列分隔符——正则类的单元格（探针列）必然用到它。
 * 按裸 `|` 简单切会把 `(a\|b)` 切成两格，后半格还会顶掉右边所有列。
 */
function splitCells(row) {
  const out = [];
  let cur = '';
  for (let i = 0; i < row.length; i++) {
    const ch = row[i];
    if (ch === '\\' && row[i + 1] === '|') { cur += '|'; i++; continue; }
    if (ch === '|') { out.push(cur); cur = ''; continue; }
    cur += ch;
  }
  out.push(cur);
  return out.map(c => c.trim());
}

/**
 * 抽出表头含全部关键词的 Markdown 表。
 * **按列名定位，不按列序**——列序会随编辑漂移，列名是契约。
 */
function markdownTable(text, headerKeywords) {
  const rows = lines(text);
  let headers = null, cur = null;
  const data = [];
  for (const line of rows) {
    const s = line.trim();
    if (!s.startsWith('|')) { cur = null; continue; }
    const cells = splitCells(s.replace(/^\|/, '').replace(/([^\\])\|$/, '$1'));
    if (!cur) { cur = headerKeywords.every(k => cells.some(c => c.includes(k))) ? (headers = cells) : []; continue; }
    if (cur.length && !cells.every(c => /^[-: ]*$/.test(c))) data.push(Object.assign(cells, { headers: cur }));
  }
  return headers ? { headers, data } : null;
}

function pick(cells, headers, keyword) {
  const i = (cells.headers ?? headers).findIndex(h => h.includes(keyword));
  return i >= 0 && i < cells.length ? cells[i] : '';
}

/** 条目编号形态：`<域前缀>-<两位序号>`。前缀本身不硬编码，只约束形态。 */
const ENTRY_ID_RE = /^([A-Z][A-Z0-9]{1,7})-(\d{2})$/;

/** 规约条目表里探针列的列名。列是可选的，不存在时按「无探针」派生。 */
const PROBE_COLUMN = '探针';

/** 探针形态封闭为四种：多一种就是给机制层开了个能塞业务规则的口子。 */
const PROBE_KINDS = [
  'absent_regex',                  // 实体所在文件里不得出现
  'present_in_method',             // 实体所在方法体内须出现
  'referenced_outside_definition', // 实体在定义文件之外被引用
  'count_eq',                      // 文件内命中次数恒等
];

/**
 * 解析一格探针。
 *
 * **探针列可选**：规约表没有这一列时 `pick` 返回空串，这里按「无探针」返回 null。
 *
 * 表达式里的 `|` 在 markdown 表格里必须写成 `\|`，这里还原。
 * 带 `阻断：` 前缀的记 `blocking`：形态不符就是这处落点没落实；不带的只是取证线索。
 */
function parseProbe(raw) {
  // 只剥反引号：`*` 在正则里是量词，按 markdown 强调标记清掉会把 `\s*` 悄悄变成 `\s`。
  const cell = String(raw ?? '').replace(/`/g, '').trim();
  if (!cell || cell === '无' || cell === '—' || cell === '-') return null;
  const blocking = cell.startsWith(BLOCKING_MARK);
  const expr = blocking ? cell.slice(BLOCKING_MARK.length).trim() : cell;
  const kind = expr.split(':', 1)[0];
  if (!PROBE_KINDS.includes(kind)) {
    fail(`探针形态未知：「${kind}」——探针列按「[${BLOCKING_MARK}]<形态>:<表达式>」解析，形态封闭为 ${PROBE_KINDS.join(' / ')}，没有探针的格是「无」`);
  }
  const rest = expr.slice(kind.length + 1);
  const probe = { kind, pattern: rest, count: null, raw: expr, blocking };
  if (kind === 'referenced_outside_definition') return { ...probe, pattern: '' };
  if (!rest) fail(`探针「${kind}」缺表达式：${expr}——${kind} 按冒号后的正则在落点文件里匹配，冒号后为空就无从匹配`);
  if (kind === 'count_eq') {
    // count_eq:<re>:<n> —— 正则里可能有冒号，所以从右边切一次
    const at = rest.lastIndexOf(':');
    const n = Number(rest.slice(at + 1));
    if (at < 0 || !Number.isInteger(n)) fail(`探针「${expr}」取不出次数——count_eq 按 count_eq:<正则>:<次数> 解析，次数是最右一个冒号之后的整数`);
    return { ...probe, pattern: rest.slice(0, at), count: n };
  }
  return probe;
}

/**
 * 验证列里声明的执行体。段首是「<执行体>：」；整格不带冒号时按分隔符拆（`模型 / 实机`）。
 * 反引号里的检索式可能自带冒号，先去掉再认段首。
 */
function parseExecutors(cell) {
  const s = String(cell ?? '').replace(/`[^`]*`/g, '').trim();
  return /[：:]/.test(s)
    ? [...s.matchAll(/(?:^|[。；;]\s*)([^：:。；;\s]{1,6})\s*[：:]/g)].map(m => m[1])
    : s.split(/[\s/、，,]+/).filter(Boolean);
}

function parseConstraintFile(body, fm, rel, bad) {
  const table = markdownTable(body, ['编号', '约束']);
  if (!table) {
    fail(`${rel}：找不到条目表，派生不出规约条目——条目表按表头同时含「编号」「约束」两列的 Markdown 表认`);
  }
  const entries = [];
  for (const [idx, cells] of table.data.entries()) {
    const id = pick(cells, table.headers, '编号').replace(/[`*]/g, '').trim();
    const m = id.match(ENTRY_ID_RE);
    if (!m) { bad.push(`${rel} 条目表第 ${idx + 1} 行编号「${id || '(空)'}」不合协议——编号列按「<域前缀>-<两位数>」认数据行（域前缀是大写字母开头的 2–8 位大写字母或数字）`); continue; }
    const handling = pick(cells, table.headers, '处置');
    const reviewAction = handling.trim().startsWith(REVIEW_ACTION_MARK);
    // 强制力定未满足时的后果，执行体定证据从哪来，两者独立；各道门按它们执行，所以值域在载入时核。
    const force = pick(cells, table.headers, '强制力').replace(/[`*]/g, '').trim();
    const executors = parseExecutors(pick(cells, table.headers, '验证'));
    const say = (msg) => bad.push(`${rel} ${id} ${msg}`);
    if (!FORCES.includes(force)) say(`的强制力「${force || '(空)'}」不在 ${FORCES.join(' / ')} 里——强制力决定未满足时各道门怎样处理（红线阻断、基线可豁免须补偿、建议可不做），取值封闭`);
    const alien = executors.filter(x => !EXECUTORS.includes(x));
    if (!executors.length || alien.length) {
      say(`的验证列${alien.length ? `有不认识的执行体「${alien.join('、')}」` : '解析不出执行体'}`
        + `——验证列按「<执行体>：<怎么验>」分段解析，执行体封闭为 ${EXECUTORS.join(' / ')}，几段就是几种证据都要`);
    }
    if (reviewAction !== executors.includes('人工') && (reviewAction || executors.every(x => x === '人工'))) {
      say((reviewAction ? '的处置是评审动作，验证列要有「人工」' : `只由人工验，处置列没有以「${REVIEW_ACTION_MARK}」开头`)
        + `——处置以「${REVIEW_ACTION_MARK}」开头与证据只来自人工成对判：这类条目不产生代码要求`);
    }
    let probe = null;
    try {
      probe = parseProbe(pick(cells, table.headers, PROBE_COLUMN));
    } catch (e) {
      if (!(e instanceof KnowledgeError)) throw e;
      say(`的${e.message}`);
    }
    entries.push({
      id,
      prefix: m[1],
      file: rel,
      constraint: pick(cells, table.headers, '约束'),
      when: pick(cells, table.headers, '命中条件'),
      handling,
      reviewAction,
      force,
      executors,
      probe,
    });
  }
  if (!entries.length) {
    fail(`${rel} 的条目表解析出零行——编号列按「<域前缀>-<两位数>」认数据行（域前缀是大写字母开头的 2–8 位大写字母或数字），不合形态的行不计`);
  }
  const prefixes = new Set(entries.map(e => e.prefix));
  if (prefixes.size !== 1) {
    fail(`${rel} 的条目跨了多个域前缀（${[...prefixes].join('、')}）——域前缀从条目编号派生，一个文件一个域`);
  }
  const declared = fmText(fm.domain);
  const derived = [...prefixes][0];
  if (declared && declared !== derived) {
    fail(`${rel} 声明的 domain「${declared}」与条目编号前缀「${derived}」不一致——域从条目编号前缀派生，frontmatter 的 domain 按它核`);
  }
  // 落法附注：顶层列表项以 `**<编号>**` 起头的是那一条的附注，到下一个顶层项或标题为止（缩进的续行、
  // 子项并成一行）；其余顶层项是整域通则。送到判断骨架与审查任务书，读它的是判命中的作者与审查者。
  const noteOf = new Map();
  const general = [];
  const notesAt = body.match(/^#+\s*落法附注\s*$/m);
  if (notesAt) {
    let append = null;
    for (const line of lines(body.slice(notesAt.index + notesAt[0].length))) {
      if (/^#+\s/.test(line)) break;
      if (!line.trim()) continue;
      const item = line.match(/^-\s+(.*)$/);
      if (!item) { if (append) append(line.trim().replace(/^[-*]\s+/, '')); continue; }
      const head = item[1].match(/^\*\*([A-Z][A-Z0-9]{1,7}-\d{2})\*\*\s*[：:]?\s*(.*)$/);
      if (head) {
        const id = head[1];
        if (!entries.some(e => e.id === id)) bad.push(`${rel} 的落法附注里有「${id}」，条目表里没有这个编号——以 **<编号>** 起头的附注项附在同编号条目上送达`);
        noteOf.set(id, head[2].trim());
        append = (t) => noteOf.set(id, `${noteOf.get(id)} ${t}`.trim());
      } else {
        general.push(item[1].trim());
        const k = general.length - 1;
        append = (t) => { general[k] = `${general[k]} ${t}`.trim(); };
      }
    }
  }
  // 中文域名取正文一级标题——归档件面向评审者，写仓内 slug 他们对不上
  const titleMatch = body.match(/^#\s+(.+?)\s*$/m);
  const title = titleMatch ? titleMatch[1].trim() : (fmText(fm.name) || derived);
  return {
    file: rel,
    name: fmText(fm.name),
    title,
    domain: derived,
    entries: entries.map(e => ({ ...e, domainTitle: title, note: noteOf.get(e.id) ?? '' })),
    general,
  };
}

/**
 * 上下篇：两个一级标题「# 上篇 · …」「# 下篇 · …」，各篇至少一个二级标题。
 * 返回两篇的原文（含一级标题）；结构不合记进 `bad`。不核节名、序号与读者字样。
 */
function halvesOf(body, rel, bad) {
  const text = String(body ?? '');
  const at = HALVES.map(h => text.search(new RegExp(`^#\\s+${h}\\s*·`, 'm')));
  const missing = HALVES.filter((h, i) => at[i] < 0);
  if (missing.length) {
    bad.push(`${rel} 声明 form: halves，却缺一级标题 ${missing.map(h => `「# ${h} · …」`).join('')}`
      + `——两篇各一个一级标题，写法见 ${PROTOCOL_DOC}`);
    return null;
  }
  const [a, b] = at;
  const halves = { [HALVES[0]]: text.slice(a, b > a ? b : undefined), [HALVES[1]]: text.slice(b, a > b ? a : undefined) };
  for (const h of HALVES) {
    if (!/^##\s+\S/m.test(halves[h])) bad.push(`${rel} 的「${h}」下没有二级标题——每篇按节写，节用二级标题`);
  }
  return halves;
}

function parsePatternFile(body, fm, rel, bad) {
  const id = fmText(fm.name);
  if (!id) fail(`${rel} 的 frontmatter 缺 name —— 模式标识是全链受控标识，不能缺`);
  const halves = halvesOf(body, rel, bad);
  const roles = fmList(fm.roles);
  if (!roles.length) {
    fail(`${rel} 的 frontmatter 未声明 roles——模式采用后要逐角色投影到契约实体，没有角色就无从校验`);
  }
  const coordinator = fmText(fm.coordinator_role);
  if (coordinator && !roles.includes(coordinator)) {
    fail(`${rel} 的 coordinator_role「${coordinator}」不在 roles 里——协调角色取 roles 中的一个`);
  }
  // 适用条件与正文由模型直接读，机制只认标识与角色（冻结门禁的投影基准）。
  return {
    file: rel,
    id,
    roles,
    optionalRoles: fmList(fm.optional_roles),
    units: HALVES,
    halves,
  };
}

/**
 * 项目事实：分面（二级标题一面，面名去掉编号与「 — 」之后的说明）或上下篇（登记单元是篇名）。
 * 分面的正文里不能有「# 上篇 ·」——那是上下篇的写法，声明与正文不符。
 */
function parseFactFile(body, fm, rel, form, bad) {
  if (form === 'halves') {
    return { file: rel, name: fmText(fm.name), units: HALVES, halves: halvesOf(body, rel, bad) };
  }
  if (new RegExp(`^#\\s+${HALVES[0]}\\s*·`, 'm').test(body)) {
    bad.push(`${rel} 声明 form: facets，正文却分了上下篇——form 决定正文按分面（二级标题一面）还是按上下篇解析，「# 上篇 · …」是 form: halves 的写法`);
  }
  const units = lines(body).map(l => l.match(/^##\s+(.+?)\s*$/)).filter(Boolean)
    .map(m => m[1].replace(/\s*—.*$/, '').replace(/^\d+(\.\d+)*\.?\s*/, '').trim()).filter(Boolean);
  if (!units.length) bad.push(`${rel} 声明 form: facets，却没有二级标题——一个二级标题是一面`);
  return { file: rel, name: fmText(fm.name), units };
}

/**
 * 读激活清单，返回登记的知识文件路径。
 *
 * 只回答「清单登记了哪些」，不回答「读到了什么」——**清单合法不等于每个文件存在**，
 * 存在性由各消费者按自己的职责处置（激活派生与摘要核对各自出声）。
 * 路径保持清单顺序与重复项（重复由激活派生出声），不扫描知识目录、不去重。
 *
 * 清单文件本身必须可读：读不到或解析失败都抛错，不当作「没有知识」。
 * 在可读的清单里，`provides.knowledge` 整条不写或为合法空列表，表示这个仓
 * 没有激活知识，返回空数组。至于登记了却读不到文件，由各消费者按职责出声。
 * 「写错了」是相反的处境：`knowledge:` 写成字符串或映射说明有人想登记什么但写坏了，
 * 都降成空集的话，一个填错的清单会安静地表现成一个什么都没登记的仓，
 * 而那正是它看起来最正常的样子——所以形状不对要抛错，不当作没配置。
 *
 * @returns {string[]} 相对扩展根的 POSIX 斜杠路径，按清单顺序
 */
function knowledgeFiles(projectRoot) {
  return knowledgeRegistrations(projectRoot).map(r => r.file);
}

/** 2.0 私有业务知识清单相对扩展根的路径（`devops/knowledge/manifest.yaml`）。 */
export const BIZ_KNOWLEDGE_MANIFEST = 'devops/knowledge/manifest.yaml';
const PKG_VERSION_RE = /^(\d+(?:\.\d+)+)(?:-rc\.([1-9]\d*))?$/;
const BIZ_DIGEST_RE = /^sha256:[a-f0-9]{16}$/;

/** 解析数字扩展版本或 `-rc.N` 联验版本；非法格式返回 null。 */
export function parsePackageVersion(value) {
  if (typeof value !== 'string') return null;
  const m = PKG_VERSION_RE.exec(value);
  return m ? { core: m[1].split('.').map(Number), rc: m[2] ? Number(m[2]) : null } : null;
}

/** 按数值段与 RC 序号比较两个有效扩展版本：同一主版本线 `rc.2 < rc.10 < 正式号`。 */
export function comparePackageVersions(a, b) {
  const pa = parsePackageVersion(a), pb = parsePackageVersion(b);
  if (!pa || !pb) throw new Error(`无效扩展版本号比较：${JSON.stringify(a)} vs ${JSON.stringify(b)}`);
  for (let i = 0; i < Math.max(pa.core.length, pb.core.length); i += 1) {
    const d = (pa.core[i] ?? 0) - (pb.core[i] ?? 0);
    if (d !== 0) return d;
  }
  return pa.rc === pb.rc ? 0 : pa.rc === null ? 1 : pb.rc === null ? -1 : pa.rc - pb.rc;
}

export function parseBizKnowledgeManifest(projectRoot, root = extensionRoot(projectRoot), manifestPath = path.join(root, ...BIZ_KNOWLEDGE_MANIFEST.split('/'))) {
  const raw = readTextOrNull(manifestPath);
  if (raw === null) {
    fail(`${relDisplay(projectRoot, manifestPath)}：读不到业务知识清单——请先运行 story adapt 建立或迁移业务知识清单`);
  }
  let doc;
  try { doc = parseYaml(raw); } catch (e) {
    fail(`${relDisplay(projectRoot, manifestPath)}：业务知识清单解析失败（${e.message}）——清单按 YAML 读，解析失败不当作空清单`);
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || !Array.isArray(doc.entries)) {
    fail(`${relDisplay(projectRoot, manifestPath)} 须为对象且含 entries 列表（每项 {path, enabled}）`);
  }
  const disp = relDisplay(projectRoot, manifestPath);
  if (doc.adapted_for !== undefined && !parsePackageVersion(doc.adapted_for)) {
    fail(`${disp} 的 adapted_for 须为有效版本字符串（如 "2.0.8" 或 "2.0.8-rc.1"），读到 ${JSON.stringify(doc.adapted_for)}`);
  }
  if (doc.reviewed_knowledge_digest !== undefined && (typeof doc.reviewed_knowledge_digest !== 'string' || !BIZ_DIGEST_RE.test(doc.reviewed_knowledge_digest))) {
    fail(`${disp} 的 reviewed_knowledge_digest 须为 sha256:<16位小写十六进制>，读到 ${JSON.stringify(doc.reviewed_knowledge_digest)}`);
  }
  if (doc.adapters !== undefined) {
    fail(`${disp} 不允许顶层字段 adapters（业务知识清单仅支持 entries、adapted_for、reviewed_knowledge_digest；读到 ${JSON.stringify(doc.adapters)}）`);
  }
  const knowRoot = path.join(root, 'devops', 'knowledge');
  const seen = new Set();
  const out = [];
  for (const [idx, item] of doc.entries.entries()) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      fail(`${disp} 第 ${idx + 1} 项须为 {path: string, enabled: boolean}（读到 ${item === null ? 'null' : Array.isArray(item) ? 'array' : typeof item}）`);
    }
    if (typeof item.path !== 'string') {
      fail(`${disp} 第 ${idx + 1} 项 path 须为字符串（读到 ${item.path === null ? 'null' : typeof item.path}）`);
    }
    if (typeof item.enabled !== 'boolean') {
      const vt = item.enabled === null ? 'null' : typeof item.enabled;
      fail(`${disp} 第 ${idx + 1} 项（${item.path}）的 enabled 须为布尔值 true/false（读到 ${vt}: ${JSON.stringify(item.enabled)}）`);
    }
    const norm = item.path.trim().replace(/\\/g, '/').replace(/^\.\//, '');
    if (!norm || norm.startsWith('/') || /^[A-Za-z]:/.test(norm) || norm.split('/').includes('..') || !norm.endsWith('.md') || norm === 'manifest.yaml') {
      fail(`${disp} 第 ${idx + 1} 项路径非法「${item.path}」——须为 devops/knowledge/ 下的普通 Markdown 相对路径`);
    }
    const key = norm.toLowerCase();
    if (seen.has(key)) fail(`${disp} 重复登记路径「${norm}」`);
    seen.add(key);
    if (item.enabled) {
      const abs = path.join(knowRoot, ...norm.split('/'));
      if (fs.existsSync(abs)) {
        const st = fs.lstatSync(abs);
        if (st.isSymbolicLink() || !st.isFile()) fail(`${disp} 启用的「${norm}」不是普通文件（拒绝链接或目录）`);
        const realKnow = fs.realpathSync(knowRoot);
        const realAbs = fs.realpathSync(abs);
        if (!realAbs.startsWith(`${realKnow}${path.sep}`)) fail(`${disp} 启用的「${norm}」越出知识树目录`);
      }
    }
    out.push({ path: norm, file: `devops/knowledge/${norm}`, enabled: item.enabled, summary: item.summary ?? null, audience: item.audience ?? null });
  }
  return {
    entries: out,
    adapted_for: doc.adapted_for ?? null,
    reviewed_knowledge_digest: doc.reviewed_knowledge_digest ?? null,
  };
}

function readBizKnowledgeManifest(projectRoot, root, manifestPath) {
  return parseBizKnowledgeManifest(projectRoot, root, manifestPath).entries
    .filter(e => e.enabled)
    .map(e => ({ file: e.file, summary: e.summary ?? null, audience: e.audience ?? null }));
}

/**
 * 激活清单的每一行：2.0 插件优先读私有业务清单 `devops/knowledge/manifest.yaml`（`entries: [{path, enabled}]`），
 * 仅在无 `devops/` 插件目录的历史 1.1 工程回退读根 `manifest.yaml > provides.knowledge`。
 *
 * @returns {{file: string, summary: string|null, audience: 'global'|string[]|null}[]} 按清单顺序
 */
export function knowledgeRegistrations(projectRoot) {
  const root = extensionRoot(projectRoot);
  const bizManifest = path.join(root, ...BIZ_KNOWLEDGE_MANIFEST.split('/'));
  if (fs.existsSync(bizManifest)) {
    return readBizKnowledgeManifest(projectRoot, root, bizManifest);
  }
  const manifestPath = path.join(root, MANIFEST_NAME);
  const raw = readTextOrNull(manifestPath);
  if (raw === null) {
    if (fs.existsSync(path.join(root, 'devops', 'manifest.yaml'))) {
      return readBizKnowledgeManifest(projectRoot, root, bizManifest);
    }
    fail(`${relDisplay(projectRoot, manifestPath)}：读不到激活清单——知识只按这份清单登记的文件读取，清单读不到就派生不出任何知识`);
  }
  let manifest;
  try {
    manifest = parseYaml(raw);
  } catch (e) {
    fail(`${relDisplay(projectRoot, manifestPath)}：激活清单解析失败（${e.message}）——清单按 YAML 读，解析失败不当作空清单`);
  }
  if (manifest?.kind === 'host' && fs.existsSync(path.join(root, 'devops', 'manifest.yaml'))) {
    return readBizKnowledgeManifest(projectRoot, root, bizManifest);
  }
  const declared = manifest?.provides?.knowledge;
  if (declared !== undefined && declared !== null && !Array.isArray(declared)) {
    fail(`${relDisplay(projectRoot, manifestPath)} 的 provides.knowledge 不是列表（读到 ${typeof declared}）——`
      + '这一条按列表逐行读激活的知识文件，整条不写表示这个仓还没配置知识；其他形状不当作「还没配置」');
  }
  return (Array.isArray(declared) ? declared : []).map((item) => {
    if (item && typeof item === 'object') {
      if (typeof item.path !== 'string' || !item.path.trim()) {
        fail(`${relDisplay(projectRoot, manifestPath)} 的 provides.knowledge 有一项对象登记缺 path：${JSON.stringify(item)}`);
      }
      return { file: item.path.replace(/\\/g, '/'), summary: item.summary ?? null, audience: item.audience ?? null };
    }
    return { file: String(item).replace(/\\/g, '/'), summary: null, audience: null };
  }).filter(item => item.file !== KNOWLEDGE_SKILL_ENTRY);
}

/**
 * 读激活清单并派生知识。
 *
 * **清单只有一份**（`provides.knowledge`）；「这个文件属于哪类」写在文件自己的
 * frontmatter `kind` 里。清单里再按类分一次组就成了两份，那意味着新增一个知识文件
 * 要在两处登记，改一处忘另一处就是静默漂移，而它们本来就是同一件事。
 *
 * 知识靠自己描述自己：frontmatter 的 `applies_when` 说何时读、回答什么，每份解析结果带上它
 * （`appliesWhen`），知识任务与审查据此把知识交给当前阶段；机制不点任何知识的名字。
 *
 * @returns {{facts: object[], constraints: object[], patterns: object[],
 *            entries: object[], prefixes: string[], patternIds: string[]}}
 * 每份解析结果带 `form` 与登记单元 `units`（分面是面名，上下篇是篇名，条目表是编号），下游只看解析结果。
 *
 * @throws 清单缺失 / 文件读不到 / kind、form 或 applies_when 缺失 / 组合不合法 / 声明与正文不符 / 条目表零行 / 角色未声明
 */
export function activeKnowledge(projectRoot) {
  const root = extensionRoot(projectRoot);
  const out = { facts: [], constraints: [], patterns: [] };
  const seen = new Set();
  // 不合协议的条目收齐再一次报：知识所有者升级机制之后要逐条改，不该改一条撞一条。
  const bad = [];
  for (const relPosix of knowledgeFiles(projectRoot)) {
    if (seen.has(relPosix)) { bad.push(`${relPosix} 在激活清单里重复登记——激活按清单逐项读文件，一个文件登记一次`); continue; }
    seen.add(relPosix);

    const abs = path.join(root, ...relPosix.split('/').filter(Boolean));
    const text = readTextOrNull(abs);
    if (text === null) { bad.push(`激活清单登记的文件读不到 —— ${relPosix}（知识只读清单登记的文件，登记了读不到按读取失败报，不当作空）`); continue; }

    const { frontmatter, body } = splitFrontmatter(text);
    let fm;
    try {
      fm = frontmatterOf(frontmatter);
    } catch (e) {
      if (!(e instanceof KnowledgeError)) throw e;
      bad.push(`${relPosix} 的 ${e.message}`);
      continue;
    }
    const kind = fmText(fm.kind);
    if (!kind) {
      bad.push(`${relPosix} 的 frontmatter 缺 kind —— 它决定这个文件按哪类知识解析，`
        + `不能靠目录或文件名去猜（可用：${KNOWLEDGE_KINDS.join(' / ')}）`);
      continue;
    }
    if (!KNOWLEDGE_KINDS.includes(kind)) {
      bad.push(`${relPosix} 的 kind="${kind}" 不在封闭集合里（知识三类：${KNOWLEDGE_KINDS.join(' / ')}，`
        + `写法见 ${PROTOCOL_DOC}）`);
      continue;
    }
    if (!fmText(fm.name)) {
      bad.push(`${relPosix} 的 frontmatter 缺 name —— 登记与引用都按它认这份知识（写法见 ${PROTOCOL_DOC}）`);
      continue;
    }
    const form = fmText(fm.form);
    if (!(FORMS[kind] ?? []).includes(form)) {
      bad.push(`${relPosix} ${form ? `的 kind: ${kind} 与 form: ${form} 不是合法组合` : '的 frontmatter 缺 form'}`
        + ` —— ${kind} 可用的形态：${FORMS[kind].join(' / ')}（四格见 ${PROTOCOL_DOC}）`);
      continue;
    }
    const raw = fm.applies_when;
    const appliesWhen = typeof raw === 'string' ? raw.trim() : '';
    if (!appliesWhen) {
      const got = raw === undefined || raw === null ? '的 frontmatter 缺 applies_when'
        : typeof raw === 'string' ? '的 applies_when 是空的' : `的 applies_when 不是文字（读到 ${typeof raw}）`;
      bad.push(`${relPosix} ${got} —— 用一句话写这份知识何时读、回答什么，`
        + `知识任务与审查按它把知识交给当前阶段（写法见 ${PROTOCOL_DOC}）`);
    }
    // 本文件的结构错误（条目表零行、缺角色等）记下后接着核下一份：维护者一轮看到全部问题。
    try {
      if (kind === 'constraints') {
        const c = parseConstraintFile(body, fm, relPosix, bad);
        out.constraints.push({ ...c, form, units: c.entries.map(e => e.id), appliesWhen });
      } else if (kind === 'patterns') out.patterns.push({ ...parsePatternFile(body, fm, relPosix, bad), form, appliesWhen });
      else out.facts.push({ ...parseFactFile(body, fm, relPosix, form, bad), form, appliesWhen });
    } catch (e) {
      if (!(e instanceof KnowledgeError)) throw e;
      bad.push(e.message);
    }
  }
  if (bad.length) fail(`知识不合协议（${bad.length} 处，每条写明所在文件）：\n  · ${bad.join('\n  · ')}`);

  // 不同文件可以有同编号的条目：判断与义务按「来源文件 + 单元」认，不按裸编号
  const entries = out.constraints.flatMap(c => c.entries);

  return {
    ...out,
    entries,
    prefixes: [...new Set(entries.map(e => e.prefix))],
    patternIds: out.patterns.map(p => p.id),
  };
}

/**
 * 知识层自检 —— 结构级边界，不判内容对错（那是人和 verifier 的事）。
 *
 * 扫描面是**全部激活文件**，四项判据全部从激活清单与目录结构派生：
 *   1. 规约不携带工程实现事实（源码路径/文件名归项目知识）；
 *   2. 任一知识文件不含阶段消费矩阵（阶段路由归各阶段自己的规则）；
 *   3. 项目知识不含在册规约编号（时机与要求归规约，facts 只写有什么、在哪）；
 *   4. 任一知识文件不指向机制（manifest、hooks/skills/rules 这类目录）——知识是给模型
 *      实现需求用的，维护坐标不进知识。
 *
 * 不做模式基线守恒：那要在机制层存一份模式正文的副本，副本就是第二份真源；归发布清单。
 *
 * @returns {string[]} 问题清单；空数组表示通过
 */
export function selfCheck(projectRoot, knowledge) {
  const problems = [];
  const root = extensionRoot(projectRoot);
  const readRel = rel => readTextOrNull(path.join(root, ...rel.split('/'))) ?? '';
  const allFiles = [
    ...knowledge.constraints, ...knowledge.facts, ...knowledge.patterns,
  ].map(k => k.file);

  // 1. 规约不得携带目标工程实现事实：源码路径与源文件名一律归项目知识
  const implPathRe = /[\w./-]+\.(ets|ts|js|json5)\b/;
  for (const c of knowledge.constraints) {
    lines(readRel(c.file)).forEach((line, i) => {
      const m = line.match(implPathRe);
      if (m) {
        problems.push(`${c.file}:${i + 1} 规约携带工程实现事实「${m[0]}」`
          + '——自检按源码路径与文件名（.ets / .ts / .js / .json5）判；源码位置归项目知识，规约写要求与时机');
      }
    });
  }

  // 2. 知识不维护阶段消费路由：任一知识文件的表格行里不得出现阶段矩阵
  const phaseWords = ['spec', 'plan', 'coding', 'review', 'testing'];
  for (const file of allFiles) {
    for (const line of lines(readRel(file))) {
      if (!line.trim().startsWith('|')) continue;
      const hit = phaseWords.filter(w => line.toLowerCase().includes(w));
      if (hit.length >= 3) {
        problems.push(`${file} 出现阶段消费矩阵（表头含 ${hit.join('/')}）`
          + '——自检把同时含三个及以上阶段名的表格行认作阶段矩阵；阶段路由归各阶段自己的规则，知识不维护');
        break;
      }
    }
  }

  // 3. 项目知识不含在册规约编号：facts 只答有什么、在哪，时机与要求归规约
  const entryIds = new Set(knowledge.entries.map(e => e.id));
  const anyIdRe = /\b[A-Z][A-Z0-9]{1,7}-\d{2}\b/g;
  for (const f of knowledge.facts) {
    lines(readRel(f.file)).forEach((line, i) => {
      for (const m of line.matchAll(anyIdRe)) {
        if (entryIds.has(m[0])) {
          problems.push(`${f.file}:${i + 1} 项目知识引用规约条目「${m[0]}」`
            + '——时机与要求归规约，facts 只写有什么、在哪');
        }
      }
    });
  }

  // 4. 知识不指向机制：机制目录从 base/ 子目录与扩展根除 knowledge/adapters/base/devops 外的目录实取，加 manifest / package-manifest
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  let subDirs = [];
  let hasBase = false;
  try {
    const top = fs.readdirSync(root, { withFileTypes: true }).filter(d => d.isDirectory() && !d.name.startsWith('.')).map(d => d.name);
    const devBase = path.join(root, 'devops', 'base');
    hasBase = top.includes('base') || fs.existsSync(devBase);
    subDirs = top.filter(n => !['knowledge', 'adapters', 'base', 'devops'].includes(n));
    for (const bd of [path.join(root, 'base'), devBase]) {
      if (fs.existsSync(bd)) {
        subDirs.push(...fs.readdirSync(bd, { withFileTypes: true })
          .filter(d => d.isDirectory() && !d.name.startsWith('.')).map(d => d.name));
      }
    }
  } catch { /* 扩展根读不到时本项无从判，前面的激活读取已经出声 */ }
  const parts = ['package-manifest\\.yaml', esc(MANIFEST_NAME)];
  if (subDirs.length) parts.unshift(`(?:^|[\\s(\`/])(?:${[...new Set(subDirs)].map(esc).join('|')})/`);
  if (hasBase) parts.unshift('(?:^|[\\s(`]|extensions/)base/');
  const mechanismRe = new RegExp(parts.join('|'));
  for (const file of allFiles) {
    lines(readRel(file)).forEach((line, i) => {
      const m = line.match(mechanismRe);
      if (m) {
        problems.push(`${file}:${i + 1} 知识指向机制「${m[0].trim()}」`
          + '——自检把扩展根下 knowledge/ 以外的一级目录与 manifest.yaml 认作机制坐标；维护坐标不进知识，知识只写给模型实现需求用的内容');
      }
    });
  }

  return problems;
}

/**
 * 激活知识及其自述用途，外加读写规则的位置：审查任务用这一段。
 * 只渲染已有对象，不按任何知识名字分支。
 */
export function knowledgeGuide(projectRoot, knowledge) {
  const at = rel => `\`${relDisplay(projectRoot, path.join(extensionRoot(projectRoot), rel))}\``;
  const all = [...(knowledge?.facts ?? []), ...(knowledge?.constraints ?? []), ...(knowledge?.patterns ?? [])];
  return [`知识的读写规则见 ${at(PROTOCOL_DOC)}。激活的知识与各自用途（按当前需求选读）：`, '',
    ...(all.length ? all.map(k => `- ${at(k.file)} —— ${k.appliesWhen.replace(/\n/g, '\n  ')}`) : ['- （激活清单为空）'])];
}
