/** 知识发现与适配共享登记和头部解析。正文结构问题在适配时集中报告。 */
import { spawnSync } from 'node:child_process';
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
const HALVES = ['上篇', '下篇'];

/** 处置列以此开头的条目是纯评审动作：不产生代码要求。 */
const REVIEW_ACTION_MARK = '（评审动作）';

/** 强制力值域：未满足时怎么处理——红线阻断不许豁免，基线可豁免须补偿，建议可不做。 */
const FORCES = ['红线', '基线', '建议'];

/** 执行体值域：证据从哪来。验证列写成若干段「<执行体>：<怎么验>」，各段共同必需。 */
const EXECUTORS = ['模型', '构建', '实机', '人工'];

/** 探针列的前缀：知识作者声明「这个形态本身就是要求」。不带它的探针只是取证线索。 */
const BLOCKING_MARK = '阻断：';

class KnowledgeError extends Error {
  constructor(message, category = null) {
    super(message);
    if (category) this.category = category;
  }
}

function fail(msg, category = null) {
  throw new KnowledgeError(msg, category);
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
function frontmatterOf(fm, projectRoot = null) {
  let value;
  try {
    value = parseYaml(fm, projectRoot ? { projectRoot } : undefined);
  } catch (e) {
    if (e?.category === 'environment') fail(e.message, 'environment');
    if (e?.category === 'syntax' || e?.name === 'YAMLParseError') {
      fail(`frontmatter 不是合法 YAML（${e.message.split(/\r?\n/)[0]}）——frontmatter 按 YAML 读成映射，kind、form、name、applies_when 从中取值`, 'syntax');
    }
    throw e;
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) fail('frontmatter 读出来不是「键: 值」映射——kind、form、name、applies_when 按键从这个映射取值');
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
 * 抽出表头含全部关键词的 Markdown 表，按列名定位单元格。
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

/** 支持的四种探针形态。 */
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
      + `——两篇各一个一级标题`);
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

/** 两处知识的目录，相对扩展根：企业的随完整包受管，项目的归宿主。清单都在各自目录的 manifest.yaml。 */
export const KNOWLEDGE_SOURCES = { enterprise: 'devops/adapters/knowledge', project: 'devops/knowledge' };
const ADAPTATION_FIELDS = ['adapted_for', 'reviewed_knowledge_digest', 'reviewed_enterprise_digest'];
const PKG_VERSION_RE = /^\d+(?:\.\d+)+(?:-rc\.[1-9]\d*)?$/;
const DIGEST_RE = /^sha256:[a-f0-9]{16}$/;

/** 扩展版本形态：数字版本，可带 `-rc.N`。 */
export const isPackageVersion = value => typeof value === 'string' && PKG_VERSION_RE.test(value);

export const knowledgeManifestPath = (projectRoot, source) => path.join(extensionRoot(projectRoot), ...KNOWLEDGE_SOURCES[source].split('/'), 'manifest.yaml');

/**
 * 读一处清单的登记项与适配字段，不读正文。清单本身读不出就抛错。
 * 传了 `issues` 时单项问题逐项收进去，其余照常返回。
 */
export function parseKnowledgeManifest(projectRoot, source, issues = null) {
  const manifestPath = knowledgeManifestPath(projectRoot, source);
  const disp = relDisplay(projectRoot, manifestPath);
  const raw = readTextOrNull(manifestPath);
  if (raw === null) fail(`${disp}：读不到知识清单`);
  let doc;
  try { doc = parseYaml(raw, { filePath: manifestPath, projectRoot }); } catch (e) {
    if (e?.category === 'environment') fail(e.message, 'environment');
    fail(`${disp}：知识清单解析失败（${e.message}）——解析失败不当作空清单`, e?.category ?? 'syntax');
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || !Array.isArray(doc.entries)) {
    fail(`${disp} 须为对象且含 entries 列表（每项 {path, enabled}）`);
  }
  const allowed = ['entries', ...(source === 'project' ? ADAPTATION_FIELDS : [])];
  const alien = Object.keys(doc).filter(k => !allowed.includes(k));
  if (alien.length) fail(`${disp} 不允许字段 ${alien.join('、')}（只支持 ${allowed.join('、')}）`);
  if (doc.adapted_for !== undefined && !isPackageVersion(doc.adapted_for)) {
    fail(`${disp} 的 adapted_for 须为有效版本字符串（如 "1.0.0" 或 "1.0.0-rc.1"），读到 ${JSON.stringify(doc.adapted_for)}`);
  }
  for (const key of ADAPTATION_FIELDS.slice(1)) {
    if (doc[key] !== undefined && !DIGEST_RE.test(String(doc[key]))) {
      fail(`${disp} 的 ${key} 须为 sha256:<16位小写十六进制>，读到 ${JSON.stringify(doc[key])}`);
    }
  }
  const dir = path.dirname(manifestPath);
  const seen = new Set();
  const entries = [];
  const register = (item, idx) => {
    if (typeof item?.path !== 'string' || typeof item.enabled !== 'boolean') {
      fail(`${disp} 第 ${idx + 1} 项须为 {path: 字符串, enabled: true/false}，读到 ${JSON.stringify(item)}`);
    }
    const norm = item.path.trim().replace(/\\/g, '/').replace(/^\.\//, '');
    if (!norm || norm.startsWith('/') || /^[A-Za-z]:/.test(norm) || norm.split('/').includes('..') || !norm.endsWith('.md')) {
      fail(`${disp} 第 ${idx + 1} 项路径非法「${item.path}」——须为清单同目录下的普通 Markdown 相对路径`);
    }
    if (seen.has(norm.toLowerCase())) fail(`${disp} 重复登记路径「${norm}」`);
    seen.add(norm.toLowerCase());
    const abs = path.join(dir, ...norm.split('/'));
    if (item.enabled && fs.existsSync(abs)) {
      const st = fs.lstatSync(abs);
      if (st.isSymbolicLink() || !st.isFile()) fail(`${disp} 启用的「${norm}」不是普通文件（拒绝链接或目录）`);
      if (!fs.realpathSync(abs).startsWith(`${fs.realpathSync(dir)}${path.sep}`)) fail(`${disp} 启用的「${norm}」越出知识目录`);
    }
    entries.push({ path: norm, file: `${KNOWLEDGE_SOURCES[source]}/${norm}`, enabled: item.enabled });
  };
  doc.entries.forEach((item, idx) => {
    try { register(item, idx); } catch (error) {
      if (!issues) throw error;
      issues.push({ path: disp, code: 'invalid_entry', message: error.message });
    }
  });
  return { entries, ...Object.fromEntries(ADAPTATION_FIELDS.map(k => [k, doc[k] ?? null])) };
}

/**
 * 项目知识目录里清单以外的原件，和版本库是否仍跟踪清单。
 * 清单不在而两者有其一，就是采用过以后丢了，不是从未建立。以 `.` 开头的文件和目录不算原件。
 */
export function projectKnowledgeRemains(projectRoot) {
  const manifest = knowledgeManifestPath(projectRoot, 'project');
  const dir = path.dirname(manifest);
  const walk = (at, prefix) => (fs.existsSync(at) ? fs.readdirSync(at, { withFileTypes: true }) : [])
    .filter(e => !e.name.startsWith('.'))
    .flatMap(e => (e.isDirectory() ? walk(path.join(at, e.name), `${prefix}${e.name}/`) : [`${prefix}${e.name}`]));
  const git = spawnSync('git', ['-C', projectRoot, 'ls-files', '--error-unmatch', '--', relDisplay(projectRoot, manifest)], { encoding: 'utf8' });
  return { files: walk(dir, '').filter(p => p !== 'manifest.yaml'), tracked: git.status === 0 };
}

/** 发现与完整适配共读一个头部。正文约束只在适配自检解析。 */
export function knowledgeSource(root, file, projectRoot = null) {
  const text = readTextOrNull(path.join(root, file));
  if (text === null) fail(file + ' 启用的文件不存在或读不到，请核清单路径与权限');
  const { frontmatter, body } = splitFrontmatter(text);
  let fm;
  try { fm = frontmatterOf(frontmatter, projectRoot); }
  catch (error) {
    if (error?.category === 'environment') fail(error.message, 'environment');
    fail(file + ' 的 ' + error.message, error?.category ?? null);
  }
  const kind = fmText(fm.kind), form = fmText(fm.form);
  if (!KNOWLEDGE_KINDS.includes(kind)) fail(file + ' 的 kind 缺失或不支持 ' + kind);
  if (!FORMS[kind].includes(form)) fail(file + ' 的 kind 与 form 不匹配 ' + kind + '/' + form);
  if (!fmText(fm.name)) fail(file + ' 的 frontmatter 缺 name');
  const appliesWhen = typeof fm.applies_when === 'string' ? fm.applies_when.trim() : '';
  if (!appliesWhen) fail(file + ' 的 applies_when 应写明适用条件');
  return { fm, body, kind, form, appliesWhen };
}

/**
 * 适配自查：把一处已启用原件按类型完整解析，返回可读项、清单与全部问题。
 * 正文指向插件机制目录也算问题：知识只写业务实现需要的内容。
 */
export function activeKnowledge(projectRoot, source) {
  const out = { facts: [], constraints: [], patterns: [], manifest: null, problems: [] };
  const bad = out.problems, issues = [];
  try { out.manifest = parseKnowledgeManifest(projectRoot, source, issues); } catch (error) {
    if (!(error instanceof KnowledgeError)) throw error;
    return { ...out, problems: [error.message] };
  }
  bad.push(...issues.map(i => i.message));
  const root = extensionRoot(projectRoot);
  const mechanism = [`${relDisplay(projectRoot, root)}/devops/base/`, '<ext>/devops/base/'];
  for (const { file } of out.manifest.entries.filter(e => e.enabled)) {
    try {
      const { fm, body, kind, form, appliesWhen } = knowledgeSource(root, file, projectRoot);
      const hit = mechanism.find(s => body.includes(s));
      if (hit) bad.push(`${file} 指向插件机制目录 ${hit}——知识只写业务实现需要的内容`);
      if (kind === 'constraints') {
        const c = parseConstraintFile(body, fm, file, bad);
        out.constraints.push({ ...c, kind, form, units: c.entries.map(e => e.id), appliesWhen });
      } else if (kind === 'patterns') out.patterns.push({ ...parsePatternFile(body, fm, file, bad), kind, form, appliesWhen });
      else out.facts.push({ ...parseFactFile(body, fm, file, form, bad), kind, form, appliesWhen });
    } catch (error) {
      if (!(error instanceof KnowledgeError)) throw error;
      bad.push(error.message);
    }
  }
  return out;
}
