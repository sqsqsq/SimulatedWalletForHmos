#!/usr/bin/env node
/** Story Extension 单一 Node ESM 命令行前台（`story-cli`）。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  atomicWriteJson, authorizedDeliveryPlan, canonicalJson, CommandFailure, createContext, driveNext, failResult,
  frozenActionCommand, loadStateForFeature, nextPendingPhaseForCu, readStatus, readText, resolveAuthorizedDeliveryTarget,
  resolveProjectPaths, sha256Hex,
} from './next-driver.mjs';
import {
  applyMeetingCorrections, captionImage, designSource, fillScopeItems, importSources, markImageUnused, markImageUsed, MaterialError,
  materializeScope, previewSource, retireSource,
} from './materials.mjs';
import {
  admitAndPublishBlueprint, buildFeedbackEnvelope, computeMaterialBasis, decide, GateError, loadDeliveryOptions,
  prepareDeliveryGate, prepareMaterialGate, prepareQuestioning, receiveQuestioning, validateOperationOutcomes,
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
import { inspectScopeCandidate, loadNative, readBlueprint, readFeature, verifyReusedScope } from '../../../../hooks/shared/framework-access.mjs';
import { prepareCuRequirement, writeCuObligationCard } from '../../../../hooks/shared/knowledge-task.mjs';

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
  next: '用法: story-cli next --feature <编号> [--delivery submit|pause|implement] [--project-root <根>] [--json]\n首次建骨架与 state.json，并输出当前门的单张五槽短卡。',
  import: '用法: story-cli import --feature <编号> [--scope <json>] [--meeting-corrections [--meeting <路径>]] [--retire <key>] [--caption-image <p>] [--preview <p>] [--json]',
  decide: '用法: story-cli decide --feature <编号> --input <json> [--project-root <根>] [--json]\n核验问号与基线摘要后原子写入 state.json。',
  project: '用法: story-cli project --feature <编号> [--project-root <根>] [--json]\n初始化或幂等同步十章 AR/story.md、正式图 .mmd 源、附录机器区与全篇编号。',
  check: '用法: story-cli check --feature <编号> [--draft|--deliver|--outcomes] [--project-root <根>] [--json]',
  view: '用法: story-cli view --feature <编号> [--status|--mode mermaid|svg|prepare|toggle] [--id <fid>] [--project-root <根>] [--json]',
  review: [
    '用法: story-cli review --feature <编号> [--target blueprint|story] (--prepare|--receive|--check|--admit|--feedback <j>)',
    '  蓝图质询(S3): --prepare [--blueprint <id>] [--candidate <p>] [--before <p>] [--changed <csv>] [--full] [--new] [--provider <id>]',
    '                 (显式替代失效轮: --target blueprint --prepare --new --task <p> --completion <j> --reason <说明>)',
    '               | --receive --task <p> --completion <j> --receipt <j> --provider <id> | --admit',
    '  Story/图审(S4): --prepare --reader task|unavailable [--figure <fid>] [--new] [--mode continue|replace] [--creator <id>] [--reason <说明>]',
    '               | --receive --task <p> --completion <j> --receipt <j> [--executor <id>|--provider <id>] | --check',
  ].join('\n'),
  publish: '用法: story-cli publish --feature <编号> (--register|--archive|--restore) [--prepare] [--reply <r>] [--with-design-reference] [--archive-id <id>] [--token <t>] [--json]',
  update: '用法: story-cli update --feature <编号> (--inputs|--prepare|--status|--close|--restore|--feedback) [--result materials|documents] [--json]',
  dispatch: '用法: story-cli dispatch --feature <cuFID> [--phase spec|plan|coding|review|ut|testing] [--ux <p1,p2>] [--story-feature <id>] [--requirement-file <f>] [--prepare-only] [--project-root <根>] [--json]\n由前台按当期身份制备当前 CU 短请求（≤3000 B）、阶段义务卡（≤4096 B/块）与可直接运行的下一跳公开调用；不代冻结、不代签；普通非 CU Feature 原样分流。',
};

HELP_BY_CMD.next = `用法: story-cli next --feature <编号> [--delivery ${loadDeliveryOptions('system').map(o => o.id).join('|')}] [--project-root <根>] [--json]\n首次建骨架与 state.json，并输出当前门的单张五槽短卡。`;

function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith('--')) { values.set(a, next); i += 1; } else flags.add(a);
    } else if (a === '-h') flags.add('--help');
    else positionals.push(a);
  }
  return { cmd: positionals[0] || null, flags, values };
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
  const { cmd, flags, values } = parseArgs(process.argv.slice(2));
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
      let res = driveNext(projectRoot, feature, statusOpts);
      const deliveryChoice = values.get('--delivery');
      if (deliveryChoice) {
        if (res.stage !== 'S5') throw new GateError(`当前处于 ${res.stage}，仅在 S5 登记完成后可用 --delivery`);
        const allOpts = loadDeliveryOptions('system');
        const allowedOpts = loadDeliveryOptions(paths.source);
        const picked = allowedOpts.find(o => o.key === deliveryChoice);
        if (!picked) {
          const remoteOnly = allOpts.find(o => o.key === deliveryChoice && o.remote_only);
          if (remoteOnly && paths.source !== 'system') {
            throw new GateError(`${paths.feature} 为本地需求，不适用 ${deliveryChoice}（可用 ${allowedOpts.map(o => o.key).join('|')}）`);
          }
          throw new GateError(`非法 --delivery 值：${deliveryChoice}（应为 ${allowedOpts.map(o => o.key).join('|')}）`);
        }
        const st = readJsonSafe(paths.statePath);
        if (st?.pending_question?.id === 'delivery-target') {
          throw new GateError('当前存在待答交付去向问题 delivery-target，禁止绕过提问写入交付状态；请由用户真实答复后执行 decide --input');
        }
        const existingAuth = st ? resolveAuthorizedDeliveryTarget(paths, st) : { target: '' };
        if (existingAuth.target) {
          throw new GateError(`已存在生效交付授权（${existingAuth.target}，来源=${existingAuth.source}），禁止用 --delivery 覆盖原回答`);
        }
        if (st) {
          st.delivery = {
            target: deliveryChoice,
            decision: deliveryChoice,
            phases: picked.phases,
            expected_results: picked.expected_results,
            authorization_source: 'cli_delivery_flag',
            story_sha256: st.story?.story_sha256 ?? null,
            decided_at: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z'),
          };
          atomicWriteJson(paths.statePath, st);
          statusOpts._bpCache = {};
          res = driveNext(projectRoot, feature, statusOpts);
        }
      }
      if (res.ok && res.stage === 'S2' && res.outcome === 'action' && res.next === 'decide') {
        const gaps = readJsonSafe(path.join(paths.srcDir, '.material-gaps.json'));
        prepareMaterialGate(projectRoot, feature, { missing: gaps?.missing ?? [], why: gaps?.why ?? '' });
        statusOpts._bpCache = {};
        res = driveNext(projectRoot, feature, statusOpts);
      }
      if (res.ok && res.stage === 'S5' && res.outcome === 'action' && res.next === 'decide') {
        prepareDeliveryGate(projectRoot, feature);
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
      if (values.get('--caption-image')) {
        const img = values.get('--caption-image');
        const out = values.get('--caption') ? captionImage(projectRoot, feature, img, values.get('--caption'))
          : values.get('--unused') ? markImageUnused(projectRoot, feature, img, values.get('--unused'))
            : flags.has('--used') ? markImageUsed(projectRoot, feature, img) : (() => { throw new MaterialError('缺 --caption / --unused / --used'); })();
        emit(out, jsonMode); return 0;
      }
      if (flags.has('--meeting-corrections')) {
        emit(applyMeetingCorrections(projectRoot, feature, { meeting: values.get('--meeting') || null }), jsonMode);
        return 0;
      }
      if (values.get('--retire')) { emit(retireSource(projectRoot, feature, values.get('--retire')), jsonMode); return 0; }
      if (values.get('--scope')) {
        const wanted = readJsonArg(values.get('--scope'), projectRoot);
        if (flags.has('--fill-only')) { emit({ ok: true, items: fillScopeItems(paths.featureRoot, projectRoot, wanted).map(f => f.entry) }, jsonMode); return 0; }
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
      if (flags.has('--outcomes')) {
        const read = readBlueprint(projectRoot, values.get('--blueprint') || feature, 'draft', feature);
        if (read.status !== 'ok') throw new GateError(`蓝图 ${feature} 不可读（${read.status}）`);
        const problems = validateOperationOutcomes(projectRoot, read.blueprint);
        emit({ ok: problems.length === 0, feature, problems }, true); return problems.length ? 1 : 0;
      }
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
        || Boolean(values.get('--blueprint') || values.get('--candidate') || values.get('--before') || values.get('--changed') || flags.has('--full'))
        || (flags.has('--prepare') && flags.has('--new') && Boolean(values.get('--task') || values.get('--completion')) && targetArg !== 'story');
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
          forceStory || taskNorm.includes('/AR/story-src/reviews/')
          || (stNow?.reviews ?? []).some(r => (r.kind === 'story_review' || r.kind === 'figure_review') && taskNorm.endsWith(r.task))
        ));
        if (matchedStory) {
          const receiptStr = JSON.stringify(readJsonArg(receiptRaw, projectRoot));
          emit(receiveStoryReview(projectRoot, feature, {
            taskPath, completion: completionObj,
            receipt: receiptStr, providerId: values.get('--provider') || null, executor: values.get('--executor') || null,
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
      const explicitPhase = values.get('--phase') || null, prepareOnly = flags.has('--prepare-only');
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
      const explicitStoryFeature = values.get('--story-feature') || null;
      const reqFileArg = values.get('--requirement-file') || null;
      const reqTextArg = values.get('--requirement') || null;
      const storyFeatureArg = explicitStoryFeature || (!reqFileArg && !reqTextArg ? (featKind?.blueprintId || null) : null);
      let parentLoaded = null;
      let parentAuth = null;
      if (storyFeatureArg) {
        const parentPaths = resolveProjectPaths(projectRoot, storyFeatureArg);
        parentLoaded = loadStateForFeature(parentPaths);
        if (parentLoaded.ok && parentLoaded.exists && parentLoaded.state) {
          parentAuth = resolveAuthorizedDeliveryTarget(parentPaths, parentLoaded.state);
        }
      }
      const authPlan = authorizedDeliveryPlan(parentAuth);
      const preRes = readFeature(projectRoot, feature, explicitPhase || authPlan.phases[0] || 'plan');
      if (explicitStoryFeature && (!parentLoaded?.exists || !parentAuth?.target || !authPlan.authorized)) {
        const reason = !parentLoaded?.exists
          ? `未找到父 Story 状态 ${explicitStoryFeature}/AR/story-src/state.json`
          : !parentAuth?.target
            ? `父 Story ${explicitStoryFeature} 尚未确认有效交付去向（target=${parentAuth?.source ?? 'none'}）`
            : `父 Story ${explicitStoryFeature} 当前授权为「${parentAuth.target}」，未授权施工`;
        emit(failResult(feature, 'delivery_not_authorized', reason, `先在 ${explicitStoryFeature} 完成交付去向确认（next/decide）后再 dispatch`), true);
        return 1;
      }
      if (!explicitStoryFeature && !reqFileArg && !reqTextArg && storyFeatureArg && parentLoaded?.exists && !authPlan.authorized && preRes?.scope !== 'frozen') {
        const reason = !parentAuth?.target
          ? `父 Story ${storyFeatureArg} 尚未确认有效交付去向（target=${parentAuth?.source ?? 'none'}）`
          : `父 Story ${storyFeatureArg} 当前授权为「${parentAuth.target}」，未授权施工`;
        emit(failResult(feature, 'delivery_not_authorized', reason, `先在 ${storyFeatureArg} 完成交付去向确认或显式传入 --requirement-file`), true);
        return 1;
      }
      let phase = explicitPhase;
      if (!phase) {
        if (preRes?.scope === 'frozen' && Array.isArray(preRes.phase_chain) && preRes.phase_chain.length) {
          phase = nextPendingPhaseForCu(projectRoot, feature, preRes, authPlan.phases)?.phase ?? preRes.phase_chain[0];
        } else if (authPlan.authorized && authPlan.phases.length) {
          phase = authPlan.phases[0];
        } else {
          emit(failResult(feature, 'missing_phase', '独立 CU 未获 Story 施工授权时必须显式传入 --phase（或已冻结作用域）', '传入 --phase <spec|plan|...>'), true);
          return 1;
        }
      }
      const uxRaw = values.has('--ux') ? values.get('--ux') : undefined;
      const cuReq = prepareCuRequirement(projectRoot, feature, {
        phase,
        uxPaths: uxRaw !== undefined ? uxRaw.split(',').map(s => s.trim()).filter(Boolean) : undefined,
        adapter: values.get('--adapter'),
        fidelity: values.get('--fidelity'),
        storyFeature: explicitStoryFeature,
        requirementFile: reqFileArg,
        requirement: reqTextArg,
        preserveExisting: flags.has('--preserve-existing'),
      });
      const card = writeCuObligationCard(projectRoot, feature, phase, {
        out: values.get('--out') || null,
        cuRequirementPath: cuReq.path,
      });
      const afterRes = preRes?.scope === 'frozen' ? preRes : readFeature(projectRoot, feature, phase);
      const reqBasisFile = reqFileArg
        || (afterRes?.scope === 'frozen' && afterRes?.requirement_path ? afterRes.requirement_path : cuReq.path);
      const adapterArg = values.get('--adapter') || '<adapter>';
      let nextPublicCmd = null;
      let statusCommand = null;
      let alreadySatisfied = false;
      let reusedScope = null;
      let missing = [];
      let candidateBlocked = false;
      if (card.scope === 'frozen') {
        const chain = Array.isArray(afterRes?.phase_chain) ? afterRes.phase_chain : [];
        if (card.scope_owner === 'run' && afterRes?.run_id) {
          nextPublicCmd = `npx ts-node framework/harness/scripts/goal-mode-entry.ts --feature ${feature} --run-id ${afterRes.run_id} --adapter ${adapterArg} --run-mode attended --next`;
          statusCommand = `npx ts-node framework/harness/scripts/goal-status.ts --feature ${feature} --run-id ${afterRes.run_id}`;
        } else if (!chain.length) {
          reusedScope = verifyReusedScope(projectRoot, feature, { goalRunId: afterRes?.run_id ?? undefined });
          if (reusedScope.complete) {
            alreadySatisfied = true;
          } else {
            missing = reusedScope.reasons ?? ['空链复用结果或请求产物缺失'];
          }
        } else {
          const pending = nextPendingPhaseForCu(projectRoot, feature, afterRes, explicitPhase ? [explicitPhase] : authPlan.phases);
          const dispOk = pending?.disposition?.status === 'ok' && pending.disposition.completion_eligible && !(pending.disposition.completion_blocking?.length);
          const ev = pending?.evidence;
          const chainFresh = Boolean(ev?.status === 'ok' && Array.isArray(ev.results)
            && chain.every(ph => {
              const r = ev.results.find(x => x?.phase === ph);
              return r && r.verdict === 'fresh';
            }));
          if (dispOk && chainFresh) {
            alreadySatisfied = true;
          } else {
            nextPublicCmd = frozenActionCommand(feature, afterRes, pending, projectRoot);
          }
        }
      } else {
        const reqPhasesArg = values.get('--requested-phases')
          ? values.get('--requested-phases').split(',').map(s => s.trim()).filter(Boolean)
          : null;
        const reqResExplicit = values.get('--requested-results')
          ? values.get('--requested-results').split(',').map(s => s.trim()).filter(Boolean)
          : null;
        const reqPhases = authPlan.authorized ? authPlan.phases : (reqPhasesArg?.length ? reqPhasesArg : [phase]);
        const compTarget = authPlan.authorized ? authPlan.completionTarget : (values.get('--completion-target') || 'request');
        const reqResArg = reqResExplicit?.length
          ? reqResExplicit
          : (authPlan.authorized ? authPlan.expectedResults : reqPhases);
        const cand = inspectScopeCandidate(projectRoot, feature, {
          expectedRequirementPath: reqFileArg || (storyFeatureArg && parentLoaded?.exists ? reqBasisFile : null),
          expectedPhases: reqPhases,
          expectedResults: reqResArg,
          completionTarget: compTarget,
        });
        if (cand.exists) {
          if (cand.matches_authorization && !(cand.unresolved?.length)) {
            const extDir = resolveProjectPaths(projectRoot, storyFeatureArg || feature).extensionDir;
            nextPublicCmd = `node ${extDir}/devops/base/hooks/shared/knowledge-task.mjs --project-root . --feature ${feature} --freeze-scope`;
          } else {
            missing = cand.mismatch_reasons?.length ? cand.mismatch_reasons : ['候选作用域与当前授权或需求不匹配'];
            nextPublicCmd = null;
            candidateBlocked = true;
          }
        } else {
          nextPublicCmd = `npx ts-node framework/harness/scripts/goal-mode-entry.ts --prepare-scope --completion-target ${compTarget} --requested-phases ${reqPhases.join(',')} --requested-results ${(reqResArg.length ? reqResArg : reqPhases).join(',')} --feature ${feature} --requirement-file ${reqBasisFile}`;
        }
      }
      let uRes = null;
      if (!prepareOnly && USAGE_STEPS.includes(phase)) uRes = recordUsage(projectRoot, 'begin', { feature, step: phase });
      emit({
        ok: !candidateBlocked,
        feature,
        phase,
        kind: 'cu',
        scope: card.scope,
        scope_owner: card.scope_owner ?? null,
        run_id: afterRes?.run_id ?? null,
        prepared: true,
        prepare_only: prepareOnly,
        already_satisfied: alreadySatisfied,
        ...(parentAuth?.target ? { authorized_target: parentAuth.target } : {}),
        cu_requirement: cuReq,
        files: card.files,
        partCount: card.partCount,
        next_public_command: nextPublicCmd,
        ...(statusCommand ? { status_command: statusCommand } : {}),
        ...(reusedScope ? { reused_scope: reusedScope } : {}),
        ...(missing.length ? { blocked: true, missing } : {}),
        ...(uRes && !uRes.ok ? { usage_errors: uRes.errors } : {}),
      }, jsonMode);
      return candidateBlocked ? 1 : 0;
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
