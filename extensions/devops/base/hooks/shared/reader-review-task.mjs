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

export function storyReviewTaskV1({
  projectRoot, feature, featRel, textKey, contentKey, reportRel,
  mode = 'initial', previousReportRel = null, storyBytes, blueprintRev, blueprintSha,
  materials = [], inventoryMaterials = [], adoptedPrototypes = [], availablePrototypes = [],
  answers = [], openDecisions = [], meetings = [],
}) {
  const checks = readerChecks(), contract = contractOf(), figs = formalFigures(storyBytes);
  const secs = storySections(storyBytes), ch1 = secs[0], storyLines = storyBytes.split(/\r?\n/);
  const ch1End = ch1 ? (secs[1]?.at ?? storyLines.length) : Math.min(80, storyLines.length);
  const chRange = idx => (secs[idx] ? `L${secs[idx].at + 1}–L${secs[idx + 1]?.at ?? storyLines.length}` : '待定位');
  const ch1Questions = (contract?.chapters?.[0]?.questions ?? []).map((q, i) => `   - Q1.${i + 1}: ${q}`);
  const k = activeKnowledge(projectRoot);
  const knowledge = [...k.facts.map(x => `facts:${x.file}`), ...k.constraints.map(x => `constraints:${x.file}`), ...k.patterns.map(x => `patterns:${x.file}`)];
  const reportName = path.posix.basename(reportRel);
  const instBase = relDisplay(projectRoot, baseRoot(projectRoot));
  const rulesRel = `${instBase}/rules/story-reader-rules.yaml`, chaptersRel = `${instBase}/skills/story/contracts/story-chapters.json`;
  const modeNote = mode === 'initial'
    ? '3. **第三步（通读第 5–10 章并冻结首答后回查）**：通读第 5–10 章与附录并从业务动作反查精确契约，再按下方定位表打开采用材料、会议原件、有效人答与蓝图核对（不预先剧透答案）。'
    : `3. **第三步（通读第 5–10 章并冻结首答后核对变更与前报 \`${mode}\`）**：即使提供前报，仍须对照 \`${rulesRel}\` 与 \`${chaptersRel}\` 全文重核十章，再按下方定位表核对依据，并逐条核销前报 \`${previousReportRel || '（无前报）'}\` 的阻断与开放发现（禁止只核销前报不复核全文）。`;
  const formatImageLocator = p => `\`${p.path}\`${p.owner ? `（来自 \`${p.owner}\`${p.version != null ? `@v${p.version}` : ''}）` : ''}${p.imageOnly ? ' [仅取图，未采用文档正文]' : ''}`;
  const bodyLines = [
    `# Story 独立人读审查任务（${feature} · 范围以本文件为准，直接写唯一报告文件，禁止把正文贴入聊天）`,
    '',
    `- \`feature\`: ${feature} | \`mode\`: ${mode} | \`scope\`: full_story（全篇十章人读审查；单图布局/视觉复核由独立的 \`--figure\` 派单承担） | \`blueprint\`: r${blueprintRev} (${String(blueprintSha).slice(0, 20)}…)`,
    `- \`target\`: \`${featRel}/AR/story.md\` | \`ch1_range\`: L${(ch1?.at ?? 0) + 1}–L${ch1End}`,
    `- \`text_key\`: \`${textKey}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 首读与核查顺序（盲读优先：先限读并写定首答，再按章节顺序核，最后回查依据）',
    `1. **第一步（限读第一章写首答，暂不开人答/会议/蓝图）**：只读 \`${featRel}/AR/story.md\` 第 1 章（L${(ch1?.at ?? 0) + 1}–L${ch1End}），写出 \`## 第一章首答\` 回答首章读者问题（痛点与动机、新增/改变的能力与改动步、旧新对照、目标效果、最早可见反馈与最终价值区分、成功标志）：`,
    ...ch1Questions,
    `2. **第二步（冻结首答，顺读第 2–4 章各写当章判断）**：第 2 章（${chRange(1)}）、第 3 章（${chRange(2)}）、第 4 章（${chRange(3)}）逐章读完即判断「当章明文 / 合理推断 / 后续章节才澄清」（**禁止读完全篇后用第 5–10 章或附录替第 2–4 章补答充当“当章读清”**）。`,
    modeNote,
    '',
    '## 第三步（首答与第 2–4 章冻结后再查）依据定位',
    `- **规则与章节合同**：\`${rulesRel}\`、\`${chaptersRel}\``,
    `- **蓝图与未决缺口定位**：\`${featRel}/blueprint/component-blueprint.review.md\`、\`${featRel}/blueprint/component-blueprint.yaml\`${openDecisions.length ? `（\`decisions_and_gaps.gaps\` 登记键 ${openDecisions.length} 项：${openDecisions.map(d => `\`${typeof d === 'string' ? d : d.gap_id}\``).join('、')}，首答与第 2–4 章冻结后再回蓝图原件核对负责方、解锁条件与边界）` : '（`decisions_and_gaps.gaps` 无未决项）'}`,
    '- **已采用材料与阅读稿**：',
    ...(materials.length ? materials.map(m => `  - \`${m.id}@v${m.version}\` (${m.kind}): \`${m.sourcePath}\` [${m.sourceSha16}]${m.readingPath ? ` -> \`${m.readingPath}\`` : ''}${m.draftPath ? ` | 定稿 \`${m.draftPath}\`` : ''}${m.evidencePath ? ` | 纠偏 \`${m.evidencePath}\`` : ''}`) : ['  - （未见已采用材料条目）']),
    ...(adoptedPrototypes.length ? [`- **已采用原型/用图资产**（首答与第 2–4 章冻结后再查原图及 \`${featRel}/AR/story-src/materials.json#notes\` 说明）：`, ...adoptedPrototypes.map(p => `  - ${formatImageLocator(p)}`)] : []),
    ...(availablePrototypes.length ? [`- **未采用原型库存**（仅在发现疑点或遗漏时回查原图及 \`${featRel}/AR/story-src/materials.json#notes\` 说明）：${availablePrototypes.map(formatImageLocator).join('、')}`] : []),
    ...(inventoryMaterials.length ? [`- **未采用文档库存（仅在发现疑点或遗漏时回查）**：${inventoryMaterials.map(m => `\`${m.id}@v${m.version}\` (\`${m.sourcePath}\`)`).join('、')}`] : []),
    ...(meetings.length ? meetings.map(m => `- **会议原件定位**：\`${m.rawPath}\`${m.originalPath && m.originalPath !== m.rawPath ? `（源文件 \`${m.originalPath}\`）` : ''}${m.evidencePath ? ` | 阅读纠偏件 \`${m.evidencePath}\`` : ''}（已采纳纠偏 ${Array.isArray(m.adoptedCorrections) ? m.adoptedCorrections.length : 0} 条，首答冻结后按原件与 \`${featRel}/AR/story-src/materials.json\` 回查）${m.refreshPath ? ` | 会议结果 \`${m.refreshPath}\`` : ''}`) : []),
    `- **有效人答定位**：\`${featRel}/AR/story-src/state.json#answers\`（共 ${answers.length} 条${answers.length ? `：${answers.map(a => `\`${a.id}\`[${a.basis16}]`).join('、')}` : ''}，首答与第 2–4 章冻结后再对照原话）`,
    ...(knowledge.length ? [`- **已启用知识（按需核对）**：${knowledge.join('、')}`] : []),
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
  return `${[...bodyLines, '', ...footerLines].join('\n')}\n`;
}

export function figureReviewTaskV1({
  feature, featRel, figureId, textKey, assetSha256, contentKey, reportRel,
  deps = [], assetProblems = [], previousReportRel = null, pngCandidateRel = null, diagramLines = [], neighborLines = [],
}) {
  const reportName = path.posix.basename(reportRel);
  const formatImageLocator = p => `\`${p.path}\`${p.owner ? `（来自 \`${p.owner}\`${p.version != null ? `@v${p.version}` : ''}）` : ''}${p.imageOnly ? ' [仅取图，未采用文档正文]' : ''}`;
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
  return `${[...bodyLines, '', ...footerLines].join('\n')}\n`;
}
