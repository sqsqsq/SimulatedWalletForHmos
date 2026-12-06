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

const OPTS = [
  ['submit', '送审', '把这份需求送到需求系统，评审人在那里表态', false, [], []],
  ['design_handoff', '完整设计交接', '把已准入的设计准备成可施工的施工单位，不开始施工', false, [], []],
  ['spec_plan', '实现方案', '设计准备之后为每个施工单位完成 Spec 与 Plan，止于 Plan、不进入 Coding', true, ['spec', 'plan'], ['spec.md', 'plan.md']],
  ['full_impl', '完整实现', '在授权范围内从设计准备一直推进到开发完成', true, ['spec', 'plan', 'coding', 'review', 'ut', 'testing'], []],
  ['pause', '暂不推进', '停在这里，之后可以接着做', false, [], []],
];

/** 交付选项与预期结果集合的唯一纯真源（供 `deliveryNextSteps` 与测试观察共同消费）。 */
export const deliveryOptions = (remote = false) => OPTS
  .filter(([id]) => remote || id !== 'submit')
  .map(([id, label, desc, construction, phases, expected_results]) => ({ id, label, desc, construction, phases, expected_results }));

const isGatePrompt = p => {
  const t = String(p ?? '');
  const hits = OPTS.filter(([, label]) => t.includes(label)).length;
  return /交付选择|交付门|停等表/.test(t) || hits >= 2 || (/(?:后续目标|往哪走|接下来|选定)/.test(t) && hits >= 1);
};

function matchSelection(raw, remote) {
  const s = String(raw ?? '').replace(/(?:不生成|不做|不用|不要|无需|非|不走|不进|不进入)\s*[A-Za-z0-9_.\u4e00-\u9fa5-]+/g, '');
  const hits = deliveryOptions(remote).filter(o => s.includes(o.label) || (o.id === 'submit' && /只?送审|仅送审|送审归档/.test(s)));
  if (hits.length > 1) return null;
  if (hits.length === 1) return { option_id: hits[0].id, label: hits[0].label, phases: [...hits[0].phases], expected_results: [...hits[0].expected_results] };
  const typed = /typed[- ]?only|只要(?:原生)?机器(?:阶段)?结果|不要正文/i.test(s);
  const spec = /(?:只要|只做|仅|授权)\s*spec(?:\.md)?|\bspec\.md\b/i.test(s);
  const plan = /(?:只要|只做|仅|授权)\s*plan(?:\.md)?|\bplan\.md\b/i.test(s);
  if (/双正文|Spec\s*[与和及+]\s*Plan/i.test(s) || (spec && plan)) return { option_id: 'spec_plan', label: '实现方案', phases: ['spec', 'plan'], expected_results: typed ? [] : ['spec.md', 'plan.md'] };
  if (spec || plan) return { option_id: spec ? 'spec_only' : 'plan_only', label: spec ? '只要 Spec' : '只要 Plan', phases: [spec ? 'spec' : 'plan'], expected_results: typed ? [] : [spec ? 'spec.md' : 'plan.md'] };
  return null;
}

/** 消费同段 `accepted` 原问实答或初始请求，返回唯一确定的交付范围或 `undetermined`（范围未定）。 */
export function resolveDeliverySelection(evidence, { remote = false } = {}) {
  if (evidence == null) return null;
  const fail = (source, reason) => ({ status: 'undetermined', option_id: null, label: null, phases: [], expected_results: [], source, reason });
  if (evidence.replies_status === 'unknown') return fail('none', '同段答复存在归属未知项，范围未定');
  const gate = (Array.isArray(evidence.replies) ? evidence.replies : []).filter(r => isGatePrompt(r?.prompt));
  const [src, text, why] = gate.length ? ['reply', gate[gate.length - 1]?.text, '交付门答复无法唯一映射到交付选项']
    : evidence.initial_request_status === 'ok' && evidence.initial_requests?.length === 1 ? ['initial_request', evidence.initial_requests[0]?.text, '初始请求未明确唯一交付范围']
    : ['none', null, '缺少可核实的交付选择或初始请求证据'];
  const hit = text === null ? null : matchSelection(text, remote);
  return hit ? { status: 'determined', ...hit, source: src } : fail(src, why);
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
    ...deliveryOptions(remote).map(o => `  - ${o.label}：${o.desc}`), ...(remote ? [] : ['  （本地单没有送审）']),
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
