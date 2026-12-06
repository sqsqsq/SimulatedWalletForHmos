/**
 * story 的登记、核对与校验 —— 围绕**一份文档写成**这件事的命令。
 *
 * ## 成文怎么走
 *
 * 设计输入交出、蓝图可读且评审投影有效之后，`skeleton` 给出成文要用的当前输入、建映射卡空壳与固定十章 `AR/story.md`（含待写标记与第 10 章附录机器区）；
 * 作者写完映射卡后直接在 `AR/story.md` 按业务关系替换待写标记，随时运行 `project` 幂等同步正式图块编号、附录机器投影与章节序号，
 * 并用 `check --draft` 增量核对已写章节；十章写完回看后跑默认 `check` 与 `review --action prepare` 定稿。
 *
 * ## 判据的边界
 *
 * 这里只判**确定性不变量**：章标题与顺序、编号、附录结构、图片身份与落点、
 * 语言红线、写作设计与材料清单形态、登记之后改过没有。凡是要读懂内容才判得了的
 * ——讲清没讲清、贴不贴合、图题说的是不是这张图——都不在这里，归 verifier 的
 * 语义判据与真实结果观察。用字符串近似语义，模型只会照着字符串改。
 *
 * ## 命令
 *
 * | 命令 | 做什么 |
 * |------|--------|
 * | `skeleton` | 预检流程与材料；建映射卡空壳与十章 `AR/story.md`（每章稳定章锚 + 待写标记 + 附录机器区），给出当前输入 |
 * | `project` | 幂等同步正式图块编号、附录机器投影与章节序号 |
 * | `check` | 上面那几条确定性不变量（`--draft` 仅放过未动笔章待写标记） |
 * | `number`| 给 `story.md` 重编号：章序按合同、小节序按出现顺序、图题按全篇顺序 |
 * | `basis` | 输出这一刻的成文依据（设计引用、设计采用的来源、知识摘要），登记与路由用它 |
 * | `registration-check` | 登记前的组合只读核对：全篇检查（登记口径）→ 独立审查结果 → 成文依据，一个进程按序跑，输出一行 JSON |
 * | `review`| 独立人读审查：`--action prepare` 定稿并准备原生审查请求，`--action check` 核这一次的审查结果 |
 * | `view` | 正式图的两种形态：`--mode prepare` 给未管理的 Mermaid 图建源（`--id` 从源重建一块），`mermaid` 按源重铺，`svg` 把验收成立的图换成同 ID 的增强 SVG，`toggle` 一键切换；`status` 列每张图的增强进度，`review-request` / `review-check` 生成与核对 SVG 验收 |
 * | `archive` | 唯一的归档入口：交付门 → 取外部当前内容 → 发布前核 → 对接层上传与读回 → 核回执 → 登记归档态 |
 *
 * 除 `view` 外的命令都由最外层一次持有视图：动手前回到正式形态（正式的编号、登记、核对、交付与上传只认它），
 * 结束或失败后恢复可用的增强 SVG；被它调起的子命令（环境变量 `STORY_VIEW_OWNER`）不各自恢复。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { flowProblems } from './flow/check.mjs';
import {
  chapterTag, pendingMark, renumberStory,
} from './story/document.mjs';
import {
  CommandFailure, createContext, fail, isSystemRequirement, readJson, readText, shellArg,
} from './story/context.mjs';
import { designGaps, projectAppendix } from './story/appendix.mjs';
import { currentBasis, designSource, flowMaterials } from './story/design-source.mjs';
import {
  discloseInStory, preparedRecord, prepareReview, reviewResult, reviewStatusBlock, setReader,
} from './story/independent-review.mjs';
import {
  fetchBatchDir, latestOf, materialsNotReady, missingSourceLine, originRows, relFromFeature, sourceStatus,
} from './story/sources.mjs';
import { nextSteps } from './story/chapter.mjs';
import { cmdCheck, storyCheck } from './story/check.mjs';
import { readWritingPlan, useEffectiveChapters, writingPlanShell } from './story/writing-plan.mjs';
import { storyInputs } from './story/story-inputs.mjs';
import {
  ensureMermaid, readingWork, reviewCheck, reviewRequest, svgFigureIds, switchView, VIEW_MODES, writeLauncher,
} from './story/figure-view.mjs';
import { runPython, VIEW_OWNER, viewOwnerKey } from './flow/client.mjs';
import { baseRoot, relDisplay } from '../../../../hooks/shared/paths.mjs';

const REVIEW_ACTIONS = ['prepare', 'check'];
/** 命令与它做什么、要哪些命令参数（必需的写在 need）；解析与帮助读同一张表。无原型：只认表里自己的键。 */
const COMMANDS = Object.assign(Object.create(null), {
  skeleton: { what: '预检流程、材料与设计来源，全过才建写作设计空壳、十章骨架（含第 10 章附录机器区），并给出当前输入与下一步' },
  project: { what: '幂等同步正式图块编号、附录机器投影与章节序号（保留未动笔章节的待写标记）' },
  number: { what: '给 AR/story.md 重编号：固定按章节合同十章顺排 1..10，小节与图题按出现顺序' },
  check: { what: '只读核对确定性不变量；加 --draft 放过未动笔章待写标记，加 --deliver 判能不能交付，加 --registering 按登记前口径核',
    opts: ['--draft', '--deliver', '--registering', '--json'] },
  basis: { what: '输出这一刻的成文依据（一行 JSON），登记与路由用它' },
  'registration-check': { what: '登记前的组合只读核对：全篇检查（登记口径）→ 独立审查结果 → 成文依据，一个进程按序跑，输出一行 JSON' },
  review: { what: `独立人读审查（--action ${REVIEW_ACTIONS.join('|')}）`, need: ['--action'],
    opts: ['--reader', '--reader-reason', '--reader-mode', '--report-dir', '--previous-valid'] },
  view: { what: `切换、准备、查看或验收图的形态（--mode ${VIEW_MODES.join('|')}）`, need: ['--mode'], opts: ['--id', '--creator'] },
  archive: { what: '交付门 → 取外部当前内容 → 发布前核 → 对接层上传与读回 → 核回执 → 登记归档态（只用于需求系统单）',
    need: ['--mcp-token'], opts: ['--reply', '--with-design-reference'] },
});
/** 选项：值的写法与作用；值以 -- 开头时写成 `--选项=值`。 */
const OPTIONS = Object.assign(Object.create(null), {
  '--feature': ['<需求名>', '需求目录名（doc/features/<需求名>）'],
  '--project-root': ['<路径>', '工程根，不给时按入口所在工程'],
  '--draft': [null, '撰写中途增量检查：允许未动笔章保留初始待写标记，仅对已写章节与附录机器区做完整检查'],
  '--deliver': [null, '交付门：在 check 之上再核登记、依据与独立审查结果'],
  '--registering': [null, '登记前核：story_flow.py story 登记时用'],
  '--json': [null, '机器调用：只输出一行 JSON（成功状态、notes、problems），保留原退出码；普通人读输出仍走不带它的调用'],
  '--action': ['<动作>', '审查动作'],
  '--report-dir': ['<项目相对路径>', '审查报告写到哪个目录（不给时按宿主约定）'],
  '--previous-valid': [null, '仅用于 review --action check：按流程契约中开轮前的上一有效比较轮做只读核对'],
  '--reader': ['task|unavailable', 'prepare 必需：你按宿主实际工具说明核过的独立读者情况——能读业务材料、能写本次报告、并能取得完整完成回复的隔离读者写 task；缺任一条件写 unavailable'],
  '--reader-reason': ['<原因>', '--reader unavailable 时必需：实际缺什么（缺工具、任务合同不接受、调用被明确拒绝）'],
  '--reader-mode': ['continue|replace', '可选（用于 prepare）：显式声明续接原独立读者（continue）或更换隔离读者从头重读（replace）；无前报时默认 initial'],
  '--mode': ['<模式>', '图的形态或动作'],
  '--id': ['<图块 ID>', '只作用于这一块图'],
  '--creator': ['<引用>', '仅用于 view --mode review-request：记录 SVG 制作者或制作会话引用，与图审 executor 核对隔离'],
  '--mcp-token': ['<token>', '对接层访问需求系统用，不打印'],
  '--reply': ['<原话>', '人看过外部改动、确认仍要覆盖时的原话，逐字'],
  '--with-design-reference': [null, '本单已有交付请求要附设计参考时带上；系统要求附时不必带'],
});
const KEY = { '--project-root': 'projectRoot', '--mcp-token': 'token', '--report-dir': 'reportDir', '--reader-reason': 'readerReason',
  '--reader-mode': 'readerMode', '--with-design-reference': 'withDesignReference', '--previous-valid': 'previousValid' };
const SELF_FILE = fileURLToPath(import.meta.url);
const SELF_REL = path.relative(process.cwd(), SELF_FILE).replace(/\\/g, '/');
const SCRIPT = `node ${SELF_REL && !SELF_REL.startsWith('..') && !path.isAbsolute(SELF_REL) ? SELF_REL : SELF_FILE}`;

function usage(command) {
  if (!COMMANDS[command]) {
    return [`用法: ${SCRIPT} <命令> --feature <需求名> [--project-root <路径>] [命令参数]`, '命令:',
      ...Object.entries(COMMANDS).map(([c, d]) => `  ${c.padEnd(9)}${d.what}`),
      `各命令的参数: ${SCRIPT} <命令> --help`].join('\n');
  }
  const { what, need = [], opts = [] } = COMMANDS[command];
  const line = (o, req) => `  ${o}${OPTIONS[o][0] ? ` ${OPTIONS[o][0]}` : ''}${req ? '  必需' : ''}  ${OPTIONS[o][1]}`;
  return [`用法: ${SCRIPT} ${command} --feature <需求名> ${need.map(o => `${o} ${OPTIONS[o][0]}`).join(' ')}`.trimEnd()
      + ` [--project-root <路径>]${opts.map(o => ` [${o}${OPTIONS[o][0] ? ` ${OPTIONS[o][0]}` : ''}]`).join('')}`,
    what, '参数:', line('--feature', true), ...need.map(o => line(o, true)), line('--project-root'),
    ...opts.map(o => line(o)), '值以 -- 开头时写成 --选项=值；参数含空格或引号时按所用 shell 的规则加引号'].join('\n');
}

/**
 * 解析在任何动作之前完成：未知选项、重复、缺值、不适用于这个命令、缺必需项都在这里报，
 * 什么都不执行——拼错 `--deliver` 不会悄悄跑成普通 check。错误只点选项名，不回显值。
 */
function parseArgs(argv) {
  const command = argv[2] ?? '';
  const rest = argv.slice(3);
  if (command === '--help' || command === '-h' || rest.includes('--help') || rest.includes('-h')) {
    return { help: usage(command) };
  }
  if (!COMMANDS[command]) fail(`不认识的命令${command ? '' : '（没给）'}——${usage('')}`);
  const { need = [], opts = [] } = COMMANDS[command];
  const allowed = new Set(['--feature', '--project-root', ...need, ...opts]);
  const args = { command };
  const seen = new Set();
  const bad = (why) => fail(`${command}：${why}——用法见 \`${SCRIPT} ${command} --help\``);
  for (let i = 0; i < rest.length; i++) {
    const [name, inline] = rest[i].startsWith('--') && rest[i].includes('=')
      ? [rest[i].slice(0, rest[i].indexOf('=')), rest[i].slice(rest[i].indexOf('=') + 1)] : [rest[i], undefined];
    if (!OPTIONS[name]) bad(name.startsWith('-') ? `不认识的选项 ${name}` : `第 ${i + 1} 个参数不属于任何选项`);
    if (!allowed.has(name)) bad(`${name} 不用于 ${command}`);
    if (seen.has(name)) bad(`${name} 给了两次`);
    seen.add(name);
    const key = KEY[name] ?? name.slice(2);
    if (OPTIONS[name][0] === null) {
      if (inline !== undefined) bad(`${name} 不带值`);
      args[key] = true;
    } else if (inline !== undefined) {
      if (!inline) bad(`${name}= 后面缺值`);
      args[key] = inline;
    } else if (i + 1 >= rest.length || rest[i + 1].startsWith('--')) {
      bad(`${name} 后面缺值（值以 -- 开头时写成 ${name}=<值>）`);
    } else {
      args[key] = rest[++i];
    }
  }
  const missing = ['--feature', ...need].filter(o => !seen.has(o));
  if (missing.length) bad(`缺 ${missing.join('、')}`);
  return args;
}

/**
 * 编号由机器铺，作者只写业务名标题与图题。
 *
 * 幂等：已经对的文件重跑一个字节都不改，所以放在登记步跑第二遍也无副作用。
 */
function cmdNumber(ctx) {
  const before = readText(ctx.storyPath);
  if (before === null) fail(`AR/story.md：不在（${ctx.storyPath}）——编号作用在 skeleton 建出的 story 上`);
  // 固定十章名与章序按章节合同顺排 1..10，不做章块重排、不跳号
  const after = renumberStory(before, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []);
  if (after === before) {
    process.stdout.write('[story-build number] 编号已经是对的，未改动\n');
    return;
  }
  fs.writeFileSync(ctx.storyPath, after, 'utf-8');
  const was = before.split(/\r?\n/);
  const changed = after.split(/\r?\n/).filter((l, i) => l !== was[i]).length;
  process.stdout.write(`[story-build number] 重编号 ${changed} 行（章序按章节合同固定十章 1..10，节序按出现顺序，图序按全篇顺序）\n`);
}

// --------------------------------------------------------------------------
// skeleton / project：骨架与幂等同步
// --------------------------------------------------------------------------

/**
 * 幂等同步 AR/story.md：正式图建源（`view --mode prepare`）→ 附录机器区重投 → 章节与图题重编号。
 * 保留未动笔章节的 `<!-- 待写 -->` 标记，机器区手改时照常停下不覆盖。
 */
function cmdProject(ctx) {
  const before = readText(ctx.storyPath);
  if (before === null) fail('AR/story.md：不在——骨架由 skeleton 建，附录机器区投在它的附录章里');
  projectAppendix(ctx, before);
  const figures = switchView(ctx.featureRoot, 'prepare');
  if (figures.problems.length) fail(`正式图建源没有成立：\n  ${figures.problems.join('\n  ')}`);
  const story = readText(ctx.storyPath);
  const { text, zones } = projectAppendix(ctx, story);
  const after = renumberStory(text, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []);
  if (after !== story) fs.writeFileSync(ctx.storyPath, after, 'utf-8');
  process.stdout.write(`[story-build project] 附录机器区按当前真源重投 ${zones} 节`
    + `（正式图 ${figures.counts.mermaid + figures.counts.svg} 张，章节与图题序号已对齐）；机器区外的正文与待写标记不动\n`);
}

/**
 * 这一刻的成文依据（设计引用、设计采用的来源、知识摘要）输出成一行 JSON：`story_flow.py story` 登记时写进流程契约，
 * 流程路由拿它核登记之后换没换。设计来源不成立时照实失败。
 */
/** 跑一个子命令并收下它两路的原输出与结论：通过、判定没过（CommandFailure 或退出码 1），或脚本自身异常。 */
async function captured(run) {
  const out = [], err = [];
  const [stdout, stderr] = [process.stdout.write, process.stderr.write];
  const was = process.exitCode;
  process.exitCode = undefined;
  process.stdout.write = (chunk) => { out.push(String(chunk)); return true; };
  process.stderr.write = (chunk) => { err.push(String(chunk)); return true; };
  let status;
  try {
    await run();
    status = (process.exitCode ?? 0) === 0 ? 'passed' : 'failed';
  } catch (e) {
    status = e instanceof CommandFailure ? 'failed' : 'error';
    if (status === 'error') err.push(`[story-build] 脚本自身异常：${e?.stack ?? e}\n`);
  } finally {
    process.stdout.write = stdout;
    process.stderr.write = stderr;
    process.exitCode = was;
  }
  return { status, stdout: out.join(''), detail: [...out, ...err].join('').trim() };
}

/**
 * 登记前核（`story_flow.py story` 唯一调用）：全篇检查（登记口径）→ 独立审查结果 → 成文依据，在一个进程里按序跑、共用这一次的上下文，
 * 前一步不成立后面不跑。只读，不写登记、不准备审查、不改稿。输出一行 JSON
 * `{ok, steps: [{name: check|review|basis, status: passed|failed|error|not_run, detail}], review, basis}`，basis 只在全部成立时给；
 * 退出 0 全部成立，1 检查没过或审查结果不可消费，2 脚本自身异常。
 */
async function cmdRegistrationCheck(ctx) {
  const plan = [
    ['check', () => cmdCheck(ctx, { registering: true })],
    ['review', () => cmdReviewCheck(ctx)],
    ['basis', () => cmdBasis(ctx)],
  ];
  const steps = [];
  let review = null, basis = null, stop = false;
  for (const [name, run] of plan) {
    if (stop) { steps.push({ name, status: 'not_run', detail: '' }); continue; }
    const got = await captured(run);
    steps.push({ name, status: got.status, detail: got.detail });
    if (name === 'review') review = jsonIn(got.stdout);
    if (name === 'basis' && got.status === 'passed') basis = jsonIn(got.stdout);
    stop = got.status !== 'passed';
  }
  const failed = steps.find(s => s.status === 'failed' || s.status === 'error');
  process.stdout.write(`${JSON.stringify({ ok: !failed, steps, review, ...(failed ? {} : { basis }) })}\n`);
  process.exitCode = !failed ? 0 : failed.status === 'error' ? 2 : 1;
}

function cmdBasis(ctx) {
  const basis = currentBasis(ctx);
  if (basis.problems.length) fail(`设计来源不成立，成文依据取不到：\n  · ${basis.problems.join('\n  · ')}`);
  const { problems, ...rest } = basis;
  process.stdout.write(`${JSON.stringify(rest)}\n`);
}

/**
 * 独立人读审查（`story/independent-review.mjs`）。
 *
 * - `prepare`：先把审查对象定成最终版——正式图建源、附录重投、编号，全篇结构检查通过——再写审查任务，
 *   给出材料键与这一份回复的位置；最近一份可消费的 pass / warn 正是当前材料时给出原位置（reused）。`--reader` 是主执行者
 *   核过的独立读者情况：unavailable 时写未审披露。读者这次调用已结束、拿到的最终回复与所配文件是一份完整正文时，
 *   以同样参数再跑一次，它接收这份回复并给下一步。
 * - `check`：只读核这一次的审查结果，输出一行 JSON（`result`、`detail`），pass / warn / unreviewed 退出 0，其余退出 1。
 *   登记与交付门消费同一个结果。
 */
function cmdReview(ctx, finalizeView = null) {
  if (!REVIEW_ACTIONS.includes(ctx.args.action)) fail(`review 要 --action ${REVIEW_ACTIONS.join('|')}`);
  if (ctx.args.action === 'check') {
    if (ctx.args.readerMode !== undefined) fail('--reader-mode 只能用于 review --action prepare，不能用于 check');
    cmdReviewCheck(ctx, { previousValid: Boolean(ctx.args.previousValid) });
    return;
  }
  if (ctx.args.previousValid) fail('--previous-valid 只能用于 review --action check（只读核对），不能用于 prepare');
  const reader = readerOf(ctx.args);
  const readerMode = ctx.args.readerMode ?? null;
  if (readerMode !== null && !['continue', 'replace'].includes(readerMode)) fail('review --action prepare --reader-mode 只接受 continue 或 replace');
  // 准备记录坏了是输入故障：在定稿写盘之前停下，现场不动
  const before = preparedRecord(ctx);
  if (before.error) fail(before.error);
  // 正式图都有图源（未管理的 Mermaid 图建 .mmd 源），审查与归档读到的是同一套图
  const figures = switchView(ctx.featureRoot, 'prepare');
  if (figures.problems.length) fail(`正式图建源没有成立，审查对象还没成形：\n  ${figures.problems.join('\n  ')}`);
  // 定稿：先沿用记录里的审查状态定一次——已有结论正是当前对象时直接复用；否则按本次读者情况重写审查状态再定一次
  const finalize = () => {
    cmdProject(ctx);
    cmdNumber(ctx);
    discloseInStory(ctx);
    const { problems } = storyCheck(ctx, { registration: false, numbered: true });
    if (problems.length) fail(`结构检查没过，审查对象还没成形——先按 \`story-build check\` 的报错改：\n  · ${problems.join('\n  · ')}`);
  };
  finalize();
  // 本次读者情况改变了审查状态（未审披露出现、消失或原因变了）才再定稿一次；已有前报且 --reader unavailable 时不往正文写未审披露
  const restage = ({ allowDisclose = true } = {}) => {
    const prior = reviewStatusBlock(ctx).join('\n');
    setReader(ctx, allowDisclose ? reader : { kind: 'task' });
    const changed = prior !== reviewStatusBlock(ctx).join('\n');
    if (changed) finalize();
    if (!allowDisclose && reader.kind === 'unavailable') {
      ctx.disclosure = { reason: `没有可用的独立读者：${reader.reason}`, inStory: false };
    }
    return changed;
  };
  const out = prepareReview(ctx, { reportDir: ctx.args.reportDir, readerMode, restage, finalizeView });
  if (out.error) fail(out.error);
  const again = `story-build review --action prepare --reader ${reader.kind}${readerMode ? ` --reader-mode ${readerMode}` : ''}${reader.kind === 'unavailable' ? ' --reader-reason <同一原因>' : ''}`;
  process.stdout.write(`${JSON.stringify({ material_key: out.material_key, task: out.task, report_dir: out.report_dir,
    report_file: out.report_file, reader_mode: out.reader_mode, reused: out.reused, materials: out.rows.length,
    dispatch_file: out.dispatch_file, dispatch_text: out.dispatch_text })}\n`);
  process.stdout.write(out.reused
    ? `[story-build review] 这份材料已有可复用的结论（${out.report_file}），不用重审，直接 check。\n`
    : out.disclosure
      ? (out.known_fail
        ? [`[story-build review] 本版不派审：${out.disclosure}。最近一份可消费的独立回复判了 fail（${out.known_fail}），`,
          '  之后还没有新的可消费回复：check 的结果是 fail（已知必修未复核），不能登记交付；有可用的独立读者时以 --reader task 重新 prepare 复核。', '']
        : out.rereview_pending
          ? [`[story-build review] 本版待独立复核（保留前报 ${out.rereview_pending}，未写未审披露）：${out.disclosure}。`,
            '  story-build review --action check 的结果是 rereview_pending，阻断登记、交付与收口；有可用的独立读者时以 --reader task 重新 prepare 全篇复核。', '']
          : [`[story-build review] 本版不派审：${out.disclosure}。未审披露已写进 Story 交付章；`,
            '  直接跑 story-build review --action check（结果是 unreviewed），再按已有授权登记与交付，交付说明照实写本版未审。', ''])
        .join('\n')
      : [`[story-build review] 审查已准备：把 ${out.dispatch_file}（即输出里的 dispatch_text）原样作为隔离读者的任务交出，`,
      `  不增删、不改写；读者在完成调用前把同一正文写入 ${out.report_file}（它只写这一份，父不再转写）。`,
      `  接收前先核这次交接：只有读者这次调用已结束，且你拿到的最终回复是与 ${out.report_file} 一致的完整 final，才按 ${again} 重跑 prepare 接收`,
      '  （接收记下原样字节的摘要）；调用没结束时报告文件即使已经存在也不接收——先等这次调用结束，等不到就接回原读者，',
      '  让它核齐同一份正文与该文件对应的完整 final。两种情况都拿不到同一份完整正文时，如实披露交接未闭合',
      '  （已写的文件、缺的完成回复与影响），停在未接收，不接收、也不登记。',
      '  报告位置与材料键以本次输出为准：同一份材料还没收到报告时重跑 prepare 沿用这个位置，变了按它这次给出的编号，不自行编号。',
      '  接收成功后以 story-build review --action check 核结果，处置见 phases/design.md「五、独立审查、登记与交付」。', ''].join('\n'));
}

/** 这一次的审查结果：一行 JSON（`result`、`detail`），pass / warn / unreviewed 退出 0，其余退出 1；`review --action check` 与登记前核共用。 */
function cmdReviewCheck(ctx, { previousValid = false } = {}) {
  const out = reviewResult(ctx, { previousValid });
  process.stdout.write(`${JSON.stringify(out)}\n`);
  process.exitCode = ['pass', 'warn', 'unreviewed'].includes(out.result) ? 0 : 1;
}

/** `--reader` 与 `--reader-reason`：prepare 必需，缺了只报这次准备输入没给，不写任何文件。 */
function readerOf(args) {
  if (args.reader === 'task') return { kind: 'task' };
  if (args.reader === 'unavailable') {
    const reason = String(args.readerReason ?? '').trim();
    if (!reason) fail('review --action prepare --reader unavailable 要带 --reader-reason：写实际缺什么（缺工具、任务合同不接受、调用被明确拒绝）');
    return { kind: 'unavailable', reason };
  }
  fail('review --action prepare 要 --reader task|unavailable：按宿主实际工具说明核这次派审交接受得了什么——'
    + '能读业务材料、能写本次报告、并能取得完整完成回复的隔离读者写 task；缺任一条件写 unavailable，'
    + '并用 --reader-reason 写实际缺哪条（缺工具、任务合同不接受、调用被明确拒绝）');
}

/**
 * 起手：十章骨架 + 每章一份草稿。
 *
 * **预检全部读完、判完、算完，才开始写盘**。顺序不是风格问题：一边建决策骨架一边
 * 才发现设计来源还不成立的话，盘上留下的是半份起手，而作者拿到的报错说的是另一件事——
 * 他要先弄清哪些已经建了，才知道重跑安不安全。
 *
 * 互不依赖的几组前置一次核完、一起报：作者补一个跑一次才知道下一个，是白跑。
 * 依赖缺口的那几组不判、明说没判，不拿缺口推出来的伪错误凑数。
 */
function skeletonPreflight(ctx) {
  const problems = [];
  const skipped = [];
  // ① 流程走到位了没有
  const flow = readJson(path.join(ctx.srcDir, 'story-flow.json'), null);
  const flowGaps = flowProblems(ctx.featureRoot, flow ? flowMaterials(ctx) : null);
  if (flowGaps.length) problems.push(...flowGaps);
  else if (!flow) {
    problems.push('AR/story-src/story-flow.json：不存在，本需求还没走过 /story 的 S1–S3'
      + '——流程契约由 `story_flow.py init` 起单、材料确认与阶段登记时写成，story 骨架在材料确认、设计成立之后起');
  }
  // ② 材料：清单在、与本轮基准一致、且磁盘现状仍是这批料（基准在流程契约里）
  const manifest = readJson(path.join(ctx.srcDir, 'materials.json'), null);
  if (!manifest) {
    problems.push('AR/story-src/materials.json：不存在或读不出——材料清单由 `story_flow.py round` 生成');
  } else if (problems.length) {
    skipped.push('材料清单与本轮基准是否一致、原件导没导、材料变没变（要先有收口的流程契约）');
  } else if (manifest.digest !== (flow.rounds?.at(-1)?.materials ?? {}).digest) {
    problems.push('AR/story-src/materials.json：digest 与 story-flow.json 本轮登记的材料基准对不上——两者都由 `story_flow.py round` 按磁盘现状写入，骨架按本轮基准起');
  } else {
    const notReady = materialsNotReady(ctx);
    if (notReady) problems.push(`材料还不能起稿：${notReady}`);
  }
  // ③ 来源必需性（与交付前的 check 同一份判定）
  const { docs, missing, blocking } = sourceStatus(ctx);
  if (!docs.length) {
    problems.push(`材料索引里一份${Object.values(ctx.contract.sources ?? {}).map(x => x?.label).filter(Boolean).join('、')}`
      + '的阅读稿都读不到——骨架据合同 sources 声明的这几类来源起；先取得或导入上游材料，再起骨架');
  } else if (blocking.length) {
    problems.push(`必备来源缺失：${blocking.map(m => missingSourceLine(m)).join('；')}`);
  }
  // ④ 设计来源成立：蓝图、有效的评审投影、需求条目采用了本需求的材料版本且完成独立质询
  const gaps = designGaps(ctx);
  if (gaps.length) problems.push(`设计来源或附录投影还不成立：\n  · ${gaps.join('\n  · ')}`);
  else {
    const sg = designSource(ctx).storyGaps ?? [];
    if (sg.length) problems.push(`蓝图尚未满足成文前置（按 phases/design.md「三、设计」完成独立质询、清零本端 blocker 并重渲投影）：\n  · ${sg.join('\n  · ')}`);
  }
  if (problems.length) {
    fail(`起手预检没过，骨架没起，Story 与写作设计都没写：\n${problems.map((p, i) => `${i + 1}. ${p}`).join('\n')}`
      + (skipped.length ? `\n没判（依赖上面的缺口，补齐后重跑 skeleton 再核）：\n${skipped.map(s => `  · ${s}`).join('\n')}` : ''));
  }
  return { docs, missing };
}

function cmdSkeleton(ctx) {
  const { docs, missing } = skeletonPreflight(ctx);
  const origins = originRows(ctx);
  const existing = readText(ctx.storyPath);

  // ---- 预检全过，开始写盘 ----
  const hadPlan = fs.existsSync(ctx.templatePath);
  if (!hadPlan) fs.writeFileSync(ctx.templatePath, writingPlanShell(ctx.contract), 'utf-8');
  const plan = readWritingPlan(ctx);

  let result;
  if (existing !== null) {
    result = 'AR/story.md 已存在，未改动';
  } else {
    const title = String(latestOf(ctx, 'AR').find(v => v.kind === 'system')?.origin?.title ?? '').trim();
    const body = [`# ${path.basename(ctx.featureRoot)}${title ? ` ${title}` : ''}`, ''];
    for (const ch of ctx.contract.chapters) {
      body.push(chapterTag(ch.id), `## ${ch.title}`, '', pendingMark(ch.title), '');
      if (ch.appendix) {
        for (const name of ch.subsections ?? []) {
          const def = ch.projection?.sections?.[name];
          body.push(`### ${name}`, '');
          for (const h4 of def?.h4 ?? []) body.push(`#### ${h4.title}`, '');
        }
      }
    }
    const seeded = projectAppendix(ctx, `${body.join('\n').trimEnd()}\n`).text;
    fs.mkdirSync(path.dirname(ctx.storyPath), { recursive: true });
    fs.writeFileSync(ctx.storyPath, seeded, 'utf-8');
    result = `${ctx.contract.chapters.length} 章骨架（含待写标记与第 10 章附录机器区）；`
      + '直接在 AR/story.md 按业务关系替换待写标记，随时用 project 同步并用 check --draft 增量检查';
  }
  if (!hadPlan) result += `；写作设计空壳 ${relFromFeature(ctx, ctx.templatePath)}`;
  const current = readText(ctx.storyPath) ?? '';
  const bare = current.split(/\r?\n/, 1)[0].trim() === `# ${path.basename(ctx.featureRoot)}`;
  process.stdout.write(nextSteps(ctx, current, result, {
    warnings: [...missing.map(m => missingSourceLine(m)), ...(hadPlan ? plan.problems : []),
      ...(bare ? [`大标题只有需求编号，还缺需求名：直接改 AR/story.md 第 1 行，写成 \`# ${path.basename(ctx.featureRoot)} <需求名>\``] : [])],
    plan, docs,
  }));
  process.stdout.write(`\n${storyInputs(ctx, { origins }).join('\n')}\n`);
}

/** `view`：准备正式图、在 Mermaid 与增强 SVG 之间切换，查看或验收它们，结果与缺口原样报出。 */
function cmdView(ctx) {
  const { mode, id = '', creator = '' } = ctx.args;
  if (!VIEW_MODES.includes(mode)) fail(`view 要 --mode ${VIEW_MODES.join('|')}`);
  if (mode === 'status') {
    process.stdout.write(`${JSON.stringify(readingWork(ctx.featureRoot), null, 2)}\n`);
    return;
  }
  if (mode === 'review-request' || mode === 'review-check') {
    if (!id) fail(`view --mode ${mode} 要 --id <正式图 ID>`);
    if (mode === 'review-check') {
      const r = reviewCheck(ctx.featureRoot, id);
      if (r.state !== 'ready') fail(`图 ${id} 的增强 SVG 验收没有成立（${r.state}）：${r.reason}`);
      process.stdout.write(`[story-build view] 图 ${id} 的增强 SVG 验收成立（源码语义与实际图面阅读均已核验通过）：可以用 view --mode svg 显示它\n`);
      return;
    }
    const r = reviewRequest(ctx.projectRoot, ctx.featureRoot, id, { creator });
    if (r.problems.length) fail(`图 ${id} 的增强 SVG 验收请求没有生成：\n  ${r.problems.join('\n  ')}`);
    process.stdout.write(`[story-build view] 验收请求 ${r.request.request_id}${r.written ? '已写入' : '没有变化'}\n${r.task.join('\n')}\n`);
    return;
  }
  const r = switchView(ctx.featureRoot, mode, { id });
  if (r.problems.length) fail(`view --mode ${mode} 没有写任何东西：\n  ${r.problems.join('\n  ')}`);
  const launcher = mode === 'prepare' ? writeLauncher(ctx.featureRoot, ctx.contract.local_reading_entry) : null;
  process.stdout.write(`[story-build view] ${mode}：${r.changed ? '已改写 AR/story.md' : 'AR/story.md 没有变化'}；`
    + `正式图 ${r.counts.mermaid + r.counts.svg} 张，其中显示增强 SVG 的 ${r.counts.svg} 张\n`
    + [...r.notes, ...(launcher ? [launcher] : [])].map(n => `  - ${n}\n`).join(''));
}

/** 跑本入口的另一个命令或另一个脚本：参数数组传递、不经 shell，两路输出原样带回。 */
function child(args) {
  const r = spawnSync(process.execPath, args, { encoding: 'utf-8', windowsHide: true });
  return { status: r.status, error: r.error, out: [r.stdout, r.stderr].map(x => String(x ?? '').trim()).filter(Boolean).join('\n') };
}

/** 一段输出里的那个 JSON 对象（对接层回执、story_flow 结果）；读不出时为 null。 */
function jsonIn(text) {
  const s = String(text ?? '');
  try { return JSON.parse(s.slice(s.indexOf('{'), s.lastIndexOf('}') + 1)); } catch { return null; }
}

/**
 * 归档：交付门 → 取外部当前内容 → 发布前核 → 对接层上传并读回 → 核回执 → 登记归档态。
 * 交付门不过零系统调用；外部被别人改过时停在发布前核、不上传（人确认仍覆盖时带 `--reply` 重跑）；回执不全不登记；
 * 远端已成功而本地登记失败时说清已发生的副作用与补登记入口，不自动重传。token 只作参数传给对接层，不打印。
 */
function cmdArchive(ctx) {
  const feature = ctx.args.feature;
  const token = ctx.args.token;
  if (!isSystemRequirement(feature)) fail(`${feature} 是本地需求：本地单没有归档环节，交付终点是仓内三件`);
  const hide = (text) => String(text ?? '').split(token).join('<token>');
  const gate = child([ctx.scriptPath, 'check', '--deliver', '--feature', feature, '--project-root', ctx.projectRoot]);
  if (gate.status !== 0) fail(`交付门没过，没有调用需求系统：\n${gate.out}`);
  // 对接层入口登记在章节合同（相对插件根），core 按当前插件根调它
  const adapter = path.join(path.dirname(baseRoot(ctx.projectRoot)), ...String(ctx.contract.system_archive_entry ?? '').split('/'));
  if (!ctx.contract.system_archive_entry || !fs.existsSync(adapter)) fail(`章节合同登记的归档对接入口读不到（${adapter}）：对接层由目标仓按所有权维护`);
  const got = child([adapter, 'fetch', feature, token, '--project-root', ctx.projectRoot, '--out', fetchBatchDir(ctx.featureRoot)]);
  const fetched = jsonIn(got.out);
  if (got.status !== 0 || fetched?.mode !== 'fetch' || fetched?.success !== true) {
    fail(`取外部当前内容没有成立（退出码 ${got.status ?? got.error?.message}），没有上传：\n${hide(got.out)}`);
  }
  const flow = path.join(path.dirname(ctx.scriptPath), 'story_flow.py');
  const base = ['--feature', feature, '--project-root', ctx.projectRoot];
  const pre = runPython(flow, ['publish', ...base, ...(ctx.args.reply ? ['--reply', ctx.args.reply] : []),
    ...(ctx.args.withDesignReference ? ['--with-design-reference'] : [])]);
  const plan = jsonIn(pre.stdout);
  if (pre.error || pre.status !== 0 || !plan) fail(`发布前核没有成立，没有上传：\n${pre.error ?? pre.output}`);
  if (!plan.publishable) {
    fail(`发布前核发现外部改动，没有上传：${plan.action}\n`
      + plan.items.filter(r => r.action === 'conflict').map(r => `  - ${r.item}：外部 ${r.external ?? '不存在'}，基线 ${r.baseline ?? '不存在'}，本地 ${r.local}`).join('\n'));
  }
  const up = child([adapter, 'archive', feature, token, '--project-root', ctx.projectRoot]);
  const receipt = jsonIn(up.out);
  const ok = up.status === 0 && receipt?.mode === 'archive' && receipt?.reqNo === feature
    && ['success', 'verified', 'archived'].every(k => receipt?.[k] === true);
  if (!ok) {
    fail(`对接层上传或读回核验没有成立（退出码 ${up.status ?? up.error?.message}），没有登记归档态；远端状态以对接层的话为准，`
      + `核清后重跑 archive：\n${hide(up.out)}`);
  }
  const reg = runPython(flow, ['archived', ...base]);
  if (reg.error || reg.status !== 0) {
    fail('需求系统已经写入并读回核验通过，本地归档态登记失败——不要重新上传；修好原因后只补登记：'
      + `\`python ${shellArg(relDisplay(ctx.projectRoot, flow))} archived --feature ${shellArg(feature)}\`\n`
      + (reg.error ?? reg.output));
  }
  process.stdout.write(`[story-build archive] 已归档并登记：${feature}（${plan.items.map(r => r.item).join('、')} 上传并读回核验成立；`
    + `覆盖前的系统正文备份在 ${receipt.backupPath ?? '对接层记录处'}）\n`);
  if (plan.pending_unknown) process.stdout.write(`[story-build archive] ${plan.pending_unknown}\n`);
  if (plan.delivery_notes?.length) {
    // 交付门的实际结论原样带给归档主作者：审查状态、保留建议与设计状态各按原义，
    // 由他据受影响正文讲清本版确实未验的业务边界；这是说明，不是新的审批点。
    process.stdout.write('[story-build archive] 交付门的实际状态（原义，不影响这次成功退出）：\n'
      + plan.delivery_notes.map(n => `  · ${n}`).join('\n') + '\n');
  }
  if (plan.pending_gaps?.length) process.stdout.write(`[story-build archive] 本次送审仍带蓝图待定事项：${plan.pending_gaps.join('；')}\n`);
  // 登记返回的下一步原样带出：本轮还有没做完的工作（如已开始的同图增强）不被归档成功吞掉
  const after = jsonIn(reg.stdout);
  if (after?.next && after.next !== 'done') process.stdout.write(`[story-build archive] 下一步（${after.next}）：${after.action}\n`);
}

/**
 * 最外层持有视图：动手前记下当前已显示增强 SVG 的图 ID 并回到正式形态（Mermaid），
 * 结束或失败后仅按已记 ID 恢复增强 SVG，其余图保持 Mermaid。恢复失败只补视图，
 * 附在业务结果之后报出来，不遮住原来的错误。同一需求的外层已切入并持有时，子进程不再切入，也不各自恢复。
 */
async function withView(ctx, body) {
  const key = viewOwnerKey(ctx.featureRoot);
  const before = process.env[VIEW_OWNER];
  const owner = before !== key;
  let prevSvgIds = owner ? svgFigureIds(ctx.featureRoot) : [];
  const restoreNow = () => { if (!owner || !prevSvgIds.length) return; const ids = prevSvgIds; prevSvgIds = []; restoreView(ctx, ids); };
  if (owner) process.env[VIEW_OWNER] = key;
  try {
    const back = owner ? ensureMermaid(ctx.featureRoot) : { problems: [] };
    if (back.problems.length) fail(`读 story 之前要先回到正式形态（图块按源的 Mermaid），回不去：\n  ${back.problems.join('\n  ')}`);
    return await body(restoreNow);
  } finally {
    if (owner) {
      if (before === undefined) delete process.env[VIEW_OWNER];
      else process.env[VIEW_OWNER] = before;
      restoreNow();
    }
  }
}

function restoreView(ctx, prevSvgIds = []) {
  if (!prevSvgIds.length || !fs.existsSync(ctx.storyPath)) return;
  let restored = 0;
  const kept = [];
  const problems = [];
  for (const id of prevSvgIds) {
    try {
      const r = switchView(ctx.featureRoot, 'svg', { id });
      if (r.problems.length) problems.push(...r.problems);
      else if (r.kept.length) kept.push(...r.kept);
      else restored += 1;
    } catch (e) {
      problems.push(`${id}：${e?.message ?? e}`);
    }
  }
  if (restored) process.stderr.write(`[story-build] 已恢复 ${restored} 张图的增强 SVG\n`);
  if (kept.length) {
    process.stderr.write(`[story-build] ${kept.length} 张图保持 Mermaid（增强 SVG 未就绪，业务结果不受影响）：`
      + `${kept.map(k => k.id).join('、')}——逐张原因与动作见 \`story-build view --mode status\`\n`);
  }
  if (problems.length) {
    process.stderr.write(`[story-build] 部分增强 SVG 没有恢复，保持 Mermaid（业务结果不受影响）：\n  ${problems.join('\n  ')}\n`);
  }
}

async function main() {
  const args = parseArgs(process.argv);
  if (args.help) {
    process.stdout.write(`${args.help}\n`);
    return;
  }
  const ctx = createContext(args);
  if (args.command === 'view') return cmdView(ctx);
  // 成文命令按章节合同的固定十章工作，并附带写作设计的不涉及理由；设计还读不了就按合同默认章表
  useEffectiveChapters(ctx);
  const run = async (restoreNow = null) => {
    if (args.command === 'skeleton') cmdSkeleton(ctx);
    else if (args.command === 'project') cmdProject(ctx);
    else if (args.command === 'basis') cmdBasis(ctx);
    else if (args.command === 'registration-check') await cmdRegistrationCheck(ctx);
    else if (args.command === 'review') await cmdReview(ctx, restoreNow);
    else if (args.command === 'check') await cmdCheck(ctx);
    else if (args.command === 'number') cmdNumber(ctx);
    else if (args.command === 'archive') cmdArchive(ctx);
  };
  const readOnly = ['check', 'basis', 'registration-check'].includes(args.command)
    || (args.command === 'review' && args.action === 'check');
  return readOnly ? run() : withView(ctx, run);
}

// 直接跑才执行命令；被 import 时只导出判定函数（正面校准要拿句边界判把一份文档
// 逐句灌一遍，那件事不该经由一个需要完整需求目录的命令行去做）。
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch((e) => {
    // 判定没过：原因已经写到 stderr，按 1 结束（finally 已恢复视图）
    if (e instanceof CommandFailure) process.exit(1);
    // 脚本自身的缺陷：原始异常全文带出，并说明这一步没跑完、归谁处理
    process.stderr.write(`[story-build] 脚本自身异常：${e?.stack ?? e}\n——这一步没有执行完，不是产物的问题，归扩展维护者处理\n`);
    process.exit(2);
  });
}

