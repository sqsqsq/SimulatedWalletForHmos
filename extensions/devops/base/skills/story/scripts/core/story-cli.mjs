#!/usr/bin/env node
/** Story Extension 单一 Node ESM 命令行前台（`story-cli`）。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  atomicWriteJson, canonicalJson, CommandFailure, createContext, driveNext, failResult,
  loadStateForFeature, readStatus, readText, resolveProjectPaths, selectCuDeliveryAction, sha256Hex, shellArg,
} from './next-driver.mjs';
import {
  applyMeetingCorrections, designSource, importSources, MaterialError,
  materializeScope, previewSource, retireSource,
} from './materials.mjs';
import {
  admitAndPublishBlueprint, buildFeedbackEnvelope, computeMaterialBasis, decide, GateError,
  prepareMaterialGate, prepareQuestioning, receiveQuestioning,
} from './gates.mjs';
import {
  checkStoryReview, prepareStoryReview, receiveStoryReview, summarizeAuthoringInputs,
} from './review.mjs';
import {
  checkDeliverV1, finalizeArchive, finalizeRestore, prepareArchive, prepareRestore, registerStory,
} from './publish.mjs';
import { projectAppendix, renumberStory, scaffoldStory } from './story-doc.mjs';
import {
  ensureMermaid, readingWork, svgFigureIds, switchView, VIEW_MODES, writeLauncher,
} from './figures.mjs';
import { cmdCheck, storyCheck } from './story-check.mjs';
import {
  updateClose, UpdateError, updateFeedback, updateInputs, updatePrepare, updateRestore, updateStatus,
} from './update.mjs';
import { afterCommand, recordUsage, STEPS as USAGE_STEPS } from './usage.mjs';
import { clearFeatureCache, loadNative } from '../../../../hooks/shared/framework-access.mjs';
import { prepareCuRequirement, verifyNativeRequirementUxParity, writeCuObligationCard } from '../../../../hooks/shared/knowledge-task.mjs';

const COMMANDS = ['status', 'next', 'import', 'decide', 'project', 'check', 'view', 'review', 'publish', 'update', 'dispatch'];
function runStep(cmd, args, cwd) {
  const r = spawnSync(cmd, args, { cwd, encoding: 'utf8', maxBuffer: 16 * 1024 * 1024 });
  const line = String(r.stdout ?? '').split(/\r?\n/).reverse().find(l => l.trim().startsWith('{'));
  let parsed = null;
  if (line) try { parsed = JSON.parse(line); } catch { parsed = null; }
  return { status: r.status ?? 1, stdout: r.stdout ?? '', stderr: r.stderr ?? '', data: parsed };
}
function fetchAdapterToken(paths, explicit) {
  if (explicit) return explicit;
  const tokJs = path.resolve(paths.root, ...paths.extensionDir.split('/'), 'devops', 'adapters', 'scripts', 'token.js');
  if (!fs.existsSync(tokJs)) throw new Error(`找不到取 token 脚本：${tokJs}（请传入 --token 或配置 adapter）`);
  const r = spawnSync(process.execPath, [tokJs], { cwd: paths.root, encoding: 'utf8' });
  if (r.status !== 0 || !String(r.stdout ?? '').trim()) throw new Error(`取 token 失败：${(r.stderr || r.stdout || '').trim()}`);
  return String(r.stdout).trim().split(/\r?\n/)[0].trim();
}
const HELP_GENERAL = [
  'story-cli — Story Extension 统一命令行前台',
  '用法: node .../story-cli.mjs <命令> --feature <编号> [--project-root <根>] [选项]',
  '命令:',
  '  status  --feature ID --json             只读查当前门与等待状态（<=5s）',
  '  next    --feature ID                    初始化/重入当前门，输出单张短卡',
  '  import  --feature ID                    导入 inbox/ 与取单批次入 materials.json',
  '  decide  --feature ID --input <json>     校验并记录人答进 state.json',
  '  project / check / view                  蓝图投影、Story 交付与图视图状态',
  '  review  --prepare|--receive|--admit     蓝图质询、准入与独立报告收发',
  '  publish --register|--archive|--restore  正式登记、远端归档与覆盖恢复',
  '  update  --prepare|--close|--restore     受控更新轮次管理',
  '  dispatch --feature ID --phase P         准备当前 CU 短请求与阶段义务卡供作者直接读取',
  '运行 `<命令> --help` 查看单条命令参数。',
].join('\n');
const HELP_BY_CMD = {
  status: '用法: story-cli status --feature <编号> [--project-root <根>] [--json]\n只读查询当前阶段、来源与等待状态；零写盘。',
  next: '用法: story-cli next --feature <编号> [--project-root <根>] [--json]\n首次建骨架与 state.json；/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。',
  import: '用法: story-cli import --feature <编号> [--scope <json>] [--meeting-corrections [--meeting <路径>]] [--retire <key>] [--preview <p>] [--json]',
  decide: '用法: story-cli decide --feature <编号> --input <json> [--project-root <根>] [--json]\n核验问号与基线摘要后原子写入 state.json。',
  project: '用法: story-cli project --feature <编号> [--project-root <根>] [--json]\n初始化或幂等同步十章 AR/story.md、正式图 .mmd 源、附录机器区与全篇编号。',
  check: '用法: story-cli check --feature <编号> [--draft|--deliver] [--project-root <根>] [--json]',
  view: '用法: story-cli view --feature <编号> [--status|--mode mermaid|svg|prepare|toggle] [--id <fid>] [--project-root <根>] [--json]',
  review: [
    '用法: story-cli review --feature <编号> [--target blueprint|story] (--prepare|--receive|--check|--admit|--feedback <j>)',
    '  蓝图质询(S3): --prepare [--blueprint <id>] [--candidate <p>] [--before <p>] [--changed <csv>] [--full] [--new] [--provider <id>]',
    '                 (显式替代失效轮: [--target blueprint] --prepare --new --task <p> --completion <j> --reason <说明>)',
    '               | --receive --task <p> --completion <j> --receipt <j> --provider <id> | --admit',
    '  Story/图审(S4): --prepare [--reader task|unavailable] [--figure <fid>] [--new] [--mode continue|replace] [--creator <id>] [--task <p> --completion <j> --reason <说明>]',
    '               | --receive --task <p> --completion <j> --receipt <j> [--executor <id>|--provider <id>] [--reason <说明>] | --check',
  ].join('\n'),
  publish: '用法: story-cli publish --feature <编号> (--register|--archive|--restore) [--prepare] [--reply <r>] [--with-design-reference] [--archive-id <id>] [--token <t>] [--json]',
  update: '用法: story-cli update --feature <编号> (--inputs|--prepare|--status|--close|--restore|--feedback) [--result materials|documents] [--json]',
  dispatch: '用法: story-cli dispatch --feature <cuFID> [--phase spec|plan|coding|review|ut|testing] [--ux <p1,p2>] [--story-feature <id>] [--requirement-file <f> | --requirement <原文>] [--adapter <name>] [--fidelity <f>] [--completion-target feature|request] [--requested-phases <p1,p2>] [--requested-results <r> ...] [--impact-behavior-change true|false --impact-reason <理由> --impact-basis <路径> ...] [--preserve-existing] [--out <p>] [--prepare-only] [--project-root <根>] [--json]\n先查父运行与当前持有者，再按本单真实工作与结果制备当前 CU 短请求、阶段义务卡与原生下一步命令；/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。',
};

const REPEATABLE_FLAGS = new Set(['--requested-results', '--impact-basis']);

function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map(), multiValues = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith('--')) {
        values.set(a, next);
        if (REPEATABLE_FLAGS.has(a)) {
          const list = multiValues.get(a) ?? [];
          list.push(next);
          multiValues.set(a, list);
        }
        i += 1;
      } else {
        flags.add(a);
      }
    } else if (a === '-h') flags.add('--help');
    else positionals.push(a);
  }
  return { cmd: positionals[0] || null, flags, values, multiValues };
}
const emit = (payload, jsonMode, text = null) => process.stdout.write(jsonMode || !text ? `${JSON.stringify(payload)}\n` : text);
const readJsonArg = (raw, root) => {
  const s = String(raw ?? '').trim();
  if (!s) throw new GateError('缺少 JSON 参数或文件路径');
  try {
    return JSON.parse(s.startsWith('{') || s.startsWith('[') ? s : fs.readFileSync(path.isAbsolute(s) ? s : path.resolve(root, s), 'utf8'));
  } catch (e) {
    throw new GateError(`JSON 参数无效或文件不可读（${e?.message ?? e}）`);
  }
};
const formatReviewText = (kind, res) => {
  if (!res || typeof res !== 'object') return null;
  if (kind === 'bp_prepare') {
    const lines = [
      `[story review --prepare] round=${res.round_id ?? '?'} reused=${Boolean(res.reused)}${res.received_blocked ? ' received_blocked=true' : ''} pending_action=${res.pending_action ?? 'receive'}`,
      `  task: ${res.task}`,
      `  reply: ${res.reply} (report_path=${res.report_path ?? 'reply.md'})`,
      `  provider: ${res.provider ?? '<本轮独立提供者>'}`,
      ...(res.dispatch_prompt ? [`  dispatch_prompt: ${res.dispatch_prompt}`] : []),
      ...(res.receive_command ? [`  receive_command: ${res.receive_command}`] : []),
      ...(res.admit_command ? [`  admit_command: ${res.admit_command}`] : []),
      ...(res.message ? [`  note: ${res.message}`] : []),
    ];
    return `${lines.join('\n')}\n`;
  }
  if (kind === 'bp_receive') {
    const lines = [
      `[story review --receive] ok=${Boolean(res.ok)} admissible=${Boolean(res.admissible)} report_blocker_count=${res.report_blocker_count ?? res.blocker_count ?? 0} merged_blocker_count=${res.merged_blocker_count ?? res.blocker_count ?? 0} next_action=${res.next_action ?? (res.blocker_count ? 'revise' : 'admit')}`,
      `  merged_path: ${res.merged_path}`,
      ...(res.next_command ? [`  next_command: ${res.next_command}`] : []),
      ...(res.note ? [`  note: ${res.note}`] : []),
    ];
    return `${lines.join('\n')}\n`;
  }
  return null;
};
const readJsonSafe = p => { try { return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null; } catch { return null; } };

async function runWithView(featureRoot, fn) {
  const prevSvgIds = svgFigureIds(featureRoot);
  if (prevSvgIds.length) {
    const back = ensureMermaid(featureRoot);
    if (back.problems.length) throw new GateError(`回到正式 Mermaid 失败：${back.problems.join('；')}`);
  }
  try { return await fn(); }
  finally {
    for (const fid of prevSvgIds) {
      if (fs.existsSync(path.join(featureRoot, 'AR', 'story.md'))) {
        const r = switchView(featureRoot, 'svg', { id: fid });
        for (const n of r.notes ?? []) process.stderr.write(`[story view] ${n}\n`);
      }
    }
  }
}

async function main() {
  const { cmd, flags, values, multiValues } = parseArgs(process.argv.slice(2));
  const jsonMode = flags.has('--json'), projectRoot = path.resolve(values.get('--project-root') || '.'), feature = values.get('--feature') || '';
  if (!cmd || (flags.has('--help') && !COMMANDS.includes(cmd))) { process.stdout.write(`${HELP_GENERAL}\n`); return 0; }
  if (!COMMANDS.includes(cmd)) { emit(failResult('story-cli', 'unknown_command', cmd, `使用 ${COMMANDS.join(' / ')} 之一`), true); return 1; }
  if (flags.has('--help')) { process.stdout.write(`${HELP_BY_CMD[cmd]}\n`); return 0; }
  if (cmd === 'import' && values.get('--preview')) {
    try { emit(previewSource(values.get('--preview')), jsonMode); return 0; } catch (e) {
      emit(failResult(values.get('--preview'), 'preview_failed', String(e?.message ?? e), '提供合法文本或 .docx'), true); return 1;
    }
  }
  if (!feature) { emit(failResult('story-cli', 'missing_feature', '缺少 --feature <编号>', '传入 --feature <编号>'), true); return 1; }
  try {
    const paths = resolveProjectPaths(projectRoot, feature);
    const statusOpts = {
      _bpCache: {},
      isStoryComplete: (p) => {
        try {
          const ctx = createContext({ feature: p.feature, projectRoot: p.root });
          if (statusOpts._bpCache?.designRead) ctx.designRead = statusOpts._bpCache.designRead;
          return storyCheck(ctx, { registration: false, numbered: true, skipNativeZones: true }).problems.length === 0;
        } catch { return false; }
      },
    };
    if (cmd === 'status') {
      const res = readStatus(projectRoot, feature, statusOpts);
      emit(res, jsonMode, res.ok ? `${res.feature}: stage=${res.stage} outcome=${res.outcome} next=${res.next}\n` : null);
      return res.ok ? 0 : 1;
    }
    if (cmd === 'next') {
      if (flags.has('--delivery') || values.has('--delivery')) {
        throw new GateError('next 不支持 --delivery 参数：/story init 发起本单开发，登记后按真实依赖继续施工、验证与收尾');
      }
      let res = driveNext(projectRoot, feature, statusOpts);
      if (res.ok && res.stage === 'S2' && res.outcome === 'action' && res.next === 'decide') {
        const gaps = readJsonSafe(path.join(paths.srcDir, '.material-gaps.json'));
        prepareMaterialGate(projectRoot, feature, { missing: gaps?.missing ?? [], why: gaps?.why ?? '' });
        statusOpts._bpCache = {};
        res = driveNext(projectRoot, feature, statusOpts);
      }
      if (res.ok && !flags.has('--preview') && res.outcome !== 'wait' && ['S1', 'S2', 'S3', 'S4'].includes(res.stage)) {
        const u = recordUsage(projectRoot, 'begin', { feature, step: 'story' });
        if (!u.ok) res.usage_errors = u.errors;
      }
      emit(res, jsonMode, res.ok ? res.card : null);
      return res.ok ? 0 : 1;
    }
    if (cmd === 'import') {
      if (values.has('--caption-image') || flags.has('--caption-image') || values.has('--caption') || values.has('--unused') || flags.has('--used')) {
        throw new MaterialError('import 不支持 --caption-image / --caption / --unused / --used 参数：原型行为与范围归属由设计与采用来源体现');
      }
      if (flags.has('--meeting-corrections')) {
        emit(applyMeetingCorrections(projectRoot, feature, { meeting: values.get('--meeting') || null }), jsonMode);
        return 0;
      }
      if (values.get('--retire')) { emit(retireSource(projectRoot, feature, values.get('--retire')), jsonMode); return 0; }
      if (values.get('--scope')) {
        const wanted = readJsonArg(values.get('--scope'), projectRoot);
        emit(materializeScope(projectRoot, feature, wanted, { blueprintId: values.get('--blueprint') || feature, componentId: values.get('--component') || null }), jsonMode);
        return 0;
      }
      emit({ ...importSources(projectRoot, feature), basis: computeMaterialBasis(paths.featureRoot) }, jsonMode);
      return 0;
    }
    if (cmd === 'decide') {
      const raw = values.get('--input') ? readJsonArg(values.get('--input'), projectRoot)
        : { id: values.get('--id'), basis: values.get('--basis'), choice: values.get('--choice'), reply: values.get('--reply') };
      emit(decide(projectRoot, feature, raw), jsonMode); return 0;
    }
    if (cmd === 'project') {
      const cur = readStatus(projectRoot, feature, statusOpts);
      if (cur.ok && ['S1', 'S2', 'S3'].includes(cur.stage)) {
        throw new GateError(`当前处于 ${cur.stage}（${cur.reason || `下一步：${cur.next}`}），蓝图尚未准入或尚有待定轮次，禁止执行 project`);
      }
      const ctx = createContext({ feature, projectRoot });
      if (statusOpts._bpCache?.designRead) ctx.designRead = statusOpts._bpCache.designRead;
      return await runWithView(paths.featureRoot, () => {
        const sc = scaffoldStory(ctx);
        const figures = switchView(ctx.featureRoot, 'prepare');
        if (figures.problems.length) throw new GateError(`正式图建源没有成立：\n  ${figures.problems.join('\n  ')}`);
        const story = readText(ctx.storyPath);
        const proj = projectAppendix(ctx, story);
        const renumbered = renumberStory(proj.text, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []);
        if (renumbered !== story) fs.writeFileSync(ctx.storyPath, renumbered, 'utf8');
        const launcher = writeLauncher(ctx.featureRoot, ctx.contract.local_reading_entry);
        const count = figures.counts.mermaid + figures.counts.svg;
        const ds = designSource(ctx);
        const authoringInputs = summarizeAuthoringInputs(paths, readJsonSafe(paths.statePath), ds?.blueprint ?? null, ds?.read ?? null);
        emit({ ok: true, feature: paths.feature, created: sc.created, zones: proj.zones, figures: count, authoring_inputs: authoringInputs, ...(launcher ? { note: launcher } : {}) }, jsonMode,
          `[story project] ${sc.created ? '已建十章骨架并' : ''}按真源投影 ${proj.zones} 节（正式图 ${count} 张，编号已对齐）\n`
          + authoringInputs.cardLines.map(ln => `  - ${ln}\n`).join(''));
        return 0;
      });
    }
    if (cmd === 'check') {
      if (flags.has('--deliver') && !flags.has('--draft')) {
        const res = checkDeliverV1(projectRoot, feature);
        const svgActive = svgFigureIds(paths.featureRoot).length > 0;
        const okMsg = svgActive
          ? `[story check] ${res.feature} 交付资格通过；SVG 阅读视图激活：先 \`story-cli view --mode mermaid\` 再制备短 CU 请求。\n`
          : `[story check] ${res.feature} 交付资格通过；可按 CU 制备 \`cu-requirement.md\` 后走 \`goal-mode-entry.ts --prepare-scope\`。\n`;
        emit({ ok: true, feature: res.feature, deliverable: res.deliverable, problems: res.problems, registration_current: res.registration_current, ...(res.review_status ? { review_status: res.review_status } : {}) },
          jsonMode, res.deliverable ? okMsg : `[story check] 交付未就绪（${res.problems.length} 项）：\n  - ${res.problems.join('\n  - ')}\n`);
        return res.deliverable ? 0 : 1;
      }
      const ctx = createContext({ feature, projectRoot, draft: flags.has('--draft'), deliver: flags.has('--deliver'), json: jsonMode });
      await cmdCheck(ctx);
      return process.exitCode ?? 0;
    }
    if (cmd === 'view') {
      const mode = values.get('--mode') || (flags.has('--status') ? 'status' : '');
      const id = values.get('--id') || '';
      if (!VIEW_MODES.includes(mode)) throw new GateError(`view 须传 --status 或 --mode ${VIEW_MODES.join('|')}`);
      if (mode === 'status') {
        const loaded = loadStateForFeature(paths);
        if (!loaded.ok) { emit(loaded, true); return 1; }
        const work = readingWork(paths.featureRoot);
        emit({ ok: true, feature: paths.feature, ...work, basis_digest: sha256Hex(canonicalJson({ feature: paths.feature, state: loaded.state ?? null })) }, jsonMode || flags.has('--status'),
          `${JSON.stringify(work, null, 2)}\n`);
        return 0;
      }
      const r = switchView(paths.featureRoot, mode, { id });
      if (r.problems.length) throw new GateError(`view --mode ${mode} 没有写任何东西：\n  ${r.problems.join('\n  ')}`);
      const launcher = mode === 'prepare' ? writeLauncher(paths.featureRoot, (createContext({ feature, projectRoot })).contract?.local_reading_entry) : null;
      emit({ ok: true, feature, mode, ...r, ...(launcher ? { launcher } : {}) }, jsonMode,
        `[story view] ${mode}：${r.changed ? '已改写 AR/story.md' : 'AR/story.md 没有变化'}；正式图 ${r.counts.mermaid + r.counts.svg} 张，其中显示增强 SVG 的 ${r.counts.svg} 张\n`
        + [...r.notes, ...(launcher ? [launcher] : [])].map(n => `  - ${n}\n`).join(''));
      return 0;
    }
    if (cmd === 'review') {
      const bpId = values.get('--blueprint') || feature;
      if (values.get('--feedback')) { emit(buildFeedbackEnvelope(projectRoot, bpId, readJsonArg(values.get('--feedback'), projectRoot)), jsonMode); return 0; }
      if (flags.has('--admit')) { emit(admitAndPublishBlueprint(projectRoot, bpId, { candidatePath: values.get('--candidate') || null }), jsonMode); return 0; }
      if (flags.has('--check')) { emit(checkStoryReview(projectRoot, feature), jsonMode); return 0; }
      const targetArg = values.get('--target') || null;
      if (targetArg && targetArg !== 'blueprint' && targetArg !== 'story') {
        throw new GateError(`非法 --target 值：${targetArg}（应为 blueprint 或 story）`);
      }
      const forceBlueprint = targetArg === 'blueprint'
        || Boolean(values.get('--blueprint') || values.get('--candidate') || values.get('--before') || values.get('--changed') || flags.has('--full'));
      const forceStory = targetArg === 'story'
        || (!forceBlueprint && targetArg !== 'blueprint' && Boolean(values.get('--figure') || values.get('--reader') === 'unavailable' || values.get('--mode') || values.get('--reason') || values.get('--executor')));
      if (flags.has('--prepare')) {
        if (targetArg === 'blueprint' && values.get('--figure')) {
          throw new GateError('--target blueprint 不能与 --figure 同时使用');
        }
        const useStory = targetArg === 'story' || (targetArg !== 'blueprint' && (forceStory || (!forceBlueprint && readStatus(projectRoot, feature, statusOpts).stage !== 'S3')));
        if (useStory) {
          emit(prepareStoryReview(projectRoot, feature, {
            reader: values.get('--reader') || 'task', figureId: values.get('--figure') || null,
            forceNew: flags.has('--new'), mode: values.get('--mode') || null,
            creator: values.get('--creator') || null, reason: values.get('--reason') || '',
            taskPath: values.get('--task') || null,
            completion: values.get('--completion') ? readJsonArg(values.get('--completion'), projectRoot) : null,
          }), jsonMode); return 0;
        }
        const prepRes = prepareQuestioning(projectRoot, bpId, {
          candidatePath: values.get('--candidate') || null, beforeBlueprintPath: values.get('--before') || null,
          providerLabel: values.get('--provider') || 'independent-reviewer',
          changedDependencies: values.get('--changed') ? values.get('--changed').split(',').filter(Boolean) : [],
          forceFull: flags.has('--full'), forceNew: flags.has('--new'),
          taskPath: values.get('--task') || null,
          completion: values.get('--completion') ? readJsonArg(values.get('--completion'), projectRoot) : null,
          reason: values.get('--reason') || '',
        });
        emit(prepRes, jsonMode, formatReviewText('bp_prepare', prepRes)); return 0;
      }
      if (flags.has('--receive')) {
        const stNow = loadStateForFeature(paths).state;
        const pendingBpRounds = (stNow?.reviews ?? []).filter(r => r.kind === 'blueprint_questioning' && !r.superseded && !r.received);
        let taskPath = values.get('--task') || null;
        if (!taskPath && targetArg === 'blueprint' && pendingBpRounds.length === 1) {
          taskPath = pendingBpRounds[0].task;
        }
        if (!taskPath) throw new GateError('review --receive 必须传入 --task <任务md路径>');
        const completionObj = readJsonArg(values.get('--completion'), projectRoot);
        const receiptRaw = values.get('--receipt');
        if (!String(receiptRaw ?? '').trim()) throw new GateError('review --receive 必须传入 --receipt <短回执JSON或文件>');
        const taskNorm = String(taskPath).replace(/\\/g, '/');
        const matchedStory = targetArg === 'story' || (targetArg !== 'blueprint' && !forceBlueprint && (
          forceStory || taskNorm.includes('AR/story-src/reviews/')
          || (stNow?.reviews ?? []).some(r => (r.kind === 'story_review' || r.kind === 'figure_review') && taskNorm.endsWith(r.task))
        ));
        if (matchedStory) {
          const receiptStr = JSON.stringify(readJsonArg(receiptRaw, projectRoot));
          emit(receiveStoryReview(projectRoot, feature, {
            taskPath, completion: completionObj,
            receipt: receiptStr, providerId: values.get('--provider') || null, executor: values.get('--executor') || null,
            reason: values.get('--reason') || '',
          }), jsonMode); return 0;
        }
        let provider = String(values.get('--provider') || '').trim();
        if (!provider && targetArg === 'blueprint' && pendingBpRounds.length === 1) {
          const boundProv = String(pendingBpRounds[0].provider_label ?? '').trim();
          if (boundProv) provider = boundProv;
        }
        if (!provider) throw new GateError('review --receive 必须显式提供 --provider <独立读者标识>');
        const receiptObj = readJsonArg(receiptRaw, projectRoot);
        const recRes = receiveQuestioning(projectRoot, bpId, {
          taskPath, completion: completionObj,
          receipt: receiptObj, providerId: provider,
        });
        emit(recRes, jsonMode, formatReviewText('bp_receive', recRes)); return 0;
      }
    }
    const storyJs = path.resolve(paths.root, ...paths.extensionDir.split('/'), 'devops', 'adapters', 'scripts', 'story.js');
    if (cmd === 'publish') {
      if (flags.has('--register')) {
        const reg = registerStory(projectRoot, feature);
        if (reg.ok) {
          const u = afterCommand(projectRoot, feature, 'story');
          if (!u.ok) reg.usage_errors = u.errors;
        }
        emit(reg, jsonMode);
        return 0;
      }
      if (flags.has('--archive')) {
        const prep = prepareArchive(projectRoot, feature, { reply: values.get('--reply') || null, withDesignReference: flags.has('--with-design-reference') });
        if (!prep.publishable || flags.has('--prepare')) {
          emit({ ok: Boolean(prep.publishable), feature, step: 'prepare', publish: prep }, jsonMode);
          return prep.publishable ? 0 : 1;
        }
        const tok = fetchAdapterToken(paths, values.get('--token')), arch = runStep(process.execPath, [storyJs, 'archive', feature, tok, '--project-root', projectRoot], projectRoot);
        if (arch.status !== 0 || !arch.data?.success || !arch.data?.verified) {
          emit({ ok: false, feature, step: 'archive', publish: prep, archive: arch.data ?? (arch.stderr || arch.stdout).trim() }, jsonMode);
          return arch.status || 1;
        }
        const done = finalizeArchive(projectRoot, feature);
        emit({ ok: true, feature, publish: prep, archive: arch.data, finalized: done }, jsonMode);
        return 0;
      }
      if (flags.has('--restore')) {
        const prep = prepareRestore(projectRoot, feature, { archiveId: values.get('--archive-id') || null, reply: values.get('--reply') || null });
        if (!prep.restorable || flags.has('--prepare')) {
          emit({ ok: Boolean(prep.restorable), feature, step: 'prepare', prepare: prep }, jsonMode);
          return prep.restorable ? 0 : 1;
        }
        const tok = fetchAdapterToken(paths, values.get('--token')), rest = runStep(process.execPath, [storyJs, 'restore', feature, tok, '--project-root', projectRoot], projectRoot);
        if (rest.status !== 0 || !rest.data?.success || !rest.data?.verified) {
          emit({ ok: false, feature, step: 'restore', prepare: prep, restore: rest.data ?? (rest.stderr || rest.stdout).trim() }, jsonMode);
          return rest.status || 1;
        }
        const done = finalizeRestore(projectRoot, feature);
        emit({ ok: true, feature, prepare: prep, restore: rest.data, finalized: done }, jsonMode);
        return 0;
      }
    }
    if (cmd === 'update') {
      const act = values.get('--action') || ['inputs', 'prepare', 'status', 'close', 'restore', 'feedback'].find(k => flags.has(`--${k}`)) || 'status';
      const res = act === 'inputs' ? updateInputs(projectRoot, feature)
        : act === 'prepare' ? updatePrepare(projectRoot, feature, { result: values.get('--result') || null })
          : act === 'status' ? updateStatus(projectRoot, feature)
            : act === 'close' ? updateClose(projectRoot, feature)
              : act === 'restore' ? updateRestore(projectRoot, feature)
                : act === 'feedback' ? updateFeedback(projectRoot, feature, { questioningCandidate: values.get('--questioning-candidate') || null })
                  : (() => { throw new UpdateError(`未知 update 动作：${act}`); })();
      let uRes = null;
      if ((act === 'inputs' || act === 'prepare') && res?.ok !== false) {
        uRes = recordUsage(projectRoot, 'begin', { feature, step: 'story update' });
      }
      if (uRes && !uRes.ok) res.usage_errors = [...(res.usage_errors ?? []), ...uRes.errors];
      emit(res, jsonMode || true);
      return res.ok === false ? 1 : 0;
    }
    if (cmd === 'dispatch') {
      const explicitPhase = values.get('--phase') || null;
      const prepareOnly = flags.has('--prepare-only');
      const native = loadNative(projectRoot);
      const { classifyFeatureId } = native.module('scripts/utils/feature-identity.js');
      const featKind = classifyFeatureId(feature);
      if (featKind?.kind !== 'cu') {
        emit({
          ok: true,
          feature,
          phase: explicitPhase || 'spec',
          kind: featKind?.kind ?? 'feature',
          scope: null,
          scope_owner: null,
          prepared: false,
          route: 'plain_feature',
          cu_requirement: null,
          files: [],
          partCount: 0,
          note: '普通非 CU Feature 不经 CU 制备或制卡，直读当前原生请求、验收与契约，以及原生装配的知识正文与义务',
        }, jsonMode);
        return 0;
      }

      const routingSentence = '/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。';
      const explicitStoryFeature = values.get('--story-feature') || null;
      const reqFileArg = values.get('--requirement-file') || null;
      const reqTextArg = values.get('--requirement') || null;
      if (reqFileArg && reqTextArg) {
        emit(failResult(feature, 'mutually_exclusive_requirement', '--requirement-file 与 --requirement 互斥，不能同时提供', '仅传其中一个真实来源参数'), true);
        return 1;
      }
      const reqPhasesArg = values.get('--requested-phases')
        ? values.get('--requested-phases').split(',').map(s => s.trim()).filter(Boolean)
        : null;
      const reqResArg = (multiValues.get('--requested-results') ?? [])
        .map(s => String(s))
        .filter(s => s.trim().length > 0);
      const hasResultsFlag = reqResArg.length > 0;

      // --impact-behavior-change / --impact-reason / --impact-basis 齐备或全省
      const hasImpactChange = values.has('--impact-behavior-change');
      const hasImpactReason = values.has('--impact-reason');
      const impactBasisList = (multiValues.get('--impact-basis') ?? []).map(s => String(s).trim()).filter(Boolean);
      const hasImpactBasis = impactBasisList.length > 0;
      const hasAnyImpact = hasImpactChange || hasImpactReason || hasImpactBasis;
      const impactChangeVal = values.get('--impact-behavior-change');
      const impactReasonVal = String(values.get('--impact-reason') ?? '').trim();
      if (hasAnyImpact) {
        const validBool = impactChangeVal === 'true' || impactChangeVal === 'false';
        if (!hasImpactChange || !validBool || !impactReasonVal || !hasImpactBasis) {
          emit(failResult(
            feature,
            'invalid_impact_args',
            '影响判断参数 --impact-behavior-change <true|false>、--impact-reason <理由>、--impact-basis <路径> 须齐备或全省',
            '补齐全部三组影响参数，或同时省略让原生按标准规则处理',
          ), true);
          return 1;
        }
      }

      // 1) 父 Story 登记门禁（零写盘前检查）
      const bpId = featKind.blueprintId;
      const storyFeatureArg = explicitStoryFeature || (!reqFileArg && !reqTextArg ? (bpId || null) : null);
      let parentPaths = resolveProjectPaths(projectRoot, bpId);
      let parentLoaded = null;
      if (storyFeatureArg) {
        parentPaths = resolveProjectPaths(projectRoot, storyFeatureArg);
        parentLoaded = loadStateForFeature(parentPaths);
        const storyStateExists = parentLoaded.ok && parentLoaded.exists;
        if (explicitStoryFeature || storyStateExists) {
          if (!parentLoaded.ok || !parentLoaded.exists || !parentLoaded.state?.story?.registered_at) {
            const reason = !parentLoaded.ok
              ? (parentLoaded.error?.observed || `父 Story ${storyFeatureArg} 状态不可读`)
              : !parentLoaded.exists
                ? `未找到父 Story 状态 ${storyFeatureArg}/AR/story-src/state.json`
                : `父 Story ${storyFeatureArg} 尚未完成正式登记`;
            emit(failResult(feature, 'story_not_registered', reason, `先在 ${storyFeatureArg} 完成成文审查与 publish --register 后再 dispatch`), true);
            return 1;
          }
        }
      }

      // 2) 统一只读选路（先核父运行、当前持有者、就绪、候选，严禁提前写盘）
      const explicitCompTarget = values.get('--completion-target') || null;
      if (explicitCompTarget && !['feature', 'request'].includes(explicitCompTarget)) {
        emit(failResult(feature, 'invalid_completion_target', `--completion-target 仅支持 feature 或 request，收到 ${explicitCompTarget}`, '传入合法 --completion-target'), true);
        return 1;
      }
      const adapterExplicit = values.get('--adapter') || null;
      const parentStateObj = parentLoaded?.ok && parentLoaded?.exists ? parentLoaded.state : null;
      const sel = selectCuDeliveryAction(parentPaths, parentStateObj, {
        blueprintId: bpId,
        targetCu: feature,
        explicitPhase,
        expectedRequirementPath: reqFileArg,
        requirement: reqTextArg,
        expectedPhases: reqPhasesArg,
        expectedResults: hasResultsFlag ? reqResArg : null,
        completionTarget: explicitCompTarget,
        adapter: adapterExplicit,
      });

      // 2a) 父 Feature 已有 initial_design 运行持有：直接交给整单原生入口（零写盘）
      if (sel.scope_owner === 'initial_design') {
        const okParent = sel.outcome !== 'blocked';
        emit({
          ok: okParent,
          feature,
          phase: sel.current_phase || explicitPhase || null,
          kind: 'cu',
          scope_owner: 'initial_design',
          run_id: sel.current_run_id ?? null,
          prepared: false,
          prepare_only: prepareOnly,
          already_satisfied: sel.outcome === 'complete',
          routing: routingSentence,
          parent_delivery: sel.parent_delivery ?? null,
          next_public_command: sel.next_public_command ?? null,
          ...(sel.status_command ? { status_command: sel.status_command } : {}),
          ...(sel.reason ? { reason: sel.reason } : {}),
          ...(!okParent ? { blocked: true, missing: [sel.reason || '父 Feature initial_design 运行异常'] } : {}),
        }, jsonMode);
        return okParent ? 0 : 1;
      }

      const cuState = sel.target_cu_state ?? sel.current_cu_state ?? null;
      const isFreshPreparation = cuState?.next === 'dispatch';

      // 2b) 非首次制备且已受阻 / 失配 / 无可执行 CU（零写盘，保原绑定字节不动）
      if (!isFreshPreparation && (!cuState || cuState.state === 'blocked' || cuState.outcome === 'blocked')) {
        const blockReason = cuState?.reason || sel.reason || `CU ${feature} 当前不可推进`;
        emit({
          ok: false,
          feature,
          phase: cuState?.phase ?? sel.current_phase ?? explicitPhase ?? null,
          kind: 'cu',
          scope: cuState?.resolved?.scope ?? null,
          scope_owner: cuState?.scope_owner ?? sel.scope_owner ?? null,
          run_id: cuState?.run_id ?? sel.current_run_id ?? null,
          prepared: false,
          prepare_only: prepareOnly,
          already_satisfied: false,
          blocked: true,
          missing: [blockReason],
          routing: routingSentence,
          ...(cuState?.reused ? { reused_scope: cuState.reused } : {}),
          ...(cuState?.ownership_issues?.length ? { ownership_issues: cuState.ownership_issues } : {}),
          next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const uxRaw = values.has('--ux') ? values.get('--ux') : undefined;
      const uxPaths = uxRaw !== undefined ? uxRaw.split(',').map(s => s.trim()).filter(Boolean) : undefined;
      const effectiveStoryForCu = explicitStoryFeature || (parentLoaded?.ok && parentLoaded?.exists ? storyFeatureArg : null);
      const cuDirRel = cuState?.resolved?.feature_path || `doc/features/${bpId}/${feature.split('--').pop()}`;
      const existingPrimaryRel = `${cuDirRel}/cu-requirement.md`;
      const existingPrimaryAbs = path.resolve(projectRoot, existingPrimaryRel);
      const inspectExistingCuReq = () => {
        const buf = fs.readFileSync(existingPrimaryAbs);
        return {
          ok: true,
          feature,
          path: existingPrimaryRel,
          sha256: sha256Hex(buf),
          bytes: buf.length,
          reused: true,
          preserved: true,
        };
      };

      // 2c) 已冻结 / 已有 run / 已有匹配候选（先不改原绑定，仅按需读取或为已绑定作者生成/刷新卡）
      if (!isFreshPreparation) {
        const activePhase = explicitPhase || cuState?.phase || sel.current_phase || 'plan';
        const effectiveRunId = cuState?.run_id ?? cuState?.resolved?.run_id ?? sel.current_run_id ?? null;
        let cuReq = null;
        const callerRequestedNewUx = Array.isArray(uxPaths) && uxPaths.length > 0;
        const boundReqRel = cuState?.resolved?.requirement_path || cuState?.candidate?.requirement_path || null;
        if (fs.existsSync(existingPrimaryAbs) && !callerRequestedNewUx && !flags.has('--preserve-existing') && !explicitPhase) {
          cuReq = inspectExistingCuReq();
        } else if (boundReqRel || effectiveStoryForCu || reqFileArg || reqTextArg) {
          const allowReqCall = Boolean(callerRequestedNewUx || flags.has('--preserve-existing') || !fs.existsSync(existingPrimaryAbs));
          if (allowReqCall) {
            const pOpts = {
              phase: activePhase,
              uxPaths,
              adapter: adapterExplicit || undefined,
              fidelity: values.get('--fidelity'),
              storyFeature: effectiveStoryForCu,
              requirementFile: reqFileArg || (boundReqRel && boundReqRel !== existingPrimaryRel ? boundReqRel : null),
              requirement: reqTextArg,
              goalRunId: effectiveRunId || undefined,
              preserveExisting: true,
            };
            cuReq = prepareCuRequirement(projectRoot, feature, pOpts);
          } else {
            cuReq = inspectExistingCuReq();
          }
        }
        if (cuReq && cuReq.ok === false) {
          emit({
            ok: false,
            feature,
            phase: activePhase,
            kind: 'cu',
            scope: cuState?.resolved?.scope ?? null,
            scope_owner: cuState?.scope_owner ?? sel.scope_owner ?? null,
            run_id: effectiveRunId,
            prepared: false,
            prepare_only: prepareOnly,
            already_satisfied: false,
            blocked: true,
            ux_gaps: cuReq.ux_gaps ?? [],
            missing: (cuReq.ux_gaps ?? []).map(g => g.reason || `${g.kind}: ${g.path}`),
            cu_requirement: cuReq,
            routing: routingSentence,
            next_public_command: null,
          }, jsonMode);
          return 1;
        }
        let card = { scope: cuState?.resolved?.scope ?? 'not_frozen', scope_owner: cuState?.scope_owner ?? null, files: [], partCount: 0 };
        if (cuState?.state === 'action' && activePhase && ['spec', 'plan', 'coding', 'review', 'ut', 'testing'].includes(activePhase)) {
          card = writeCuObligationCard(projectRoot, feature, activePhase, {
            out: values.get('--out') || null,
            cuRequirementPath: cuReq?.path || boundReqRel || undefined,
            goalRunId: effectiveRunId || undefined,
          });
        }
        let uRes = null;
        if (!prepareOnly && cuState?.state === 'action' && USAGE_STEPS.includes(activePhase)) {
          uRes = recordUsage(projectRoot, 'begin', { feature, step: activePhase });
        }
        emit({
          ok: true,
          feature,
          phase: activePhase,
          kind: 'cu',
          scope: card.scope,
          scope_owner: cuState?.scope_owner ?? card.scope_owner ?? null,
          run_id: effectiveRunId,
          prepared: Boolean(cuReq),
          prepare_only: prepareOnly,
          already_satisfied: cuState?.state === 'satisfied',
          routing: routingSentence,
          cu_requirement: cuReq,
          files: card.files,
          partCount: card.partCount,
          next_public_command: cuState?.next_public_command ?? sel.next_public_command ?? null,
          ...(cuState?.status_command ? { status_command: cuState.status_command } : {}),
          ...(cuState?.reused ? { reused_scope: cuState.reused } : {}),
          ...(cuState?.openable_artifacts ? { openable_artifacts: cuState.openable_artifacts } : {}),
          ...(cuState?.reason ? { reason: cuState.reason } : {}),
          ...(uRes && !uRes.ok ? { usage_errors: uRes.errors } : {}),
        }, jsonMode);
        return 0;
      }

      // 3) 确属首次制备（!cand.exists 且 CU 已就绪）：先要求明确参数（不造默认 6 阶段、不用阶段名代结果）
      const missingParams = [];
      if (!reqPhasesArg?.length) {
        missingParams.push('缺少 --requested-phases（须由主会话按本单实际工程工作传入，禁止默认填六阶段）');
      }
      if (!hasResultsFlag) {
        missingParams.push('缺少 --requested-results（可重复参数，须逐项传入本次实际点名成果，禁止用阶段名替代）');
      }
      if (missingParams.length) {
        emit({
          ok: false,
          feature,
          phase: explicitPhase || reqPhasesArg?.[0] || null,
          kind: 'cu',
          scope: cuState?.resolved?.scope ?? 'not_frozen',
          scope_owner: null,
          run_id: null,
          prepared: false,
          prepare_only: prepareOnly,
          already_satisfied: false,
          blocked: true,
          missing: missingParams,
          routing: routingSentence,
          next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const compTarget = explicitCompTarget || 'feature';
      const firstPhase = explicitPhase || reqPhasesArg[0];
      const cuReq = prepareCuRequirement(projectRoot, feature, {
        phase: firstPhase,
        uxPaths,
        adapter: adapterExplicit || undefined,
        fidelity: values.get('--fidelity'),
        storyFeature: effectiveStoryForCu,
        requirementFile: reqFileArg,
        requirement: reqTextArg,
        preserveExisting: flags.has('--preserve-existing'),
      });
      // 若外部 --requirement-file 同目录存在未采用旁图，也同时校验外部原件自身（仅拦截额外未采用发现）
      if (reqFileArg && cuReq.ok !== false && cuReq.path !== reqFileArg) {
        const extCheck = verifyNativeRequirementUxParity(native, feature, cuReq.ux_images ?? [], { requirementFile: reqFileArg });
        const extraGaps = (extCheck.gaps ?? []).filter(g => g.kind === 'extra_discovered_image');
        if (extraGaps.length) {
          cuReq.ok = false;
          cuReq.ux_gaps = [...(cuReq.ux_gaps ?? []), ...extraGaps];
          if (cuReq.path && !cuReq.versioned && !cuReq.reused) {
            try { fs.unlinkSync(path.resolve(projectRoot, cuReq.path)); } catch {}
          }
        }
      }
      if (cuReq.ok === false) {
        emit({
          ok: false,
          feature,
          phase: firstPhase,
          kind: 'cu',
          scope: 'not_frozen',
          scope_owner: null,
          run_id: null,
          prepared: false,
          prepare_only: prepareOnly,
          already_satisfied: false,
          blocked: true,
          ux_gaps: cuReq.ux_gaps ?? [],
          missing: (cuReq.ux_gaps ?? []).map(g => g.reason || `${g.kind}: ${g.path}`),
          cu_requirement: cuReq,
          routing: routingSentence,
          next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const reqBasisFlag = reqTextArg && !reqFileArg && !effectiveStoryForCu
        ? `--requirement ${shellArg(reqTextArg)}`
        : `--requirement-file ${shellArg(cuReq.path || reqFileArg)}`;
      const resultFlags = reqResArg.map(r => `--requested-results ${shellArg(r)}`).join(' ');
      const impactFlags = hasAnyImpact
        ? ` --impact-behavior-change ${impactChangeVal} --impact-reason ${shellArg(impactReasonVal)} ${impactBasisList.map(b => `--impact-basis ${shellArg(b)}`).join(' ')}`
        : '';
      const nextPublicCmd = `npx ts-node framework/harness/scripts/goal-mode-entry.ts --prepare-scope --completion-target ${compTarget} --requested-phases ${reqPhasesArg.join(',')} ${resultFlags}${impactFlags} --feature ${feature} ${reqBasisFlag}`;

      const card = writeCuObligationCard(projectRoot, feature, firstPhase, {
        out: values.get('--out') || null,
        cuRequirementPath: cuReq.path,
      });
      clearFeatureCache(projectRoot, feature);

      let uRes = null;
      if (!prepareOnly && USAGE_STEPS.includes(firstPhase)) {
        uRes = recordUsage(projectRoot, 'begin', { feature, step: firstPhase });
      }
      emit({
        ok: true,
        feature,
        phase: firstPhase,
        kind: 'cu',
        scope: card.scope,
        scope_owner: card.scope_owner ?? null,
        run_id: null,
        prepared: true,
        prepare_only: prepareOnly,
        already_satisfied: false,
        routing: routingSentence,
        cu_requirement: cuReq,
        files: card.files,
        partCount: card.partCount,
        next_public_command: nextPublicCmd,
        ...(uRes && !uRes.ok ? { usage_errors: uRes.errors } : {}),
      }, jsonMode);
      return 0;
    }
    void atomicWriteJson;
    emit(failResult('story-cli', 'command_not_wired_yet', `${cmd} 需传入对应子动作参数`, `运行 story-cli ${cmd} --help`), true);
    return 1;
  } catch (err) {
    const code = err instanceof MaterialError ? 'material_error' : err instanceof GateError ? 'gate_error' : err instanceof UpdateError ? 'update_error' : err instanceof CommandFailure ? 'check_failed' : 'cli_error';
    emit(failResult(feature || 'story-cli', code, String(err?.message ?? err), '按错误提示修正输入或先运行 story-cli next'), true);
    return 1;
  }
}

main().then(code => { if (process.exitCode === undefined) process.exitCode = code; });
