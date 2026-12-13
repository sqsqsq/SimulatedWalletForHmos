/**
 * Story 独立人读审查的任务书（`storyReviewTaskV1` / `figureReviewTaskV1`）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { baseRoot, featureRoot, readJsonOrNull, readTextOrNull, relDisplay } from './paths.mjs';
import { parseYaml } from './yaml.mjs';
import { storySections } from '../../skills/story/scripts/core/story-doc.mjs';
import { formalFigures } from '../../skills/story/scripts/core/figures.mjs';
import { activeKnowledge } from './knowledge.mjs';

const PACKAGE = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const MAX_TASK_BYTES = 12288;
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
  const instBase = relDisplay(projectRoot, baseRoot(projectRoot));
  const rulesRel = `${instBase}/rules/story-reader-rules.yaml`, chaptersRel = `${instBase}/skills/story/contracts/story-chapters.json`;
  const modeNote = mode === 'initial'
    ? '3. **首轮全文审查（`initial`）**：按规则与十章合同全篇审读，第 1–4 章须能直接判断「谁接手、何时等待或返回」、简单关系不强画图；覆盖全部采用材料、会议原文、原型及有效人答，按疑点定向回查知识或未采用原件。'
    : `3. **正文/依据变更后全文复核（\`${mode}\`）**：即使提供前报，仍须对照 \`${rulesRel}\` 与 \`${chaptersRel}\` 全文重核十章及全部变更依据，并逐条核销前报 \`${previousReportRel || '（无前报）'}\` 的阻断与开放发现，写明关闭证据或仍开放原因（禁止只核销前报不复核全文）。`;
  const bodyLines = [
    `# Story 独立人读审查任务（${feature} · 范围以本文件为准，直接写唯一报告文件，禁止把正文贴入聊天）`,
    '',
    `- \`feature\`: ${feature} | \`mode\`: ${mode} | \`scope\`: full_story（全篇十章人读审查；单图布局/视觉复核由独立的 \`--figure\` 派单承担） | \`blueprint\`: r${blueprintRev} (${String(blueprintSha).slice(0, 20)}…)`,
    `- \`text_key\`: \`${textKey}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 首读与核查顺序（导航，不搬全文；下方仅作判据索引，完整判据须先打开规则与合同原件）',
    `1. 先限读 \`${featRel}/AR/story.md\` 第 1 章（L${(ch1?.at ?? 0) + 1}–L${ch1End}），写出 \`## 第一章首答\`（痛点与动机、新增/改变的能力与改动步、旧新对照、最早可见反馈与最终价值区分、成功标志）；再依次限读第 2、3、4 章，读完当章即区分「当章明文 / 合理推断 / 后续章节才澄清」（**禁止读完全篇后用第 5–10 章或附录替第 2–4 章补答充当“当章读清”**）；最后通读第 5–10 章并从业务动作回查第 10 章精确契约、依赖变化、规约事实、埋点与材料清单。`,
    `2. 必读权威依据（只读）：\`${rulesRel}\`（完整 semantic_checks、逐段取舍、原型核对与依据核查）、\`${chaptersRel}\`（十章读者问题与维度）、\`${featRel}/blueprint/component-blueprint.review.md\`、\`${featRel}/blueprint/component-blueprint.yaml\`、\`${featRel}/AR/story-src/materials.json\`、\`${featRel}/AR/story-src/state.json\`。`,
    modeNote,
    '',
    '## 采用材料、会议与人答（唯一身份）',
    ...(materials.length ? materials.map(m => `- \`${m.id}@v${m.version}\` (${m.kind}): \`${m.sourcePath}\` [${m.sourceSha16}]${m.readingPath ? ` -> \`${m.readingPath}\`` : ''}`) : ['- （未见已采用材料条目）']),
    ...(meetings.length ? meetings.map((m) => {
      const corrText = Array.isArray(m.adoptedCorrections) && m.adoptedCorrections.length
        ? m.adoptedCorrections.map(c => `L${c.line}[${String(c.basis ?? '').replace(/\s+/g, ' ').slice(0, 60)}]`).join('；')
        : '0 条';
      return `- 会议原件 \`${m.rawPath}\`${m.originalPath && m.originalPath !== m.rawPath ? `（源文件 \`${m.originalPath}\`）` : ''}${m.evidencePath ? ` | 有效阅读件 \`${m.evidencePath}\`` : ''} | 已采纳纠偏依据：${corrText}${m.refreshPath ? ` | 当前结果 \`${m.refreshPath}\`` : ''}`;
    }) : []),
    ...(answers.length ? answers.map(a => `- 人答 \`${a.id}\` (${a.choice}, ${a.basis16}): ${String(a.reply).replace(/\s+/g, ' ').slice(0, 140)}`) : ['- 人答：无额外答复']),
    ...(openDecisions.length ? [`- 蓝图未决缺口：${openDecisions.join('、')}`] : []),
    ...(knowledge.length ? [`- 已启用知识（按需核对）：${knowledge.join('、')}`] : []),
    '',
    '## 正文正式图与同图增强裁决（随本稿固定；四类复杂关系仅用于发现候选）',
    ...(figs.length
      ? figs.map(f => `- \`${f.id}\` (L${f.line}, svg=${fs.existsSync(path.join(featureRoot(projectRoot, feature), 'AR', 'figures', `${f.id}.svg`)) ? 'present' : 'absent'}): 优先实看同源渲染画面，仅看 Mermaid 源码时须推演多方回边与排布拥挤（不得只凭源码断定普通渲染清楚）；事实写反退原作者修 Mermaid，确实难追且增强有收益在 \`enhance_figures:\` 点名，简单图写 \`none\``)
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
    `任务完成时仅在调用结束返回四字段短回件（report_path 写文件名 \`${reportName}\`）：`,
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
    `任务完成时仅在调用结束返回四字段短回件（report_path 写文件名 \`${reportName}\`）：`,
    `\`{"status":"ok","report_path":"${reportName}","sha256":"<64位小写hex>","blocker_count":<整数>}\``,
  ];
  return fit12Kb(bodyLines, footerLines);
}
