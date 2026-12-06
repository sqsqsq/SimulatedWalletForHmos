/**
 * 交付门 —— 交付前核成文依据与独立审查，以及通过之后的交付选择。
 *
 * 按**动作**分而不按文件在不在推断阶段：登记前跑的是普通 check，那时独立审查还没发生。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { isSystemRequirement, readJson } from './context.mjs';
import { basisDriftProblems, designSource, designStatusLines } from './design-source.mjs';
import { reviewResult } from './independent-review.mjs';
import { canonicalStoryBytes, readingWork } from './figure-view.mjs';

const CONTRACT_URL = new URL('../../../contracts/story-chapters.json', import.meta.url);

function deliveryOptions(ctx, remote) {
  const opts = (ctx.contract ?? readJson(CONTRACT_URL, null))?.delivery_options;
  if (!Array.isArray(opts) || !opts.length) {
    throw new Error('contracts/story-chapters.json：delivery_options 缺失或为空，无法生成交付选项');
  }
  return opts.filter(o => remote || !o.remote_only);
}

/**
 * 交付门通过之后往哪走 —— 已有明确授权按其范围继续，没指定后续目标才问；打印这一问的选项，**不替人选**。
 *
 * 系统需求可以送审（归档）或先送审再继续；本地单没有送审，只有本地交付。已有授权覆盖的直接用，
 * 业务审批与普通实施授权分开。评审人的表态之后由 `/story update` 承接。
 * 这是脚本给的确定性文本，与 `story_flow.py status` 同一口径。
 */
export function deliveryNextSteps(ctx) {
  const work = readingWork(ctx.featureRoot);
  const remote = readJson(ctx.flowPath, null) !== null && isSystemRequirement(ctx.args.feature);
  const storyPath = ctx.storyPath ?? path.join(ctx.featureRoot, 'AR', 'story.md');
  const canon = fs.existsSync(storyPath) ? canonicalStoryBytes(ctx.featureRoot) : null;
  const svgActive = Boolean(canon && !canon.problems.length && canon.bytes && !fs.readFileSync(storyPath).equals(canon.bytes));
  const reqFile = ctx.projectRoot ? path.relative(ctx.projectRoot, storyPath).replace(/\\/g, '/') : `doc/features/${ctx.args.feature}/AR/story.md`;
  const baseCmd = `npx ts-node scripts/goal-mode-entry.ts --project-root <根> --framework-root <根>/framework --feature <FID> --prepare-scope --completion-target request`;
  const scopeLines = svgActive
    ? ['  施工路径前置（SVG 阅读视图仍激活，AR/story.md 磁盘物理字节与已登记归一字节不一致；暂缓给出可执行 `--prepare-scope` 命令，只送审或暂不推进照常）：',
       `  先执行 \`story-build view --mode mermaid --feature ${ctx.args.feature}\` 恢复正式 Mermaid 字节，再重跑 \`story-build check --deliver --feature ${ctx.args.feature}\` 核登记身份与字节。`]
    : [`  施工范围准备（在 \`framework/harness\` 执行，\`--requirement-file\` 用已登记 \`${reqFile}\`）：`,
       `  - 实现方案（双正文）：\`${baseCmd} --requested-phases spec,plan --requested-results spec.md --requested-results plan.md --requirement-file ${reqFile}\``,
       '  - 单篇只传对应阶段与文件名（`--requested-phases spec --requested-results spec.md` 或 `--requested-phases plan --requested-results plan.md`）；typed-only 只传原生机器目标名。'];
  return ['', '[story-build check] 交付门通过。已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择（停等表）：', '',
    ...deliveryOptions(ctx, remote).map(o => `  - ${o.label}：${o.desc}`), ...(remote ? [] : ['  （本地单没有送审）']),
    '  - 提出修改意见或补充新业务决定：转入 /story update 先修订蓝图再同步 Story（不手写人答或自建笔记冒充；规则见 phases/design.md「五、独立审查、登记与交付」）',
    '  选定之后怎么执行见 phases/design.md「六、交付门之后：施工单位设计准备与 Spec/Plan」。',
    ...scopeLines,
    ...(work.complete ? [] : ['', `阅读提示：另有未点名的本地同图增强未收尾（${work.next}）；不阻断当前交付，可按需补齐或切回 Mermaid。`]), ''].join('\n');
}

/**
 * 交付门 —— 成文依据还是登记时那一份吗，这一份的独立审查给出可消费的结论了吗。
 *
 * 设计来源不成立、登记之后蓝图 / 输入 / 知识 / 被审文件变了，都拦：登记说的已经不是现在这份。
 * 审查结论只读当前对象的 Story 报告：pass 放行，warn 放行并列出建议，宿主没有审查能力时的未审放行并披露，其余照结果拦。
 *
 * @returns {Promise<{problems: string[], notes: string[]}>}
 */
export async function deliveryProblems(ctx) {
  const flow = readJson(ctx.flowPath, null);
  if (flow?.status !== 'story_written') {
    return { problems: ['还没登记成文——交付的是登记过的那一份，先跑 `story_flow.py story` 登记'], notes: [] };
  }
  const source = designSource(ctx);
  const drift = source.problems.length ? source.problems : basisDriftProblems(ctx);
  if (drift.length) return { problems: drift, notes: [] };
  // 草稿可以业务送审；准入状态与原生问题照实写进交付说明，施工准备前由设计职责走到准入
  const design = source.admitted ? [] : [`设计状态：${designStatusLines(source).join('\n')}——业务送审照常，施工准备前由设计职责走到准入`];
  const review = reviewResult(ctx);
  if (['pass', 'warn', 'unreviewed'].includes(review.result) && flow.review_material_key && review.material_key
    && review.material_key !== flow.review_material_key) {
    return { problems: ['当前独立审查材料键与已登记键不一致：按当前依据重新 prepare 复核并运行 `story_flow.py story` 重新登记'], notes: design };
  }
  if (review.result === 'pass') return { problems: [], notes: design };
  if (review.result === 'warn') {
    return { problems: [], notes: [`独立审查带非阻断建议通过：${review.detail}`, ...design] };
  }
  if (review.result === 'unreviewed') return { problems: [], notes: [`${review.detail}——已写进 Story 交付章的审查状态`, ...design] };
  return { problems: [`独立审查结果 ${review.result}：${review.detail}`], notes: design };
}
