/**
 * Story 独立人读审查的任务书（`storyReviewTaskV1` / `figureReviewTaskV1`）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { baseRoot, featureRoot, readJsonOrNull, readTextOrNull, relDisplay } from './paths.mjs';
import { parseYaml } from './yaml.mjs';
import { storySections } from '../../skills/story/scripts/core/story-doc.mjs';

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
}) {
  const checks = readerChecks(), contract = contractOf();
  const ch1Contract = (contract?.chapters ?? []).find(c => c.id === '01-background') ?? null;
  if (!ch1Contract) {
    throw new Error('skills/story/contracts/story-chapters.json 缺少 01-background 章节定义，无法生成首读任务');
  }
  const secs = storySections(storyBytes), storyLines = storyBytes.split(/\r?\n/);
  const ch1Idx = secs.findIndex(s => s.title === ch1Contract.title);
  const resolvedCh1Idx = ch1Idx >= 0
    ? ch1Idx
    : (secs.length && storyLines.slice(0, secs[0].at).some(l => /<!--\s*story-build:chapter\s+01-background\s*-->/.test(l)) ? 0 : -1);
  if (resolvedCh1Idx < 0) {
    throw new Error(`AR/story.md 缺少可靠的第 1 章（01-background / ${ch1Contract.title}）章界，拒绝截取固定行数代替首章；请先修复正文结构并过 check`);
  }
  const ch1 = secs[resolvedCh1Idx];
  const ch1End = secs[resolvedCh1Idx + 1]?.at ?? storyLines.length;
  const ch1Slice = storyLines.slice(ch1.at, ch1End);
  while (ch1Slice.length && (!ch1Slice[ch1Slice.length - 1].trim() || /^<!--\s*story-build:chapter\b/.test(ch1Slice[ch1Slice.length - 1].trim()))) ch1Slice.pop();
  const ch1Text = ch1Slice.join('\n');
  const chRange = idx => (secs[idx] ? `第 ${idx + 1} 章（L${secs[idx].at + 1}–L${secs[idx + 1]?.at ?? storyLines.length}）` : `第 ${idx + 1} 章（待定位）`);
  const ch1Questions = (ch1Contract.questions ?? []).map((q, i) => `   - Q1.${i + 1}: ${q}`);
  const reportName = path.posix.basename(reportRel);
  const instBase = relDisplay(projectRoot, baseRoot(projectRoot));
  const devopsDir = path.posix.dirname(instBase);
  const knowledgeManifestRel = `${devopsDir === '.' ? '' : `${devopsDir}/`}knowledge/manifest.yaml`;
  const rulesRel = `${instBase}/rules/story-reader-rules.yaml`, chaptersRel = `${instBase}/skills/story/contracts/story-chapters.json`;
  const hasDocRefresh = fs.existsSync(path.join(featureRoot(projectRoot, feature), 'AR', 'story-src', 'doc-refresh.md'));
  const docRefreshRel = `${featRel}/AR/story-src/doc-refresh.md`;
  const modeNote = mode === 'initial'
    ? `3. **第三步（通读第 5–10 章并冻结首答后核源与完整判据）**：先按下方真实路径完整读取 \`${rulesRel}\`（全部 ${checks.length} 条语义判据真源）与 \`${chaptersRel}\`（十章合同与章级维度），按第 5–10 章行界通读后文与附录、从正文动作反查精确契约，再按中性依据定位回查采用材料、有效人答、会议记录与蓝图核对；核源不得丢项，也不得修改已冻结的首答与第 2–4 章判断。`
    : `3. **第三步（通读第 5–10 章并冻结首答后核对变更、完整判据与前报 \`${mode}\`）**：按下方真实路径完整读取 \`${rulesRel}\`（全部 ${checks.length} 条语义判据真源）与 \`${chaptersRel}\`，通读第 5–10 章与附录全文重核十章，再按中性依据定位核对依据，并对照 \`previous_report\`（\`${previousReportRel || '无'}\`）逐条核实阻断与开放发现（禁止只核对前报不复核全文）。`;
  const ch1Refs = [];
  for (const line of ch1Slice) {
    const figM = /^<!--\s*story-figure:([A-Za-z0-9][\w-]*):begin\s*-->$/.exec(line.trim());
    if (figM) {
      const svgRel = `${featRel}/AR/figures/${figM[1]}.svg`;
      if (fs.existsSync(path.join(projectRoot, ...svgRel.split('/')))) ch1Refs.push(`- 首章正式图同源增强件：\`${svgRel}\``);
    }
    for (const imgM of line.matchAll(/!\[[^\]]*\]\((?:<([^>]+)>|([^)\s]+))\)/g)) {
      const target = String(imgM[1] || imgM[2] || '').trim();
      if (!target || /^https?:\/\//i.test(target)) continue;
      const resolved = path.posix.normalize(path.posix.join(`${featRel}/AR`, target));
      if (!resolved.startsWith('..') && fs.existsSync(path.join(projectRoot, ...resolved.split('/')))) {
        ch1Refs.push(`- 首章附图原件：\`${resolved}\``);
      }
    }
  }
  const ch1UniqueRefs = [...new Set(ch1Refs)];
  const bodyLines = [
    `# Story 独立人读审查任务（${feature} · 范围以本文件为准，直接写唯一报告文件，禁止把正文贴入聊天）`,
    '',
    `- \`feature\`: ${feature} | \`mode\`: ${mode} | \`scope\`: full_story（全篇十章人读审查；单图布局/视觉复核由独立的 \`--figure\` 派单承担） | \`blueprint\`: r${blueprintRev} (${String(blueprintSha).slice(0, 20)}…)`,
    `- \`target\`: \`${featRel}/AR/story.md\` | \`ch1_range\`: L${ch1.at + 1}–L${ch1End}`,
    `- \`text_key\`: \`${textKey}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 首读与核查顺序（盲读优先：先区分首次读与原调用续办，再按章节顺序核，最后回查依据与完整规则）',
    `0. **先区分首次读还是原调用续办**：先查看本轮报告文件 \`${reportRel}\` 是否已有本调用此前写下的 \`## 第一章首答\` 或后续章节记录。若尚无既有记录，从第一步首次限读开始；若原调用已有既有记录，**只读自己的既有答案，禁止提前翻看未读后章**：「保留已经写下的判断，从第一项尚未完成的阅读继续。只在原报告追加。」全篇审完后仅回填顶部第 2–3 行预留槽位（\`conclusion:\` 与 \`enhance_figures:\`），严禁重写或删改已写下的 \`## 第一章首答\`。`,
    `1. **第一步（首次读时限读下方附上的第 1 章完整原文并冻结首答，暂不开第 2–10 章、规则细则、人答、会议、材料、前报或蓝图）**：只凭现在这章，说清谁原来遇到什么困难，软件在哪一步带来什么能力或改变，最早看见什么，凭什么知道目标已经达到。把当前还不知道的地方原样留下。先在本报告 \`${reportRel}\` 顶部预留三行键槽（第 1 行写 \`content_key: ${contentKey}\`，第 2 行 \`conclusion:\` 与第 3 行 \`enhance_figures:\` 保持留空待全篇审完后回填），空一行后写下 \`## 第一章首答\` 并确认写盘成功，再继续取第 2 章（禁止回填或删改首答；若实际提前读到后文或依据使首读失效，须在原报告如实交回失败与影响）：`,
    ...ch1Questions,
    `2. **第二步（冻结首答后，按第 2–4 章行界依次逐章读取并写当章判断）**：${chRange(1)} → ${chRange(2)} → ${chRange(3)}。每读完一章只记录当章理解（当章明文、合理推断与当章尚不明白之处），禁止先看第 5–10 章或用后文替第 2–4 章补答；后文造成的理解变化留到第三步通读后的对照处另行记录。`,
    modeNote,
    '',
    `## 本轮唯一首读原文（第 1 章完整内容 · \`${featRel}/AR/story.md\` L${ch1.at + 1}–L${ch1End}）`,
    ...(ch1UniqueRefs.length ? ['', '首章实际引用的可读图表原件（仅限本章，禁止预读后章或全图清单）：', ...ch1UniqueRefs, ''] : []),
    '---',
    ch1Text,
    '---',
    '',
    '## 第三步（首答与第 2–4 章冻结后再查）后续章节与中性依据定位',
    `- **后续章节行界（\`${featRel}/AR/story.md\`）**：${secs.slice(resolvedCh1Idx + 1).map((_, i) => chRange(resolvedCh1Idx + 1 + i)).join('；') || '（见全文）'}`,
    `- **完整读者判据与章节合同（第三步必读真源，首送不预抄全文）**：\`${rulesRel}\`（全部 ${checks.length} 条语义判据）、\`${chaptersRel}\`（十章合同、边界与章级维度）`,
    `- **蓝图与原生评审投影**：\`${featRel}/blueprint/component-blueprint.review.md\`、\`${featRel}/blueprint/component-blueprint.yaml\``,
    `- **材料索引与更新记录（按同版采用关系核源，不预展清单或结论）**：\`${featRel}/AR/story-src/materials.json\`${hasDocRefresh ? `、\`${docRefreshRel}\`` : `（有会议/刷新时见 \`${docRefreshRel}\`）`}`,
    `- **有效人答**：\`${featRel}/AR/story-src/state.json#answers\``,
    ...(previousReportRel ? [`- **上一有效报告定位**：\`${previousReportRel}\``] : []),
    `- **已启用知识清单定位（第三步按需核对）**：\`${knowledgeManifestRel}\`（按 \`entries\` 中 \`status: enabled\` 条目核对；首答与第 2–4 章冻结前禁止翻看）`,
    '',
    '## 正文正式图与同图增强裁决（第三步通读时核对）',
    `- 按本篇读取顺序（第 1 章只看上方原文；第 2–4 章与第 5–10 章逐段读 \`${featRel}/AR/story.md\` 内的 \`<!-- story-figure:<ID>:begin -->\` 正式图与邻文，不预列全篇图清单以免泄漏后文）走查主路径与回路。`,
    `- 结合每张正式图与邻文分辨三类情形：① 漏关系或图义写反，退原作者先修正文正式 Mermaid；② 图义完整且能追清的正式图直接保留 Mermaid（不以图型、节点数或“可能拥挤”触发转换）；③ 业务义项齐全而走错边、看漏回流或混淆权限导致排布难追时（若有 \`${featRel}/AR/figures/<ID>.svg\` 同源可读画面一并核对；仅看 Mermaid 源码时须推演多方回边与交叉误读风险，不得只凭源码断定普通渲染清楚），在报告第 3 行 \`enhance_figures:\` 点名对应正式图 ID 并附位置与误读风险；无需增强或全文无正式图时固定写 \`enhance_figures: none\`。`,
  ];
  const footerLines = [
    '## 报告头与完成回件（只直写 `report_path`，须附实质审读正文）',
    '报告开头必须包含三行键值：',
    '```text',
    `content_key: ${contentKey}`,
    'conclusion: pass   # 或 fail',
    'enhance_figures: none   # 或逗号分隔的正式图 ID，如 FIG-1,FIG-2',
    '```',
    '按本次发现的实质阻断计数。只因提前见到答案而失去首读条件时，原答照留，写明过程失效及影响，结论为 fail，实质阻断为零（`blocker_count=0`）。另有稿件错误时逐项指出位置、误读后果与责任，按实计数。',
    `任务完成时仅在调用结束返回四字段短回件（report_path 写文件名 \`${reportName}\`）：`,
    `\`{"status":"ok","report_path":"${reportName}","sha256":"<64位小写hex>","blocker_count":<整数>}\``,
  ];
  return `${[...bodyLines, '', ...footerLines].join('\n')}\n`;
}

export function figureReviewTaskV1({
  feature, featRel, figureId, textKey, assetSha256, contentKey, reportRel,
  svgRel = null, deps = [], assetProblems = [], previousReportRel = null, pngCandidateRel = null, diagramLines = [], neighborLines = [], sectionRange = '',
}) {
  const reportName = path.posix.basename(reportRel);
  const frozenSvgRel = svgRel || `${featRel}/AR/figures/${figureId}.svg`;
  const defaultViewedRel = pngCandidateRel || frozenSvgRel;
  const bodyLines = [
    `# Story 单图增强独立复核任务（${feature} · ${figureId} · 禁止派单者与执行者同身份）`,
    '',
    `- \`feature\`: ${feature} | \`figure_id\`: \`${figureId}\``,
    `- \`text_key\`: \`${textKey}\``,
    `- \`asset_sha256\`: \`${assetSha256}\``,
    `- \`content_key\`: \`${contentKey}\``,
    `- \`report_path\`: \`${reportRel}\`${previousReportRel ? ` | \`previous_report\`: \`${previousReportRel}\`` : ''}`,
    '',
    '## 必核对象与本轮冻结快照资产（只读本轮快照，不回读活动目录可变原件）',
    `- SVG 增强快照：\`${frozenSvgRel}\``,
    ...(pngCandidateRel ? [`- 同源 PNG 渲染快照：\`${pngCandidateRel}\`（优先使用读图工具实看）`] : []),
    ...(deps.length ? deps.map(d => `- 本地引用资产快照：\`${d.path}\` (sha256:${d.sha256})`) : ['- 本地引用资产：无']),
    `- 邻接正文与所在节定位：\`${featRel}/AR/story.md\`${sectionRange ? `（${sectionRange}）` : ''}（对照正式 Mermaid 核业务关系、节点分支与异常语义是否完全一致）`,
    ...(assetProblems.length ? [`- 当前静态/安检问题：${assetProblems.join('；')}`] : []),
    ...(neighborLines.length ? ['', '### 邻接正文摘录', ...neighborLines] : []),
    ...(diagramLines.length ? ['', '### 正式 Mermaid 正本', '```mermaid', ...diagramLines, '```'] : []),
    '',
    '## 视觉核验分级要求（二选一，严禁虚构视觉结论）',
    '1. **能看到该版渲染图时**（宿主读图工具可直接打开本轮冻结 SVG 快照或同源 PNG 渲染快照）：实看布局、连线箭头、标注遮挡与阅读收益，填写 `visual_verification: rendered_view` 与实际看到的本轮快照 `viewed_artifact:` 路径，并在正文写明实看图面事实。',
    '2. **图面不可达时**（如当前宿主 `read_image` 拒接 `.svg` 且无可用渲染快照）：完整核对本轮快照 SVG XML/viewBox/源码结构、坐标分区排布及与 Mermaid 和邻接正文的业务语义一致性，填写 `visual_verification: source_only`、`viewed_artifact: none`，写明尝试过的路径、不可达原因、源码核对依据及「视觉收益待证」。',
  ];
  const footerLines = [
    '## 报告头与完成回件（只直写 `report_path`，须附实质复核正文）',
    '报告开头必须包含五行键值：',
    '```text',
    `content_key: ${contentKey}`,
    `figure_id: ${figureId}`,
    'conclusion: pass   # 或 fail',
    'visual_verification: rendered_view   # 或 source_only',
    `viewed_artifact: ${defaultViewedRel}   # source_only 时写 none`,
    '```',
    '按本次发现的实质阻断计数。只因提前见到答案而失去首读条件时，原答照留，写明过程失效及影响，结论为 fail，实质阻断为零（`blocker_count=0`）。另有稿件错误时逐项指出位置、误读后果与责任，按实计数。',
    `任务完成时仅在调用结束返回四字段短回件（report_path 写文件名 \`${reportName}\`）：`,
    `\`{"status":"ok","report_path":"${reportName}","sha256":"<64位小写hex>","blocker_count":<整数>}\``,
  ];
  return `${[...bodyLines, '', ...footerLines].join('\n')}\n`;
}
