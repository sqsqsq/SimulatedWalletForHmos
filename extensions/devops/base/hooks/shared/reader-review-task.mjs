/**
 * Story 独立人读审查的任务书（legacy `readerReviewTask` 与 S04 `storyReviewTaskV1` / `figureReviewTaskV1`）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { featureRoot, readJsonOrNull, readTextOrNull } from './paths.mjs';
import { storyReviewVisual } from './framework-access.mjs';
import { blueprintGaps, formatGapDetail } from './stat-points.mjs';
import { parseYaml } from './yaml.mjs';
import {
  headingEnd, parseDocument, recheckRows, storySections, ZONE_BEGIN, ZONE_END, zonesByLine,
} from '../../skills/story/scripts/core/story-doc.mjs';
import { canonicalStoryBytes, diagramsOf, diagramTopic, formalFigures, imagesIn, readablePaths }
  from '../../skills/story/scripts/core/figures.mjs';
import { originRows, sourceStatus, upstreamDocs } from '../../skills/story/scripts/core/story/sources.mjs';
import { carryTargets, useEffectiveChapters } from '../../skills/story/scripts/core/story/writing-plan.mjs';
import { reviewObject } from '../../skills/story/scripts/core/story/review-object.mjs';
import { reportFormat } from '../../skills/story/scripts/core/story/review-report-contract.mjs';
import { knowledgeJudgmentLines } from '../../skills/story/scripts/core/materials.mjs';
import { activeKnowledge } from './knowledge.mjs';

const PACKAGE = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const MAX_TASK_BYTES = 12288;
const readOrNull = abs => { try { return fs.readFileSync(abs, 'utf-8'); } catch { return null; } };
const sha16 = s => crypto.createHash('sha256').update(String(s ?? '').replace(/\r\n/g, '\n')).digest('hex').slice(0, 16);
const contractOf = () => readJsonOrNull(path.join(PACKAGE, 'skills', 'story', 'contracts', 'story-chapters.json'));

function readerChecks() {
  const text = readTextOrNull(path.join(PACKAGE, 'rules', 'story-reader-rules.yaml'));
  const checks = Object.entries((text === null ? null : parseYaml(text)?.semantic_checks) ?? {});
  const broken = checks.filter(([, c]) => !c?.description).map(([id]) => id);
  if (!checks.length || broken.length) {
    throw new Error(`rules/story-reader-rules.yaml 的 semantic_checks ${checks.length ? `里 ${broken.join('、')} 没有说明` : '读不出判据'}：Story 读者审查的判据只写在那里`);
  }
  return checks;
}

function longestFence(text) {
  let most = 3;
  for (const line of String(text ?? '').split(/\r?\n/)) {
    const m = line.match(/^[ \t]*(`{3,})/);
    if (m && m[1].length > most) most = m[1].length;
  }
  return most;
}

function fenced(rows, lang) {
  const mark = '`'.repeat(longestFence(rows.join('\n')) + 1);
  return [`${mark}${lang}`, ...rows, mark];
}

function authorZone(story) {
  const lines = String(story).split(/\r?\n/), zones = zonesByLine(lines), out = [];
  lines.forEach((line, i) => {
    if (line.startsWith(ZONE_BEGIN)) out.push(`（附录机器区：${zones.get(i + 1)?.name ?? line.slice(ZONE_BEGIN.length).split(' · ')[0]}）`);
    else if (!zones.has(i) && line.trim() !== ZONE_END) out.push(line);
  });
  return out.join('\n');
}

function readingRows(rel, basis) {
  const doc = parseDocument(basis), heads = doc.headings.filter(h => h.level <= 3);
  const rows = [`- \`${rel}\`：内容摘要 ${sha16(basis)}。按下面的标题顺序分段读盘上原文，每段从这个标题读到下一个标题之前，段与段首尾相接、连起来是全文；段名里的上级标题只说明它在哪一章。读不到或读到的与这一版对不上，写明哪几段未审，不凭印象补`];
  if (!heads.length || doc.lines.slice(0, heads[0].at).some(l => l.trim())) rows.push('  - （第一个标题之前的开头）');
  const trail = [];
  for (const h of heads) {
    while (trail.length && trail[trail.length - 1].level >= h.level) trail.pop();
    trail.push(h);
    rows.push(`  - ${trail.filter(t => t === h || t.level > 1).map(t => `${'#'.repeat(t.level)} ${t.raw}`).join(' › ')}`);
  }
  return rows;
}

function meetingVersions(srcDir) {
  const base = path.join(srcDir, 'meetings');
  if (!fs.existsSync(base)) return [];
  const out = [];
  for (const stem of fs.readdirSync(base).sort()) {
    const dir = path.join(base, stem);
    if (!fs.statSync(dir).isDirectory()) continue;
    for (const v of fs.readdirSync(dir).sort()) {
      if (fs.existsSync(path.join(dir, v, 'raw.md'))) out.push(`AR/story-src/meetings/${stem}/${v}`);
    }
  }
  return out;
}

function meetingTopicRows(src) {
  const meetings = readJsonOrNull(path.join(src, 'meeting-notes.json'))?.meetings;
  if (!Array.isArray(meetings)) return ['`AR/story-src/meeting-notes.json` 读不出 `meetings` 列表——逐话题核对未取得，未验证。'];
  const rawDoc = readOrNull(path.join(src, 'doc-refresh.md')), doc = rawDoc === null ? null : parseDocument(rawDoc), quoted = new Map(), out = [];
  for (const m of meetings) {
    const stem = String(m?.source ?? '').replace(/\.[^.]+$/, ''), s8 = String(m?.source_sha ?? '').slice(0, 8), key = `${stem}@${s8}`;
    const rawLines = readOrNull(path.join(src, 'meetings', stem, s8, 'raw.md'))?.split(/\r?\n/) ?? null;
    for (const t of Array.isArray(m?.topics) ? m.topics : []) {
      out.push('', `#### ${key}/${t.id} ${t.title ?? ''}`, '', `- **会议判断**：${t.finding || '（没写）'}`);
      for (const ev of Array.isArray(t.evidence) ? t.evidence : []) {
        const at = `raw.md L${ev.start}–L${ev.end}`, k = `${key}:${ev.start}-${ev.end}`;
        if (quoted.has(k)) { out.push(`- **原话** ${at}：同 ${quoted.get(k)}`); continue; }
        quoted.set(k, t.id);
        out.push(rawLines ? `- **原话** ${at}：` : `- **原话** ${at}：未取得，未验证`, ...(rawLines ? rawLines.slice(ev.start - 1, ev.end).map(l => `  > ${l}`) : []));
      }
      if (String(t.question ?? '').trim()) {
        out.push(`- **会上提出的问题**：${String(t.question).trim()}——核是否已有有权答复解决或保留为待定边界。`);
      }
      const h = doc?.headings.find(x => x.raw === `${key}/${t.id}` || x.raw.startsWith(`${key}/${t.id} `));
      out.push(...(!doc ? ['- **当前结果**：`AR/story-src/doc-refresh.md` 读不到，未验证']
        : !h ? ['- **当前结果**：doc-refresh.md 里没有这个话题的段落']
          : ['- **当前结果**（doc-refresh.md）：', ...doc.lines.slice(h.at + 1, headingEnd(doc, h)).filter(l => l.trim()).map(l => `  > ${l}`)]));
    }
  }
  return out;
}

function diagramPairRows(planCtx, plan, story) {
  const out = [], targets = plan ? carryTargets(plan, story) : [];
  for (const [label, text] of upstreamDocs(planCtx)) {
    for (const d of diagramsOf(text)) {
      const tag = `${label} ${d.id}`;
      out.push('', `#### ${tag}（${diagramTopic(d)}）`, '', '上游原图：', '', ...fenced(d.lines, 'mermaid'));
      const hits = targets.filter(c => c.source === tag);
      if (!hits.length) out.push('', '作者没有指定承接位置：结合本需求范围，核这张图讲的相关业务关系在 Story 里有没有漏讲。');
      for (const c of hits) out.push('', `承接它的「${c.where}」：`, '', ...(c.problem ? [`（${c.problem}）`] : fenced(c.body.split(/\r?\n/), 'markdown')));
    }
  }
  return out.length ? out : ['', '本次采用的上游原件里没有图。'];
}

function imageRows(projectRoot, feature) {
  const root = featureRoot(projectRoot, feature);
  const { images, gap } = imagesIn(readJsonOrNull(path.join(root, 'AR', 'story-src', 'materials.json')));
  if (gap) return { gap };
  return { rows: images.map(m => `- \`${m.paths.join('、')}\`：${m.caption || '（登记时没写说明）'}${readablePaths(root, m.paths).length ? '' : '　**盘上读不到**（原件缺失或不可读）'}${String(m.unused ?? '').trim() ? `　**作者登记不用**：${String(m.unused).trim()}` : ''}`) };
}

function objectRows(projectRoot, feature, contract, { rows, problems, alias }) {
  const { blocking } = sourceStatus({ contract, featureRoot: featureRoot(projectRoot, feature) });
  const line = r => `- \`${r.path}\` —— ${r.label}${r.required_read !== false ? '' : r.kind === 'metadata' ? '　（核在场与来源摘要，不必通读）' : '　（按问题回查）'}${alias.has(r.path) ? `　（与 \`${alias.get(r.path)}\` 同一内容）` : ''}`;
  return ['', '### 本次审查的材料（材料键按它们的原始字节算）', '',
    '这张表绑定本轮全部固定材料（只读；你只写派审载体分配的本次报告文件）：标「按问题回查」的仅按疑点回查，标「核在场」的只核在场与来源摘要，必读项读不到在回复写明未核与影响。', '',
    '待审（结论针对它们）：', ...rows.filter(r => r.role === 'object').map(line), '',
    '只读对照（据以判断，不在这次改）：', ...rows.filter(r => r.role === 'source').map(line),
    ...problems.map(p => `- **读不到**：${p}——与它有关的判断在回复里写明未核`),
    ...blocking.map(m => `- **读不到${m.label}（${m.doc}）**——它是必备来源；与它有关的判断在回复里写明未核`)];
}

function knowledgeRows(projectRoot, read) {
  if (read?.status !== 'ok' || !read.blueprint) return [];
  const judged = knowledgeJudgmentLines(projectRoot, read.blueprint), gaps = [...blueprintGaps(read.blueprint, true).values()];
  const events = (read.blueprint.story_details ?? []).filter(d => d?.kind === 'event');
  return ['', '### 蓝图里的知识判断（定位用，待核）', '',
    '核知识判断与承担对象在 Story 的落点、不适用理由及附录待定/埋点是否一致：', '',
    ...(judged.rows.length ? judged.rows : ['蓝图里还没有知识判断。']),
    ...judged.problems.map(p => `- **设计缺口**：${p}`),
    ...(events.length ? ['蓝图埋点明细（kind: event）：', ...events.map(e => `- **${e.title ?? e.id}**（${e.id}）：${String(e.body ?? '').replace(/\s*\r?\n\s*/g, ' ').trim() || '（正文为空）'}`)] : ['- 蓝图埋点明细（kind: event）：无']),
    ...(gaps.length ? ['蓝图当前未决缺口：', ...gaps.map(g => `- ${formatGapDetail(g)}`)] : ['- 蓝图当前无未决缺口。'])];
}

function visualRows(v) {
  const rule = '先独立调用宿主实际读图工具或只读路径就地打开采用图；实际打不开时记录尝试路径与未核范围：关键独有事实只能从该图获得且阻塞结论则判 fail，否则如实标明「图面未核」并继续完成正文判断。';
  if (v.status !== 'ok') return [`**本次看图能力参考取不到**（${(v.issues ?? []).map(i => i.message ?? i.code).join('；') || v.status}）：${rule}`];
  return [`**本次看图能力与保真参考**：${v.fact}。`, `${rule}${v.routing?.strictness === 'hard' ? '（当前存在强保真要求 `strictness=hard`）' : ''}`];
}

export function readerReviewTask(projectRoot, feature, object = null) {
  const contract = contractOf(), root = featureRoot(projectRoot, feature), checks = readerChecks();
  object ??= reviewObject(projectRoot, feature, { withTask: false });
  const src = path.join(root, 'AR', 'story-src'), storyPath = path.join(root, 'AR', 'story.md');
  const story = (canonicalStoryBytes(root).text ?? readOrNull(storyPath) ?? '').replace(/^\uFEFF/, '');
  const planText = readOrNull(path.join(src, 'story-template.md'));
  const planCtx = { contract, projectRoot, args: { feature }, featureRoot: root, srcDir: src, storyPath, templatePath: path.join(src, 'story-template.md') };
  const plan = contract ? useEffectiveChapters(planCtx) : null;
  const rows = [
    `## Story 独立人读审查（判据 ${checks.map(([id]) => id).join('、')}）`, '',
    ...checks.flatMap(([id, c]) => [`### 判据 ${id}（${c.severity ?? 'BLOCKER'}）`, '', String(c.description).trim(), '', `### 怎么审、结论写什么（${id}）`, '', String(c.ai_prompt_hint ?? '').trim(), '']),
    '', '### 怎么读', '',
    '按派审载体写的情形读（报告格式与三行头见下方「报告怎么写」）：',
    '- **首次阅读与更换隔离读者**：先读第一章写 `## 第一章首答`，再分章读并写清第 2 章概念判别、第 3 章范围归属、第 4 章方案取舍及各自读不出的地方，随后通读第 5–10 章与必要原件，最后填 `enhance_figures`。',
    '- **续接原读者与补正**：优先续接原读者并逐项核销前报，补正不关闭业务发现，一律核当前全篇与蓝图决定并独立填 `enhance_figures`。',
    '1. 先读有效人答原件、当轮评审输入、会议原文与当前蓝图承担决定/未决 gap。',
    '2. 通读 Story 核写作逻辑、可读性与忠实度；按需回查标「按问题回查」的材料。',
    ...objectRows(projectRoot, feature, contract, object),
    ...knowledgeRows(projectRoot, object.read),
    ...(object.design ? ['', '### 设计状态（原生读取）', '', `蓝图${object.design.admitted ? '已准入' : '是草稿、未准入'}；原生问题 ${object.design.issues.length} 条。`, ...object.design.issues.map(i => `- ${i.code ?? i.id ?? 'issue'}${i.path ? ` @${i.path}` : ''}：${i.message ?? ''}`)] : []),
  ];
  const comp = object.comparison;
  if (comp?.rid) {
    rows.push('', `### 有效变更 update ${comp.rid}：这一版对照有效旧依据`, '', `\`${comp.before}/\` 为 update ${comp.rid} 前只读现场（B/L/H）。逐处核非重叠保留与冲突裁定。`);
    for (const e of comp.inputs ?? []) {
      const base = (comp.bases ?? []).find(b => b.input_path === e.path || (e.system_item && b.system_item === e.system_item));
      rows.push(`- 评审输入 H：\`${comp.before}/${e.path}\`${e.sha256 ? `（sha256:${e.sha256}）` : ''}${base?.base_path ? `；共同底稿 B：\`${comp.before}/${base.base_path}\`` : '；共同底稿 B：未证实'}`);
    }
  }
  const ansFiles = Array.isArray(object.answers?.files) ? object.answers.files : [];
  rows.push('', '### 人的原话原件（必读）', '', ...(ansFiles.length ? ansFiles.map(f => `- \`${f.path}\`${f.role === 'answer' ? '（可读原件）' : '（记录）'}`) : ['**人答原件没有导出**：读流程里记录的原话，并在回复里写明这一处未取得。']));
  rows.push('', '### 审查对象：当前 `AR/story.md`（按下面的段落顺序读盘上原文）', '', ...(story.trim() ? readingRows('AR/story.md', authorZone(story)) : ['`AR/story.md` 读不到或是空的：结论 fail。']));
  const figs = formalFigures(story), secs = storySections(story), chAt = l1 => secs.reduce((h, s) => (s.at + 1 <= l1 ? s.raw : h), '（章前）');
  rows.push('', '### 正文正式图目录与同图增强裁决（随本稿固定，不随本地 SVG 进度变化）', '', ...(figs.length
    ? ['仅当读 Mermaid 难追清主线、分支或跨方边界时在 `enhance_figures:` 点名正式图 ID（英文逗号分隔），否则写 `enhance_figures: none`。', '', ...figs.flatMap(f => [`- **${f.id}**（所在章「${chAt(f.line)}」，第 ${f.line} 行）`, '', '```mermaid', f.source, '```', ''])]
    : ['正文没有正式图：第 3 行固定写 `enhance_figures: none`。']));
  rows.push('', '### 作者的表达与映射卡：`AR/story-src/story-template.md`', '', ...(planText === null || !planText.trim() ? ['**表达与映射卡缺口**：`AR/story-src/story-template.md` 读不到或是空的。'] : readingRows('AR/story-src/story-template.md', planText)));
  rows.push('', '### 回看清单：作者逐条处置的对象，去向由你核', '', ...recheckRows(src, plan, story));
  rows.push('', '### 材料与来源（附录材料表对着它核）', '', ...originRows(planCtx, { audience: 'reader' }));
  if (fs.existsSync(path.join(src, 'meeting-notes.json'))) {
    rows.push('', '### 会议材料：逐话题并列', '', ...meetingVersions(src).map(d => `- \`${d}/raw.md\``), ...meetingTopicRows(src));
  }
  rows.push('', '### 上游图与 story 里承接它的小节', '', ...diagramPairRows(planCtx, plan, story));
  rows.push('', '### 逐章过读者会问的问题', '');
  for (const ch of contract?.chapters ?? []) {
    rows.push(`- **${ch.title}**${ch.reason ? `（骨架标不涉及：${ch.reason}）` : ''}${ch.guide ? `［${ch.guide}］` : ''}：${(ch.questions ?? []).join('；')}`);
  }
  const dims = contract?.verdicts?.chapter_dimensions;
  if (Array.isArray(dims) && dims.length) rows.push('', `章级维度：${dims.join('、')}。`);
  const imgs = imageRows(projectRoot, feature);
  rows.push('', '### 材料里的图（这一次有哪几张）', '', ...(imgs.gap ? [`**输入有缺口**：${imgs.gap}`] : imgs.rows.length ? imgs.rows : ['材料清单里没有图片。']));
  if (imgs.rows?.length || object.rows.some(r => r.kind === 'image')) rows.push('', ...visualRows(storyReviewVisual(projectRoot, feature, object.read)));
  rows.push(...reportFormat());
  return rows.join('\n');
}

function fit12Kb(bodyLines, footerLines = []) {
  const footer = footerLines.length ? `\n${footerLines.join('\n')}` : '';
  const full = `${bodyLines.join('\n')}${footer}\n`;
  if (Buffer.byteLength(full, 'utf8') <= MAX_TASK_BYTES) return full;
  const reserve = Buffer.byteLength(footer, 'utf8') + 256;
  const budget = Math.max(1024, MAX_TASK_BYTES - reserve);
  const trimmed = [];
  for (const l of bodyLines) {
    trimmed.push(l);
    if (Buffer.byteLength(trimmed.join('\n'), 'utf8') > budget) {
      trimmed.pop();
      trimmed.push('- （正文与材料导航已达 12 KB 裁剪点，其余条目请按上方权威材料路径直接核对；下方报告头与回件要求完整保留）');
      break;
    }
  }
  return `${trimmed.join('\n')}${footer}\n`;
}

export function storyReviewTaskV1({
  projectRoot, feature, featRel, textKey, contentKey, reportRel,
  mode = 'initial', previousReportRel = null, storyBytes, blueprintRev, blueprintSha,
  materials = [], answers = [], openDecisions = [], meetings = [],
}) {
  const checks = readerChecks(), contract = contractOf(), figs = formalFigures(storyBytes);
  const secs = storySections(storyBytes), ch1 = secs[0], storyLines = storyBytes.split(/\r?\n/);
  const ch1End = ch1 ? (secs[1]?.at ?? storyLines.length) : Math.min(80, storyLines.length);
  const k = activeKnowledge(projectRoot);
  const knowledge = [...k.facts.map(x => `facts:${x.file}`), ...k.constraints.map(x => `constraints:${x.file}`), ...k.patterns.map(x => `patterns:${x.file}`)];
  const reportName = path.posix.basename(reportRel);
  const bodyLines = [
    `# Story 独立人读审查任务（${feature} · 范围以本文件为准，直接写唯一报告文件，禁止把正文贴入聊天）`,
    '',
    `- \`feature\`: ${feature} | \`mode\`: ${mode} | \`blueprint\`: r${blueprintRev} (${String(blueprintSha).slice(0, 20)}…)`,
    `- \`text_key\`: \`${textKey}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 首读与核查顺序（导航，不搬全文）',
    `1. 先限读 \`${featRel}/AR/story.md\` 第 1 章（L${(ch1?.at ?? 0) + 1}–L${ch1End}），写出 \`## 第一章首答\`；再分读第 2–4 章（范围/关系/取舍）与第 5–10 章及附录投影区。`,
    `2. 必读权威依据（只读）：\`${featRel}/blueprint/component-blueprint.review.md\`、\`${featRel}/blueprint/component-blueprint.yaml\`、\`${featRel}/AR/story-src/materials.json\`、\`${featRel}/AR/story-src/state.json\`。`,
    ...(previousReportRel ? [`3. 本轮为 ${mode}，须逐条核销前报 \`${previousReportRel}\` 中的阻断与开放发现，写明关闭证据或仍开放原因。`] : ['3. 首轮覆盖十章与全部采用材料、会议原文及有效人答；按疑点定向回查未采用或知识原件。']),
    '',
    '## 采用材料、会议与人答（唯一身份）',
    ...(materials.length ? materials.map(m => `- \`${m.id}@v${m.version}\` (${m.kind}): \`${m.sourcePath}\` [${m.sourceSha16}]${m.readingPath ? ` -> \`${m.readingPath}\`` : ''}`) : ['- （未见已采用材料条目）']),
    ...(meetings.length ? meetings.map(m => `- 会议原件 \`${m.rawPath}\`${m.refreshPath ? ` / 当前结果 \`${m.refreshPath}\`` : ''}`) : []),
    ...(answers.length ? answers.map(a => `- 人答 \`${a.id}\` (${a.choice}, ${a.basis16}): ${String(a.reply).replace(/\s+/g, ' ').slice(0, 140)}`) : ['- 人答：无额外答复']),
    ...(openDecisions.length ? [`- 蓝图未决缺口：${openDecisions.join('、')}`] : []),
    ...(knowledge.length ? [`- 已启用知识（按需核对）：${knowledge.join('、')}`] : []),
    '',
    '## 正文正式图与同图增强裁决（随本稿固定）',
    ...(figs.length
      ? figs.map(f => `- \`${f.id}\` (L${f.line}, svg=${fs.existsSync(path.join(featureRoot(projectRoot, feature), 'AR', 'figures', `${f.id}.svg`)) ? 'present' : 'absent'}): 仅 Mermaid 仍难追主线/分支/跨方边界时在 \`enhance_figures:\` 点名；否则写 \`none\``)
      : ['- 正文无正式图：报告第 3 行固定写 `enhance_figures: none`。']),
    '',
    '## 判据清单（真源：`rules/story-reader-rules.yaml` + 十章合同）',
    ...checks.map(([id, c]) => `- **${id}** (${c.severity ?? 'BLOCKER'}): ${String(c.description).split(/\r?\n/)[0].trim()}`),
    ...(contract?.verdicts?.chapter_dimensions ? [`- 章级维度：${contract.verdicts.chapter_dimensions.join('、')}`] : []),
  ];
  const footerLines = [
    '## 报告头与完成回件（只直写 `report_path`，须附实质审读正文）',
    '报告开头必须包含三行键值：',
    '```text',
    `content_key: ${contentKey}`,
    'conclusion: pass   # 或 fail',
    'enhance_figures: none   # 或逗号分隔的正式图 ID，如 FIG-1,FIG-2',
    '```',
    `任务完成时仅在调用结束返回 ≤200 UTF-8 字节短回件（report_path 写文件名 \`${reportName}\`）：`,
    `\`{"status":"ok","report_path":"${reportName}","sha256":"<64位小写hex>","blocker_count":<整数>}\``,
  ];
  return fit12Kb(bodyLines, footerLines);
}

export function figureReviewTaskV1({
  feature, featRel, figureId, textKey, assetSha256, contentKey, reportRel,
  deps = [], assetProblems = [], previousReportRel = null, pngCandidateRel = null, diagramLines = [], neighborLines = [],
}) {
  const reportName = path.posix.basename(reportRel);
  const bodyLines = [
    `# Story 单图增强独立复核任务（${feature} · ${figureId} · 禁止派单者与执行者同身份）`,
    '',
    `- \`feature\`: ${feature} | \`figure_id\`: \`${figureId}\``,
    `- \`text_key\`: \`${textKey}\``,
    `- \`asset_sha256\`: \`${assetSha256}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 必核对象与同源资产',
    `- SVG 增强资产：\`${featRel}/AR/figures/${figureId}.svg\``,
    ...(pngCandidateRel ? [`- 同源 PNG 渲染件：\`${pngCandidateRel}\`（优先使用读图工具实看）`] : []),
    ...(deps.length ? deps.map(d => `- 本地引用资产：\`${d.path}\` (sha256:${d.sha256})`) : ['- 本地引用资产：无']),
    `- 邻接正文与正式 Mermaid：\`${featRel}/AR/story.md\`（核业务关系、节点分支与异常语义是否完全一致）`,
    ...(assetProblems.length ? [`- 当前静态/安检问题：${assetProblems.join('；')}`] : []),
    ...(neighborLines.length ? ['', '### 邻接正文摘录', ...neighborLines] : []),
    ...(diagramLines.length ? ['', '### 正式 Mermaid 正本', '```mermaid', ...diagramLines, '```'] : []),
    '',
    '## 视觉核验分级要求（二选一，严禁虚构视觉结论）',
    '1. **能看到该版渲染图时**（宿主读图工具可直接打开 SVG 或同源 PNG 渲染图）：实看布局、连线箭头、标注遮挡与阅读收益，填写 `visual_verification: rendered_view` 与实际看到的 `viewed_artifact:` 路径，并在正文写明实看图面事实。',
    '2. **图面不可达时**（如当前宿主 `read_image` 拒接 `.svg` 且无可用渲染 PNG）：完整核对 SVG XML/viewBox/源码结构、坐标分区排布及与 Mermaid 和邻接正文的业务语义一致性，填写 `visual_verification: source_only`、`viewed_artifact: none`，写明尝试过的路径、不可达原因、源码核对依据及「视觉收益待证」。',
  ];
  const footerLines = [
    '## 报告头与完成回件（只直写 `report_path`，须附实质复核正文）',
    '报告开头必须包含五行键值：',
    '```text',
    `content_key: ${contentKey}`,
    `figure_id: ${figureId}`,
    'conclusion: pass   # 或 fail',
    'visual_verification: rendered_view   # 或 source_only',
    `viewed_artifact: ${featRel}/AR/figures/${figureId}.svg   # source_only 时写 none`,
    '```',
    `任务完成时仅在调用结束返回 ≤200 UTF-8 字节短回件（report_path 写文件名 \`${reportName}\`）：`,
    `\`{"status":"ok","report_path":"${reportName}","sha256":"<64位小写hex>","blocker_count":<整数>}\``,
  ];
  return fit12Kb(bodyLines, footerLines);
}
