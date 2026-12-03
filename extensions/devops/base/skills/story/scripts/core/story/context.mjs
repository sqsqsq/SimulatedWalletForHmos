/**
 * 成文这一次的输入、落点与登记核对 —— 每条命令起手都从这里拿 `ctx`。
 *
 * 它只回答「这一次在哪个需求、读哪几份文件、登记之后改过没有」，不判内容：判据在各职责模块。
 * 台账与登记放在一起，因为它们是同一件事的两面——登记那一刻记下 story 与它的依据的指纹，
 * 之后改了任何一份，重跑 `story` 重新登记。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { activeKnowledge } from '../../../../../hooks/shared/knowledge.mjs';
import { featureRoot } from '../../../../../hooks/shared/paths.mjs';
import { canonicalStoryBytes } from './figure-view.mjs';

/**
 * `AR/` 根下允许的独立文件 —— 交付文档与本单取得的开发需求原文（`design.md`，导入生成或直接给的）。
 * 需求系统的单号与关系记在来源版本里，不在这一层。
 *
 * 白名单而不是黑名单：黑名单挡不住下一个往根下写的新文件，而这里要成立的是一个
 * 持续的性质——机制不往交付层散辅助件。
 */
const AR_ROOT_FILES = ['design.md', 'story.md'];

/** 命令判定没过：原因已写到 stderr，入口在恢复阅读视图之后按退出码 1 结束，不在半路退出进程。 */
export class CommandFailure extends Error {}

export function fail(msg) {
  process.stderr.write(`[story-build] ${msg}\n`);
  throw new CommandFailure(msg);
}

export function readText(file) {
  try { return fs.readFileSync(file, 'utf-8').replace(/^﻿/, ''); } catch { return null; }
}

/** 本项目只有 AR 开头的需求挂在需求系统上，其余（问题单、自定义名、local 开头…）都是本地需求。来源由编号决定，与 `flow/state.py::system_requirement` 同一规则。 */
export function isSystemRequirement(feature) {
  return String(feature ?? '').startsWith('AR');
}

/** 先写临时文件再换名：读到的要么是旧的一份，要么是完整的新一份。 */
export function replaceFile(file, data) {
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, data);
  fs.renameSync(tmp, file);
}

export function readJson(file, fallback) {
  const t = readText(file);
  if (t === null) return fallback;
  try { return JSON.parse(t); } catch { return fallback; }
}

/**
 * 宿主的命令行，取自运行环境：有 `SHELL` 的是 POSIX shell，Windows 上没有它的是 PowerShell。
 * 命令围栏按它标注，参数按它引。
 */
export const SHELL = (process.env.SHELL || process.platform !== 'win32') ? 'bash' : 'powershell';

/**
 * 一个参数交给 shell 之前包起来。两种 shell 都用单引号：里面不做任何展开，`$`、反引号、
 * 双引号都是字面。参数自身的单引号，PowerShell 写两遍，POSIX shell 先闭合再转义再打开。
 */
export function shellArg(value) {
  const text = String(value);
  return SHELL === 'powershell' ? `'${text.replace(/'/g, "''")}'` : `'${text.replace(/'/g, "'\\''")}'`;
}

/**
 * 合同里的编号形态 —— **一条命令编译一次**，结果挂在 ctx 上给所有消费者用。
 *
 * 各消费处自己编译、`catch` 掉就跳过的话，合同里写错一条正则，那一条判据静默不判而门禁全绿。
 * 编译放建上下文这一刻：坏配置这时就知道，报给人看由消费者决定（章内判据不该为
 * 「合同写错了」拦住作者的这一章）。
 *
 * @returns {{drop: RegExp[], keep: RegExp[], problems: string[]}}
 */
function compileIdShapes(contract) {
  const out = { drop: [], keep: [], problems: [] };
  for (const kind of ['drop', 'keep']) {
    for (const shape of contract?.id_shapes?.[kind] ?? []) {
      try { out[kind].push(new RegExp(shape, 'g')); } catch {
        out.problems.push(`章节合同的 id_shapes.${kind}：「${shape}」不是合法正则`
          + '——编号形态在建上下文时编译，编译不了的这一条判不了');
      }
    }
  }
  return out;
}

//: 本模块在 `core/story/` 下，对外入口在 `core/`：两处路径都从这一个常量退回去算，
//: 各写一串 `..` 的话，模块再挪一层就得挨个数。
const CORE_DIR = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');

function defaultProjectRoot() {
  for (let d = path.resolve(CORE_DIR); ; d = path.dirname(d)) {
    if (fs.existsSync(path.join(d, 'framework.config.json'))) return d;
    if (d === path.dirname(d)) return path.join(CORE_DIR, '..', '..', '..', '..', '..', '..', '..');
  }
}

/** 工程根与章节合同。合同读不出来当场失败，不降级成空。 */
function commonInputs(args) {
  const projectRoot = path.resolve(args.projectRoot ?? defaultProjectRoot());
  const contract = readJson(
    path.join(CORE_DIR, '..', '..', 'contracts', 'story-chapters.json'), null);
  if (!contract) fail('contracts/story-chapters.json：章节合同读不到或不是合法 JSON——每条命令起手读它，读不出不降级成空');
  return { projectRoot, contract, idShapes: compileIdShapes(contract) };
}

export function createContext(args) {
  if (!args.feature) fail('缺 --feature');
  const { projectRoot, contract, idShapes } = commonInputs(args);
  if (!Array.isArray(contract.chapters) || contract.chapters.length === 0) {
    // 派生为空要出声，不能当作「没有章节要求」通过
    fail('contracts/story-chapters.json：chapters 为空或不是数组——章节是所有判据的前提，派生为空按合同损坏报');
  }
  const featureDir = featureRoot(projectRoot, args.feature);
  if (!fs.existsSync(featureDir)) {
    fail(`需求目录 ${featureDir} 不存在（工程根 ${projectRoot}，需求 ${args.feature}）：本命令读写的台账、正文与评审记录都在这个目录下`);
  }
  return { ...requirementContext(projectRoot, featureDir, contract), args, idShapes, scriptPath: path.join(CORE_DIR, 'story-build.mjs') };
}

/**
 * 一个需求目录的只读上下文：章节合同与各登记文件的位置。命令入口与施工单位取关联 Story 用同一份布局，
 * 不另拼路径；合同读不出照样当场失败。
 */
export function requirementContext(projectRoot, featureDir, contract = commonInputs({ projectRoot }).contract) {
  const srcDir = path.join(featureDir, 'AR', 'story-src');
  return {
    projectRoot: path.resolve(projectRoot), contract, featureRoot: featureDir, srcDir, args: { feature: path.basename(featureDir) },
    templatePath: path.join(srcDir, 'story-template.md'),
    storyPath: path.join(featureDir, 'AR', 'story.md'),
    flowPath: path.join(featureDir, 'AR', 'story-src', 'story-flow.json'),
  };
}

/**
 * 随稿登记的台账 —— 这里存的是 ctx 上的路径字段名，**不另列一份文件名**。
 *
 * 文件名的真源在 `core/flow/state.py` 的 `STORY_REGISTERED`：那几件是登记时要算指纹、随稿走的同一批（另加 Story 本身）。
 * 登记核对与存在性两处说的必须是同一批文件，各写一份就会改一处忘一处。第二列是它由哪里产出。
 */
const STORY_SRC_LEDGERS = [
  ['templatePath', '由 skeleton 建空壳，作者按本需求写成整篇设计'],
];

/**
 * 台账在不在 —— **缺任一即 BLOCKER**，check 到此为止。
 *
 * 登记核对只管「登记之后改台账」，管不到登记之前把台账删掉。而删掉是有动力的：
 * 台账错到成百上千条时，整份删掉能让 check 的报错数当场归零。
 *
 * 报错文案要把这条路直接堵死：缺的那件是**补产出**，不是删同伴文件。
 */
export function requireLedgers(ctx) {
  const missing = STORY_SRC_LEDGERS
    .filter(([key]) => ctx[key] && readText(ctx[key]) === null)
    .map(([key, how]) => `${path.basename(ctx[key])}（${how}）`);
  if (!missing.length) return;
  fail(`AR/story-src/ 台账缺 ${missing.length} 件：${missing.join('、')}\n`
    + '  这几件是这份 story 据以成文的依据，随稿登记、随稿归档，check 在台账齐全时才往下判。\n'
    + '  台账记着评审者要看到的已核事实：台账不在，这些事实与它们被核过的记录一起不在，'
    + '报错数随之减少而问题仍在。');
}

/**
 * 最近一次成文登记记下的指纹（键是相对需求目录的路径）；没登记过为空，登记了却没有指纹为 null。
 *
 * @returns {Record<string,string|null>|null}
 */
function registeredDigests(ctx) {
  const flow = readJson(ctx.flowPath, null);
  if (flow?.status !== 'story_written') return {};
  return flow.story_basis?.files ?? null;
}

/** 登记指纹：原始字节的完整 SHA-256，与 `flow/state.py` 的 `file_sha256` 同口径。读不到为 null。 */
function digestOf(file) {
  try {
    return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  } catch {
    return null;
  }
}

/** 激活规约条目 —— 派生失败要出声，不能当作「本需求没有规约」。 */
export function activeKnowledgeEntries(ctx) {
  try {
    return activeKnowledge(ctx.projectRoot).entries ?? [];
  } catch (e) {
    fail(`激活知识派生失败（${e.message}）——附录·规约表按激活清单逐条核，派生不出时不按「没有规约」放行`);
    return [];
  }
}

/** 登记之后改过没有 —— Story 与写作设计对得上最近一次成文登记的指纹。 */
export function ledgerDigestProblems(ctx) {
  const problems = [];
  // ⓪b 登记之后没再改过
  //
  // 登记记下 story 与它据以成文的依据此刻的指纹；之后任一份改了，登记说的就不是现在这份。
  // 改是正常的（返修、update 修订），改完重跑 `story` 重新登记。
  // 与 `flow/state.py` 的 `registration_drift` 同一件事，指纹口径同 `file_sha256`。
  const digests = registeredDigests(ctx);
  if (digests === null) {
    return ['AR/story-src/story-flow.json：记着已成文登记，却没有成文依据的文件指纹 story_basis.files，契约不完整'
      + '——登记指纹由 `story_flow.py story --feature <名>` 按当前内容重新登记时写入'];
  }
  for (const [rel, want2] of Object.entries(digests)) {
    const file = path.join(ctx.featureRoot, ...rel.split('/'));
    if (want2 === null && !fs.existsSync(file)) continue;
    let actual;
    if (rel === 'AR/story.md') {
      const canon = canonicalStoryBytes(ctx.featureRoot);
      if (canon.problems.length) { problems.push(...canon.problems); continue; }
      actual = canon.bytes ? crypto.createHash('sha256').update(canon.bytes).digest('hex') : null;
    } else {
      actual = digestOf(file);
    }
    if (want2 !== actual) {
      problems.push(`${rel} 在成文登记之后改过（与登记记下的指纹不同）——改完先 \`story-build review --action prepare\` 定稿并重新审查，`
        + '审查通过后跑 `story_flow.py story --feature <名>` 重新登记');
    }
  }
  return problems;
}


/** `AR/` 这一层的独立文件只有白名单那几个，辅助件进 `story-src/`；目录一律放过。 */
export function strayFileProblems(ctx) {
  const problems = [];
  // ⑮ AR 根下只有交付文档：`AR/` 这一层的独立文件只有白名单那几个，辅助件进 `story-src/`。
  //
  // **只判文件，目录一律放过**：`story-src/` 这类目录都是正当的
  // 落点，限制它们没有意义。判的是「这一层散没散」，不是「这一层该有什么」——白名单里
  // 的文件缺了不报，各有各的判据管。
  {
    const arDir = path.join(ctx.featureRoot, 'AR');
    const strays = fs.existsSync(arDir)
      ? fs.readdirSync(arDir, { withFileTypes: true })
        .filter(e => e.isFile() && !AR_ROOT_FILES.includes(e.name) && e.name !== ctx.contract.local_reading_entry)
        .map(e => e.name)
      : [];
    for (const name of strays) {
      problems.push(`AR/${name} 不该在这一层——AR 根下的独立文件按白名单判，只有交付文档与单据身份`
        + `（${AR_ROOT_FILES.join('、')}），辅助件的落点是 AR/story-src/；目录不受这条限制`);
    }
  }
  return problems;
}
