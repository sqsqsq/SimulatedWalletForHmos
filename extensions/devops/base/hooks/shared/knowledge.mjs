/** 知识发现与适配共享登记和头部解析。正文结构问题在适配时集中报告。 */
import crypto from 'node:crypto';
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

function writingGuide(projectRoot) {
  return relDisplay(projectRoot,path.join(extensionRoot(projectRoot),'devops/base/skills/story-adaptation/reference/knowledge-adaptation.md'));
}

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
  const notesAt = body.match(/^(#+)\s*落法附注\s*$/m);
  if (notesAt) {
    const notesLevel = notesAt[1].length;
    let append = null;
    for (const line of lines(body.slice(notesAt.index + notesAt[0].length))) {
      const hm = /^(#+)\s/.exec(line);
      if (hm) {
        if (hm[1].length <= notesLevel) break;
        append = null;
        continue;
      }
      if (!line.trim()) continue;
      const item = line.match(/^-\s+(.*)$/);
      if (!item) { if (append) append(line.trim().replace(/^[-*]\s+/, '')); continue; }
      const head = item[1].match(/^\*\*([A-Z][A-Z0-9]{1,7}-\d{2})(?:\s+([^*]+?))?\*\*\s*[：:]?\s*(.*)$/);
      if (head) {
        const id = head[1];
        if (!entries.some(e => e.id === id)) bad.push(`${rel} 的落法附注里有「${id}」，条目表里没有这个编号——以 **<编号>** 起头的附注项附在同编号条目上送达`);
        const sub = (head[2] ?? '').trim();
        const bodyText = head[3].trim();
        const piece = sub ? (bodyText ? `${sub}：${bodyText}` : sub) : bodyText;
        noteOf.set(id, noteOf.has(id) ? `${noteOf.get(id)}；${piece}` : piece);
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

/**
 * 读激活清单，返回登记的知识文件路径。
 * 清单必须可读且形状正确；`entries` 缺省或为空列表时返回空数组，存在性由各消费者分别校验。
 *
 * @returns {string[]} 相对扩展根的 POSIX 斜杠路径，按清单顺序
 */
function knowledgeFiles(projectRoot) {
  return knowledgeRegistrations(projectRoot).map(r => r.file);
}

/** 业务知识清单相对扩展根的路径（`devops/knowledge/manifest.yaml`）。 */
export const BIZ_KNOWLEDGE_MANIFEST = 'devops/knowledge/manifest.yaml';
const PKG_VERSION_RE = /^(\d+(?:\.\d+)+)(?:-rc\.([1-9]\d*))?$/;
const BIZ_DIGEST_RE = /^sha256:[a-f0-9]{16}$/;
const UTF8_STRICT = new TextDecoder('utf-8', { fatal: true });

/** 解析数字扩展版本或 `-rc.N` 联验版本；非法格式返回 null。 */
export function parsePackageVersion(value) {
  if (typeof value !== 'string') return null;
  const m = PKG_VERSION_RE.exec(value);
  return m ? { core: m[1].split('.').map(Number), rc: m[2] ? Number(m[2]) : null } : null;
}

function classifyBizEntryIssue(targetPath, error) {
  if (error?.category === 'environment') {
    return { path: targetPath, code: 'yaml_parser_unavailable', category: 'environment', owner: 'environment', message: error.message };
  }
  if (error?.category === 'syntax') {
    return { path: targetPath, code: 'yaml_syntax_error', category: 'syntax', owner: 'knowledge_author', message: error.message };
  }
  return { path: targetPath, code: error?.code ?? 'knowledge_unavailable', category: error?.category ?? 'content', message: error.message };
}

/**
 * 计算当前业务知识清单与已启用知识正文的确定性集合指纹（中性域分隔符；缺失或不可读文件显式抛错，绝不以空串静默参算）。
 */
export function computeEnabledKnowledgeDigest(extRootDir, entries) {
  const h = crypto.createHash('sha256');
  h.update('devops-knowledge-digest-v1\0');
  for (const e of entries ?? []) {
    const norm = String(e?.path ?? e?.file ?? '').replace(/\\/g, '/');
    const enabled = Boolean(e?.enabled);
    h.update(`${enabled ? '1' : '0'}:${norm}\0`);
    if (enabled) {
      const relFile = String(e?.file ?? `devops/knowledge/${norm}`).replace(/\\/g, '/');
      const abs = path.join(extRootDir, ...relFile.split('/'));
      if (!fs.existsSync(abs)) {
        fail(`已启用业务知识文件缺失，无法计算知识摘要：${relFile}`);
      }
      const st = fs.lstatSync(abs);
      if (st.isSymbolicLink() || !st.isFile()) {
        fail(`已启用业务知识文件不是普通文件，无法计算知识摘要：${relFile}`);
      }
      const buf = fs.readFileSync(abs);
      if (!buf.length || buf.includes(0)) {
        fail(`已启用业务知识文件为空或含二进制字节，无法计算知识摘要：${relFile}`);
      }
      let decoded;
      try { decoded = UTF8_STRICT.decode(buf); }
      catch { fail(`已启用业务知识文件不是有效 UTF-8 文本，无法计算知识摘要：${relFile}`); }
      if (!decoded.trim()) {
        fail(`已启用业务知识文件内容为空白，无法计算知识摘要：${relFile}`);
      }
      h.update(decoded.replace(/\r\n/g, '\n')).update('\0');
    }
  }
  return `sha256:${h.digest('hex').slice(0, 16)}`;
}

export function parseBizKnowledgeManifest(projectRoot, root = extensionRoot(projectRoot), manifestPath = path.join(root, ...BIZ_KNOWLEDGE_MANIFEST.split('/')), issues = null) {
  const raw = readTextOrNull(manifestPath);
  if (raw === null) {
    fail(`${relDisplay(projectRoot, manifestPath)}：读不到业务知识清单——请先运行 story adapt 建立或迁移业务知识清单`);
  }
  let doc;
  try { doc = parseYaml(raw, { filePath: manifestPath, projectRoot }); } catch (e) {
    if (e?.category === 'environment') fail(e.message, 'environment');
    fail(`${relDisplay(projectRoot, manifestPath)}：业务知识清单解析失败（${e.message}）——清单按 YAML 读，解析失败不当作空清单`, e?.category ?? 'syntax');
  }
  if (!doc || typeof doc !== 'object' || Array.isArray(doc) || !Array.isArray(doc.entries)) {
    fail(`${relDisplay(projectRoot, manifestPath)} 须为对象且含 entries 列表（每项 {path, enabled}）`);
  }
  const disp = relDisplay(projectRoot, manifestPath);
  if (doc.adapted_for !== undefined && !parsePackageVersion(doc.adapted_for)) {
    fail(`${disp} 的 adapted_for 须为有效版本字符串（如 "1.0.0" 或 "1.0.0-rc.1"），读到 ${JSON.stringify(doc.adapted_for)}`);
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
  function register(item, idx) {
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
    const relFile = `devops/knowledge/${norm}`;
    if (item.enabled) {
      const abs = path.join(knowRoot, ...norm.split('/'));
      const itemDisp = relDisplay(projectRoot, abs);
      if (!fs.existsSync(abs)) {
        const err = new Error(`${disp} 启用的「${norm}」不存在（${itemDisp}）`);
        err.targetPath = itemDisp;
        throw err;
      }
      const st = fs.lstatSync(abs);
      if (st.isSymbolicLink() || !st.isFile()) {
        const err = new Error(`${disp} 启用的「${norm}」不是普通文件（拒绝链接或目录）`);
        err.targetPath = itemDisp;
        throw err;
      }
      const realKnow = fs.realpathSync(knowRoot);
      const realAbs = fs.realpathSync(abs);
      const cmp = p => (process.platform === 'win32' ? p.toLowerCase() : p);
      if (!cmp(realAbs).startsWith(`${cmp(realKnow)}${path.sep}`)) {
        const err = new Error(`${disp} 启用的「${norm}」越出知识树目录`);
        err.targetPath = itemDisp;
        throw err;
      }
      const buf = fs.readFileSync(abs);
      if (!buf.length || buf.includes(0)) {
        const err = new Error(`${disp} 启用的「${norm}」为空文件或含二进制字节`);
        err.targetPath = itemDisp;
        throw err;
      }
      let decoded;
      try { decoded = UTF8_STRICT.decode(buf); }
      catch {
        const err = new Error(`${disp} 启用的「${norm}」不是有效 UTF-8 文本`);
        err.targetPath = itemDisp;
        throw err;
      }
      if (!decoded.trim()) {
        const err = new Error(`${disp} 启用的「${norm}」内容为空白`);
        err.targetPath = itemDisp;
        throw err;
      }
      try {
        knowledgeSource(root, relFile, projectRoot);
      } catch (headerErr) {
        headerErr.targetPath = itemDisp;
        throw headerErr;
      }
    }
    out.push({ path: norm, file: relFile, enabled: item.enabled });
  }
  for (const [idx, item] of doc.entries.entries()) {
    try { register(item, idx); }
    catch (error) {
      if (!issues) throw error;
      issues.push(classifyBizEntryIssue(error?.targetPath ?? disp, error));
    }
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
    .map(e => ({ file: e.file, summary: null, audience: null }));
}

/**
 * 激活清单的每一行：按业务知识清单 `devops/knowledge/manifest.yaml`（`entries: [{path, enabled}]`）读取。
 *
 * @returns {{file: string, summary: string|null, audience: 'global'|string[]|null}[]} 按清单顺序
 */
function knowledgeRegistrations(projectRoot) {
  const root = extensionRoot(projectRoot);
  const bizManifest = path.join(root, ...BIZ_KNOWLEDGE_MANIFEST.split('/'));
  if (fs.existsSync(bizManifest)) return readBizKnowledgeManifest(projectRoot, root, bizManifest);
  const manifestPath = path.join(root, MANIFEST_NAME);
  const raw = readTextOrNull(manifestPath);
  if (raw === null) {
    if (fs.existsSync(path.join(root, 'devops', 'manifest.yaml'))) return readBizKnowledgeManifest(projectRoot, root, bizManifest);
    fail(`${relDisplay(projectRoot, manifestPath)}：读不到激活清单——业务知识只按 devops/knowledge/manifest.yaml 读取`);
  }
  let manifest;
  try { manifest = parseYaml(raw, { filePath: manifestPath, projectRoot }); } catch (e) {
    if (e?.category === 'environment') fail(e.message, 'environment');
    fail(`${relDisplay(projectRoot, manifestPath)}：激活清单解析失败（${e.message}）——清单按 YAML 读，解析失败不当作空清单`, e?.category ?? 'syntax');
  }
  if (manifest?.kind === 'host' && fs.existsSync(path.join(root, 'devops', 'manifest.yaml'))) {
    return readBizKnowledgeManifest(projectRoot, root, bizManifest);
  }
  fail(`${relDisplay(projectRoot, manifestPath)}：不支持当前根清单格式——业务知识唯一真源为 devops/knowledge/manifest.yaml，请先运行 story adapt 迁移`);
}

/** 纯内存解析单份知识文本（零读盘，复用条目/分篇/分面语义、完整 H1–H6 标题层级与末尾例外/附注定位）。 */
export function parseKnowledgeText(text, rel = '', projectRoot = null) {
  const raw = String(text ?? '').replace(/^\uFEFF/, '');
  const { frontmatter, body } = splitFrontmatter(raw);
  const issues = [];
  let fm;
  try { fm = frontmatter ? frontmatterOf(frontmatter, projectRoot) : null; }
  catch (error) {
    return { ok: false, error: String(error?.message ?? error), headings: [], entries: [], units: [], tail_exceptions: [], issues: [String(error?.message ?? error)] };
  }
  const headings = [];
  let inFence = false;
  let fenceChar = '';
  for (const line of lines(body)) {
    const trimmed = line.trim();
    const fence = /^(`{3,}|~{3,})/.exec(trimmed);
    if (fence) {
      if (!inFence) { inFence = true; fenceChar = fence[1][0]; }
      else if (trimmed.startsWith(fenceChar.repeat(3))) { inFence = false; fenceChar = ''; }
      continue;
    }
    if (inFence) continue;
    const hm = /^(#{1,6})\s+(.+?)\s*#*\s*$/.exec(trimmed);
    if (hm) headings.push({ level: hm[1].length, text: hm[2].trim() });
  }
  if (!fm) {
    return { ok: false, error: '缺少 YAML frontmatter', headings, entries: [], units: [], tail_exceptions: [], issues: ['缺少 YAML frontmatter'] };
  }
  const kind = fmText(fm.kind), form = fmText(fm.form), name = fmText(fm.name);
  const appliesWhen = typeof fm.applies_when === 'string' ? fm.applies_when.trim() : '';
  if (!KNOWLEDGE_KINDS.includes(kind)) issues.push(`${rel} kind 缺失或不支持 ${kind}`);
  if (KNOWLEDGE_KINDS.includes(kind) && !FORMS[kind].includes(form)) issues.push(`${rel} kind/form 不匹配 ${kind}/${form}`);
  let entries = [];
  let units = [];
  let generalNotes = [];
  let roles = [];
  if (!issues.length) {
    try {
      if (kind === 'constraints') {
        const parsed = parseConstraintFile(body, fm, rel, issues);
        entries = parsed.entries.map(e => ({
          id: e.id, force: e.force, constraint: e.constraint, when: e.when,
          reviewAction: e.reviewAction, executors: e.executors, note: e.note || '',
        }));
        units = entries.map(e => e.id);
        generalNotes = parsed.general ?? [];
      } else if (kind === 'patterns') {
        const parsed = parsePatternFile(body, fm, rel, issues);
        units = parsed.units ?? [];
        roles = parsed.roles ?? [];
      } else {
        const parsed = parseFactFile(body, fm, rel, form, issues);
        units = parsed.units ?? [];
      }
    } catch (error) {
      issues.push(String(error?.message ?? error));
    }
  }
  const tailRe = /(?:落法附注|附注|例外|不该用|反模式|边界|豁免|禁忌|注意)/;
  const tailHeadings = headings.filter(h => tailRe.test(h.text)).map(h => h.text);
  const tailExceptions = [
    ...entries.filter(e => e.note).map(e => ({ anchor: '落法附注', item: e.id, summary: e.note })),
    ...generalNotes.map(g => ({ anchor: '落法附注', item: null, summary: g })),
  ];
  for (const th of tailHeadings) {
    if (!tailExceptions.some(t => t.anchor === th)) {
      tailExceptions.push({ anchor: th, item: null, summary: `见「#${th}」节` });
    }
  }
  return {
    ok: issues.length === 0,
    name: name || null,
    kind: kind || null,
    form: form || null,
    applies_when: appliesWhen || null,
    headings,
    deep_headings: headings.filter(h => h.level >= 3).map(h => ({ level: h.level, text: h.text })),
    entries,
    units,
    roles,
    tail_exceptions: tailExceptions,
    issues,
  };
}

/** 发现与完整适配共读一个头部。正文约束只在适配自检解析。 */
export function knowledgeSource(root, file, projectRoot = null) {
  const text = readTextOrNull(path.join(root, file));
  if (text === null) fail(file + ' 文件读不到，请核清单路径与权限');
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
 * 读激活清单并派生三类知识（`facts` / `constraints` / `patterns`），
 * 每份解析结果带 `form`、`units` 与 `appliesWhen`。
 *
 * @returns {{facts: object[], constraints: object[], patterns: object[],
 *            entries: object[], prefixes: string[], patternIds: string[]}}
 * @throws 清单缺失 / 文件读不到 / kind、form 或 applies_when 缺失 / 组合不合法 / 声明与正文不符 / 条目表零行 / 角色未声明
 */
export function activeKnowledge(projectRoot) {
  const root = extensionRoot(projectRoot);
  const out = { facts: [], constraints: [], patterns: [] };
  const bad = [];
  for (const relPosix of knowledgeFiles(projectRoot)) {
    let source;
    try { source = knowledgeSource(root, relPosix, projectRoot); }
    catch (error) { bad.push(error.message); continue; }
    const { fm, body, kind, form, appliesWhen } = source;
    try {
      if (kind === 'constraints') {
        const c = parseConstraintFile(body, fm, relPosix, bad);
        out.constraints.push({ ...c, kind, form, units: c.entries.map(e => e.id), appliesWhen });
      } else if (kind === 'patterns') out.patterns.push({ ...parsePatternFile(body, fm, relPosix, bad), kind, form, appliesWhen });
      else out.facts.push({ ...parseFactFile(body, fm, relPosix, form, bad), kind, form, appliesWhen });
    } catch (e) {
      if (!(e instanceof KnowledgeError)) throw e;
      bad.push(e.message);
    }
  }
  if (bad.length) fail(`按 ${writingGuide(projectRoot)} 的四类成品修复。知识不合协议（${bad.length} 处，每条写明所在文件）：\n  · ${bad.join('\n  · ')}`);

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
 * 知识层结构自检：仅核可机械判定的边界，语义与上下文归属由知识作者与独立读者判断。
 *   1. 声明知识调用阶段的路由矩阵（表头含多个阶段列且表内映射在册知识标识/路径）；
 *   2. 项目事实（facts）不得引用在册规约编号；
 *   3. 知识不得引用本插件真实存在的机制路径或插件清单。
 *
 * @returns {string[]} 问题清单；空数组表示通过
 */
export function selfCheck(projectRoot, knowledge) {
  const problems = [];
  const root = extensionRoot(projectRoot);
  const extRel = relDisplay(projectRoot, root).replace(/^\/+|\/+$/g, '');
  const readRel = rel => readTextOrNull(path.join(root, ...rel.split('/'))) ?? '';
  const allFiles = [
    ...knowledge.constraints, ...knowledge.facts, ...knowledge.patterns,
  ].map(k => k.file);

  // 1. 知识不维护调用阶段路由矩阵：仅当表格明确以多个阶段作独立列头，且行首主体格指向在册知识标识/路径并在阶段列给出路由加载标记时判定；
  //    一般项目职责表或普通说明表格交由独立读者判断，不按阶段词数量加整行子串硬判。
  const phaseWordRe = /^\s*(?:`?)(spec|plan|coding|review|testing)(?:`?)\s*$/i;
  const routingCellRe = /^(?:必读|加载|调用|读取|适用|核对|查阅|必须|可选|选读|跳过|不读|否|无|✓|√|✔|×|✗|yes|no|y|n|true|false|-|—|N\/A)$/i;
  const knowledgeIds = new Set([
    ...knowledge.constraints.map(k => k.name),
    ...knowledge.facts.map(k => k.name),
    ...knowledge.patterns.map(k => k.name),
    ...allFiles,
    ...allFiles.map(f => path.posix.basename(f)),
    ...allFiles.map(f => path.posix.basename(f, '.md')),
  ].filter(Boolean).map(s => String(s).toLowerCase()));
  const splitRowCells = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  for (const file of allFiles) {
    const fileLines = lines(readRel(file));
    for (let i = 0; i < fileLines.length; i += 1) {
      const line = fileLines[i].trim();
      if (!line.startsWith('|')) continue;
      const sepLine = (fileLines[i + 1] ?? '').trim();
      if (!/^\|[\s|:-]+\|$/.test(sepLine)) continue;
      const headers = splitRowCells(line);
      const phaseColIndices = [];
      const phaseColNames = [];
      headers.forEach((cell, idx) => {
        const m = phaseWordRe.exec(cell);
        if (m) {
          phaseColIndices.push(idx);
          phaseColNames.push(m[1].toLowerCase());
        }
      });
      if (phaseColIndices.length < 3) continue;
      const nonPhaseIndices = headers.map((_, idx) => idx).filter(idx => !phaseColIndices.includes(idx));
      if (!nonPhaseIndices.length) continue;
      let isRoutingMatrix = false;
      for (let j = i + 2; j < fileLines.length && fileLines[j].trim().startsWith('|'); j += 1) {
        const cells = splitRowCells(fileLines[j]);
        const subjectMatchesKnowledge = nonPhaseIndices.some(idx => {
          const raw = (cells[idx] ?? '').replace(/[`*'"]/g, '').trim();
          const linkTarget = /\[[^\]]*\]\(([^)]+)\)/.exec(cells[idx] ?? '')?.[1]?.trim() ?? '';
          const candidates = [raw, linkTarget, path.posix.basename(raw), path.posix.basename(raw, '.md')].filter(Boolean);
          return candidates.some(c => knowledgeIds.has(c.toLowerCase()));
        });
        if (!subjectMatchesKnowledge) continue;
        const routingHits = phaseColIndices.filter(idx => routingCellRe.test((cells[idx] ?? '').replace(/[`*]/g, '').trim()));
        if (routingHits.length >= 2) {
          isRoutingMatrix = true;
          break;
        }
      }
      if (isRoutingMatrix) {
        problems.push(`${file} 出现阶段消费路由矩阵（阶段列 ${phaseColNames.join('/')} 映射在册知识）：调用时机归各阶段规则，知识不维护阶段矩阵`);
        break;
      }
    }
  }

  // 2. 项目知识不含在册规约编号：facts 只写有什么、在哪，时机与要求归规约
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

  // 3. 知识不指向本插件真实机制坐标：仅按当前安装根实际存在的机制目录/文件与插件清单判定，避免误拦项目自身的 src/hooks/ 等路径
  let mechTopDirs = new Set();
  try {
    const top = fs.readdirSync(root, { withFileTypes: true }).filter(d => d.isDirectory() && !d.name.startsWith('.')).map(d => d.name);
    for (const n of top) {
      if (!['knowledge', 'adapters', 'base', 'devops'].includes(n)) mechTopDirs.add(n);
    }
  } catch {}
  const resolvesToPluginMechanism = (rawToken) => {
    const clean = rawToken.replace(/^[`('"]+|[`)'",.;:，。；：]+$/g, '').replace(/\\/g, '/').replace(/^\.\//, '');
    if (!clean || clean.includes('..') || /^[a-z][a-z0-9+.-]*:\/\//i.test(clean)) return false;
    let relToExt = clean;
    if (extRel && extRel !== '.' && relToExt.startsWith(`${extRel}/`)) {
      relToExt = relToExt.slice(extRel.length + 1);
    } else if (relToExt.startsWith('extensions/')) {
      relToExt = relToExt.slice('extensions/'.length);
    }
    if (relToExt === 'package-manifest.yaml' || relToExt === 'devops/manifest.yaml' || relToExt === 'manifest.yaml') {
      // 仅当引用裸插件清单或插件根清单，而非项目子目录（如 src/manifest.yaml）
      return clean === relToExt || (extRel && clean.startsWith(`${extRel}/`));
    }
    if (relToExt.startsWith('devops/knowledge/') || relToExt.startsWith('knowledge/')
      || relToExt.startsWith('devops/adapters/') || relToExt.startsWith('adapters/')) {
      return false;
    }
    // 明确指向 base/ 或 devops/base/ 或扩展根下实际存在的机制目录（如 hooks/spec/rules.md）
    const candidateRoots = [
      path.join(root, ...relToExt.split('/')),
      ...(relToExt.startsWith('base/') ? [path.join(root, 'devops', ...relToExt.split('/'))] : []),
    ];
    for (const cand of candidateRoots) {
      if (fs.existsSync(cand)) {
        const firstSeg = relToExt.split('/')[0];
        if (firstSeg === 'base' || (firstSeg === 'devops' && relToExt.startsWith('devops/base/')) || mechTopDirs.has(firstSeg)) {
          return true;
        }
      }
    }
    return false;
  };
  const tokenRe = /[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)+\/?|\b(?:package-)?manifest\.yaml\b/g;
  for (const file of allFiles) {
    lines(readRel(file)).forEach((line, i) => {
      for (const m of line.matchAll(tokenRe)) {
        if (resolvesToPluginMechanism(m[0])) {
          problems.push(`${file}:${i + 1} 知识指向机制「${m[0]}」`
            + '——维护与机制坐标不进业务知识，知识只写给模型实现需求用的内容');
        }
      }
    });
  }

  if (problems.length) problems.push('按 '+writingGuide(projectRoot)+' 核对知识职责和来源');
  return problems;
}
