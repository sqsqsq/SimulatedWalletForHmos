#!/usr/bin/env node
/** Story Extension 单一 Node ESM 命令行前台（`story-cli`）。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import {
  atomicWriteJson, canonicalJson, CommandFailure, createContext, driveNext, failResult,
  inspectCuDeliveryTarget, LAUNCH_PIN_FLAGS, loadStateForFeature, readStatus, readText,
  resolveProjectPaths, sha256Hex,
} from './next-driver.mjs';
import {
  applyMeetingCorrections, designSource, importSources, MaterialError,
  materializeScope, previewSource, resolveAdoptedMaterials, retireSource,
} from './materials.mjs';
import {
  admitAndPublishBlueprint, buildFeedbackEnvelope, computeMaterialBasis, decide, GateError,
  prepareMaterialGate, prepareQuestioning, receiveQuestioning,
} from './gates.mjs';
import {
  checkStoryReview, inspectFigureViewEligibility, prepareStoryReview, receiveStoryReview, summarizeAuthoringInputs,
} from './review.mjs';
import {
  checkDeliverV1, derivePublishState, finalizeArchive, finalizeRestore, prepareArchive, prepareRestore, registerStory,
} from './publish.mjs';
import { projectAppendix, renumberStory, scaffoldStory } from './story-doc.mjs';
import {
  ensureMermaid, readingWork, svgFigureIds, switchView, VIEW_MODES, writeLauncher,
} from './figures.mjs';
import { cmdCheck, storyCheck } from './story-check.mjs';
import {
  recordOwnedAfter, updateClose, UpdateError, updateFeedback, updateInputs, updatePrepare, updateRestore, updateStatus,
} from './update.mjs';
import { afterCommand, recordUsage } from './usage.mjs';
import { loadNative } from '../../../../hooks/shared/framework-access.mjs';
import { prepareCuRequirement, verifyDispatchUxAndImages } from '../../../../hooks/shared/knowledge-task.mjs';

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
  next: '用法: story-cli next --feature <编号> [--project-root <根>] [--json]\n首次建骨架与 state.json；/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。只就影响业务结果的歧义或缺少的实际许可向有权人提问。',
  import: '用法: story-cli import --feature <编号> [--scope <json>] [--meeting-corrections [--meeting <路径>]] [--retire <key>] [--preview <p>] [--json]',
  decide: '用法: story-cli decide --feature <编号> --input <json> [--project-root <根>] [--json]\n核验问号与基线摘要后原子写入 state.json。',
  project: '用法: story-cli project --feature <编号> [--project-root <根>] [--json]\n初始化或幂等同步十章 AR/story.md、正式图 .mmd 源、附录机器区与全篇编号。',
  check: '用法: story-cli check --feature <编号> [--draft|--deliver] [--project-root <根>] [--json]',
  view: '用法: story-cli view --feature <编号> [--status|--mode mermaid|svg|prepare|toggle] [--id <fid>] [--project-root <根>] [--json]',
  review: [
    '用法: story-cli review --feature <编号> [--target blueprint|story] (--prepare|--receive|--check|--admit|--feedback <j>)',
    '  蓝图质询(S3): --prepare [--blueprint <id>] [--candidate <p>] [--before <p>] [--changed <csv>] [--full] [--new] [--provider <id>]',
    '                 (显式替代失效轮: --target blueprint --prepare --new --task <p> --completion <j> --reason <说明>)',
    '               | --receive --task <p> --completion <j> --receipt <j> --provider <id> | --admit',
    '  Story/图审(S4): --prepare --reader task|unavailable [--figure <fid>] [--new] [--mode continue|replace] [--creator <id>] [--reason <说明>]',
    '               | --receive --task <p> --completion <j> --receipt <j> [--executor <id>|--provider <id>] | --check',
  ].join('\n'),
  publish: '用法: story-cli publish --feature <编号> (--register|--archive|--restore) [--prepare] [--with-design-reference] [--archive-id <id>] [--token <t>] [--json]',
  update: '用法: story-cli update --feature <编号> (--inputs|--prepare|--status|--close|--restore|--feedback) [--result materials|documents] [--json]',
  dispatch: '用法: story-cli dispatch --feature <cuFID> [--phase spec|plan|coding|review|ut|testing] [--ux <p1,p2>] [--story-feature <id>] [--requirement-file <f>|--requirement <text>] [--completion-target feature|request] [--requested-phases <p1,p2>] [--requested-results <r> (可重复)] [--impact-behavior-change true|false --impact-reason <text> --impact-basis <p> (可重复)] [--adapter <id> ...] [--prepare-only] [--project-root <根>] [--json]\n/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。',
};

const REPEATABLE_ARGS = new Set(['--requested-results', '--impact-basis']);
const quoteToken = (v) => {
  const s = String(v ?? '');
  return /^[A-Za-z0-9_./:@+-]+$/.test(s) ? s : JSON.stringify(s);
};

function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map(), multiValues = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith('--')) {
        values.set(a, next);
        if (REPEATABLE_ARGS.has(a)) {
          const arr = multiValues.get(a) ?? [];
          arr.push(next);
          multiValues.set(a, arr);
        }
        i += 1;
      } else flags.add(a);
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
      `[story review --prepare] round=${res.round_id ?? '?'} reused=${Boolean(res.reused)}${res.received_blocked ? ' received_blocked=true' : ''} pending_action=${res.pending_action ?? 'unknown'}`,
      `  task: ${res.task}`,
      `  reply: ${res.reply} (report_path=${res.report_path ?? 'reply.md'})`,
      `  provider: ${res.provider ?? '<本轮独立提供者>'}`,
      ...(res.dispatch_prompt ? [`  dispatch_prompt: ${res.dispatch_prompt}`] : []),
      ...(res.receive_command ? [`  receive_command: ${res.receive_command}`] : []),
      ...(res.replace_command ? [`  replace_command: ${res.replace_command}`] : []),
      ...(res.admit_command ? [`  admit_command: ${res.admit_command}`] : []),
      ...(res.invocation_check_guidance ? [`  guidance: ${res.invocation_check_guidance}`] : []),
      ...(Array.isArray(res.warnings) ? res.warnings.map(w => `  warning: ${w}`) : []),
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
      _s2Cache: {},
      getPublishState: (p, st) => derivePublishState(p, st),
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
        const invData = statusOpts._s2Cache?.invData;
        if (invData && Array.isArray(invData.missing)) {
          prepareMaterialGate(projectRoot, feature, {
            missing: invData.missing,
            why: invData.why ?? '',
            preloaded: statusOpts._s2Cache,
          });
          statusOpts._bpCache = {};
          statusOpts._s2Cache = {};
          res = driveNext(projectRoot, feature, statusOpts);
        }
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
      // 写前即分流：在任何落盘（scaffoldStory / switchView / projectAppendix / renumberStory / writeLauncher）之前核本单采用来源
      const ds = designSource(ctx);
      const adoptedPre = resolveAdoptedMaterials(projectRoot, feature, { designRead: ds?.read ?? null });
      if (adoptedPre.adopted_gaps?.length) {
        const details = adoptedPre.adopted_gaps.map(g => `[${g.kind}|return_to=${g.return_to || 'story'}] ${g.reason}`).join('\n  ');
        throw new GateError(`必要采用来源存在缺口（已阻断，保留原字节零写入）：\n  ${details}`);
      }
      const storyBeforeBuf = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath) : null;
      const storyBeforeSha = storyBeforeBuf ? sha256Hex(storyBeforeBuf) : null;
      const mirrorWrites = [];
      let projectRes = null;
      const exitCode = await runWithView(paths.featureRoot, () => {
        const sc = scaffoldStory(ctx);
        const figures = switchView(ctx.featureRoot, 'prepare');
        if (figures.problems.length) throw new GateError(`正式图建源没有成立：\n  ${figures.problems.join('\n  ')}`);
        for (const w of figures.writes ?? []) if (w.rel !== 'AR/story.md') mirrorWrites.push(w);
        const story = readText(ctx.storyPath);
        const proj = projectAppendix(ctx, story);
        const renumbered = renumberStory(proj.text, ctx.contract.chapters ?? [], ctx.contract.heading_counters ?? []);
        if (renumbered !== story) fs.writeFileSync(ctx.storyPath, renumbered, 'utf8');
        const launcher = writeLauncher(ctx.featureRoot, ctx.contract.local_reading_entry);
        const count = figures.counts.mermaid + figures.counts.svg;
        const authoringInputs = summarizeAuthoringInputs(paths, readJsonSafe(paths.statePath), ds?.blueprint ?? null, ds?.read ?? null);
        projectRes = { sc, proj, count, authoringInputs, launcher };
        return 0;
      });
      // §13.2：临时视图切换不算作者改稿；仅在 runWithView finally 还原后按最终持久字节登记真实写点
      const storyAfterBuf = fs.existsSync(paths.storyPath) ? fs.readFileSync(paths.storyPath) : null;
      const storyAfterSha = storyAfterBuf ? sha256Hex(storyAfterBuf) : null;
      const ownedWrites = [...mirrorWrites];
      if (storyAfterSha !== storyBeforeSha) {
        ownedWrites.push({ rel: 'AR/story.md', beforeSha: storyBeforeSha, afterBytes: storyAfterBuf });
      }
      if (ownedWrites.length) recordOwnedAfter(projectRoot, feature, ownedWrites);
      const { sc, proj, count, authoringInputs, launcher } = projectRes;
      emit({ ok: true, feature: paths.feature, created: sc.created, zones: proj.zones, figures: count, authoring_inputs: authoringInputs, ...(launcher ? { note: launcher } : {}) }, jsonMode,
        `[story project] ${sc.created ? '已建十章骨架并' : ''}按真源投影 ${proj.zones} 节（正式图 ${count} 张，编号已对齐）\n`
        + authoringInputs.cardLines.map(ln => `  - ${ln}\n`).join(''));
      return exitCode;
    }
    if (cmd === 'check') {
      if (flags.has('--deliver') && !flags.has('--draft')) {
        const res = checkDeliverV1(projectRoot, feature);
        const svgActive = svgFigureIds(paths.featureRoot).length > 0;
        const okMsg = `[story check] ${res.feature} 当前 Story 交付资格通过（登记有效${svgActive ? '，当前处于 SVG 阅读视图' : ''}）；下一步请按 \`story-cli next --feature ${res.feature}\` 核当前持有者与后续动作。\n`;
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
        const elig = inspectFigureViewEligibility(projectRoot, feature);
        const work = readingWork(paths.featureRoot, undefined, { extraFigureIds: new Set(elig.enhance_figures ?? []) });
        const items = work.items.map((it) => {
          if (!it.display_ready) return it;
          if (!elig.available) {
            return {
              ...it,
              state: 'review_unconfirmed',
              reason: `本地 SVG 资产可显示，但当前正文或蓝图依据尚不可确认本稿审查资格（${elig.reason}）`,
            };
          }
          const figSt = elig.figures[it.id] ?? {
            state: 'no-request',
            reason: `图 ${it.id} 已有增强 SVG，尚未派单独立复核：请执行 \`story-cli review --prepare --figure ${it.id} --creator <制作者或会话引用>\``,
          };
          return {
            ...it,
            state: figSt.state,
            reason: figSt.reason,
            ...(figSt.visual_verification ? { visual_verification: figSt.visual_verification } : {}),
            ...(figSt.report_present !== undefined ? { report_present: figSt.report_present } : {}),
            ...(figSt.report_receivable !== undefined ? { report_receivable: figSt.report_receivable } : {}),
            ...(figSt.report_status ? { report_status: figSt.report_status } : {}),
            ...(figSt.receive_command ? { receive_command: figSt.receive_command } : {}),
          };
        });
        const complete = !work.problems.length && items.every(i => i.state === 'ready');
        const rows = [...work.problems, ...items.filter(i => i.state !== 'ready').map(i => `${i.id}：${i.reason}`)];
        const merged = {
          ...work,
          items,
          complete,
          next: complete ? null : `做完已开始的同图增强：${rows.join('；')}——按 \`reference/svg.md\` 依同 ID 的 .mmd 补齐并经 \`story-cli review --prepare/--receive --figure <ID> --creator <制作者或会话引用>\` 通过后 \`view --mode svg\``,
          story_review_status: elig.story_review_status,
          review_eligible: Boolean(elig.available && elig.deliverable),
          ...(elig.available ? {} : { review_unconfirmed_reason: elig.reason }),
        };
        emit({ ok: true, feature: paths.feature, ...merged, basis_digest: sha256Hex(canonicalJson({ feature: paths.feature, state: loaded.state ?? null })) }, jsonMode || flags.has('--status'),
          `${JSON.stringify(merged, null, 2)}\n`);
        return 0;
      }
      const figureEligibility = (mode === 'svg' || mode === 'toggle')
        ? (() => {
          const elig = inspectFigureViewEligibility(projectRoot, feature);
          return (fid) => {
            if (!elig.available) {
              return { state: 'review_unconfirmed', reason: `当前正文或蓝图依据尚不可确认本稿审查资格（${elig.reason}）` };
            }
            const figSt = elig.figures[fid];
            if (!figSt) return { state: 'no-request', reason: `图 ${fid} 尚未派单独立复核：请执行 \`story-cli review --prepare --figure ${fid} --creator <制作者或会话引用>\`` };
            return figSt.state === 'ready' ? null : figSt;
          };
        })()
        : null;
      const r = switchView(paths.featureRoot, mode, { id, figureEligibility });
      if (r.problems.length) throw new GateError(`view --mode ${mode} 没有写任何东西：\n  ${r.problems.join('\n  ')}`);
      const persistentWrites = mode === 'prepare'
        ? (r.writes ?? [])
        : (r.writes ?? []).filter(w => w.rel !== 'AR/story.md');
      if (persistentWrites.length) recordOwnedAfter(projectRoot, feature, persistentWrites);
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
        const taskRelNorm = (path.isAbsolute(taskPath) ? path.relative(projectRoot, taskPath) : String(taskPath)).replace(/\\/g, '/').replace(/^\.\//, '');
        const registeredRound = [...(stNow?.reviews ?? [])].reverse().find(r => r?.task === taskRelNorm) ?? null;
        if (registeredRound) {
          const isRegisteredBp = registeredRound.kind === 'blueprint_questioning';
          const isRegisteredStory = registeredRound.kind === 'story_review' || registeredRound.kind === 'figure_review';
          if (targetArg === 'story' && isRegisteredBp) {
            throw new GateError(`--target story 与已登记任务 ${taskRelNorm} 的类型（blueprint_questioning）冲突`);
          }
          if (targetArg === 'blueprint' && isRegisteredStory) {
            throw new GateError(`--target blueprint 与已登记任务 ${taskRelNorm} 的类型（${registeredRound.kind}）冲突`);
          }
        }
        const matchedStory = registeredRound
          ? (registeredRound.kind === 'story_review' || registeredRound.kind === 'figure_review')
          : (targetArg === 'story' || (targetArg !== 'blueprint' && !forceBlueprint && forceStory));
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
        if (values.has('--reply') || flags.has('--reply')) {
          throw new GateError('publish --archive 不再支持 --reply 旁路解锁覆盖：请按 state.pending_question 通过 story-cli decide --input <json> 正式落答后再重入');
        }
        const prep = prepareArchive(projectRoot, feature, { withDesignReference: flags.has('--with-design-reference') });
        if (!prep.publishable || flags.has('--prepare')) {
          emit({ ok: Boolean(prep.publishable), feature, step: 'prepare', publish: prep }, jsonMode);
          return prep.publishable ? 0 : 1;
        }
        const tok = fetchAdapterToken(paths, values.get('--token')), arch = runStep(process.execPath, [storyJs, 'archive', feature, tok, '--project-root', projectRoot], projectRoot);
        let done = null;
        try { done = finalizeArchive(projectRoot, feature, { prepared: prep }); } catch (e) { done = { ok: false, error: e.message }; }
        const adapterOk = arch.status === 0 && Boolean(arch.data?.success) && Boolean(arch.data?.verified);
        if (!adapterOk || !done?.ok) {
          emit({
            ok: false, feature, step: adapterOk ? 'finalize' : 'archive',
            publish: prep, archive: arch.data ?? (arch.stderr || arch.stdout).trim(), finalized: done,
          }, jsonMode);
          return !adapterOk ? (arch.status || 1) : 1;
        }
        emit({ ok: true, feature, publish: prep, archive: arch.data, finalized: done }, jsonMode);
        return 0;
      }
      if (flags.has('--restore')) {
        if (values.has('--reply') || flags.has('--reply')) {
          throw new GateError('publish --restore 不再支持 --reply 旁路解锁覆盖：请按 state.pending_question 通过 story-cli decide --input <json> 正式落答后再重入');
        }
        const prep = prepareRestore(projectRoot, feature, { archiveId: values.get('--archive-id') || null });
        if (!prep.restorable || flags.has('--prepare')) {
          emit({ ok: Boolean(prep.restorable), feature, step: 'prepare', prepare: prep }, jsonMode);
          return prep.restorable ? 0 : 1;
        }
        const tok = fetchAdapterToken(paths, values.get('--token')), rest = runStep(process.execPath, [storyJs, 'restore', feature, tok, '--project-root', projectRoot], projectRoot);
        let done = null;
        try { done = finalizeRestore(projectRoot, feature, { prepared: prep }); } catch (e) { done = { ok: false, error: e.message }; }
        const adapterOk = rest.status === 0 && Boolean(rest.data?.success) && Boolean(rest.data?.verified);
        if (!adapterOk || !done?.ok) {
          emit({
            ok: false, feature, step: adapterOk ? 'finalize' : 'restore',
            prepare: prep, restore: rest.data ?? (rest.stderr || rest.stdout).trim(), finalized: done,
          }, jsonMode);
          return !adapterOk ? (rest.status || 1) : 1;
        }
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
          ok: true, feature, phase: explicitPhase || null, kind: featKind?.kind ?? 'feature',
          scope: null, scope_owner: null, prepared: false, route: 'plain_feature',
          cu_requirement: null, files: [], partCount: 0,
          next_public_command: `npx ts-node --transpile-only --project framework/harness/tsconfig.json framework/harness/scripts/goal-mode-entry.ts --project-root . --feature ${feature} --prepare-scope`,
          note: '普通非 CU Feature 不经 CU 制备或预填阶段，直接沿原生入口与当前请求继续',
        }, jsonMode);
        return 0;
      }
      const explicitStoryFeature = values.get('--story-feature') || null;
      const reqFileArg = values.get('--requirement-file') || null;
      const reqTextArg = values.get('--requirement') || null;
      if (reqFileArg && reqTextArg) {
        emit(failResult(feature, 'requirement_input_conflict', '--requirement-file 与 --requirement 互斥，不能同时传入', '保留其中一种需求来源后重跑 dispatch'), true);
        return 1;
      }
      const inferStoryFromReqFile = (reqRel) => {
        if (!reqRel) return null;
        const abs = path.isAbsolute(reqRel) ? reqRel : path.resolve(projectRoot, reqRel);
        if (path.basename(abs) !== 'story.md' || path.basename(path.dirname(abs)) !== 'AR') return null;
        const featRoot = path.dirname(path.dirname(abs));
        const featsBase = path.resolve(projectRoot, 'doc', 'features');
        const relFeat = path.relative(featsBase, featRoot).replace(/\\/g, '/');
        return relFeat && !relFeat.startsWith('..') && !path.isAbsolute(relFeat) ? relFeat : null;
      };
      const reqFileStoryFeature = inferStoryFromReqFile(reqFileArg);
      const mustVerifyStoryFeature = explicitStoryFeature || reqFileStoryFeature;
      const storyFeatureArg = mustVerifyStoryFeature || (!reqFileArg && !reqTextArg ? (featKind?.blueprintId || null) : null);
      if (mustVerifyStoryFeature) {
        const parentPaths = resolveProjectPaths(projectRoot, mustVerifyStoryFeature);
        const parentLoaded = loadStateForFeature(parentPaths);
        if (!parentLoaded.ok || !parentLoaded.exists || !parentLoaded.state?.story?.registered_at) {
          const reason = !parentLoaded.ok
            ? (parentLoaded.error?.observed || `父 Story ${mustVerifyStoryFeature} 状态不可读`)
            : !parentLoaded.exists
              ? `未找到父 Story 状态 ${mustVerifyStoryFeature}/AR/story-src/state.json`
              : `父 Story ${mustVerifyStoryFeature} 尚未完成正式登记`;
          emit(failResult(feature, 'story_not_registered', reason, `先在 ${mustVerifyStoryFeature} 完成成文审查与 publish --register 后再 dispatch`), true);
          return 1;
        }
        const deliv = checkDeliverV1(projectRoot, mustVerifyStoryFeature);
        if (!deliv.deliverable || !deliv.registration_current) {
          emit(failResult(feature, 'story_not_registered', `父 Story ${mustVerifyStoryFeature} 当前登记已失鲜或不可交付：${(deliv.problems ?? []).join('；')}`, `先在 ${mustVerifyStoryFeature} 完成复核并 publish --register 后再 dispatch`), true);
          return 1;
        }
      }

      const reqPhasesArg = values.get('--requested-phases')
        ? values.get('--requested-phases').split(',').map(s => s.trim()).filter(Boolean)
        : null;
      const reqResList = (multiValues.get('--requested-results') ?? []).map(s => String(s)).filter(s => s.length > 0);
      const impactChange = values.get('--impact-behavior-change') ?? null;
      const impactReason = values.get('--impact-reason') ?? null;
      const impactBasisList = (multiValues.get('--impact-basis') ?? []).map(s => String(s)).filter(s => s.length > 0);
      const hasAnyImpact = Boolean(impactChange !== null || impactReason !== null || impactBasisList.length > 0);
      if (hasAnyImpact) {
        if (!['true', 'false'].includes(String(impactChange)) || !String(impactReason ?? '').trim() || !impactBasisList.length) {
          emit(failResult(feature, 'impact_args_incomplete', '--impact-behavior-change (true|false)、--impact-reason 与至少一个 --impact-basis 必须齐备或全省', '补齐三项影响判断参数或全部省略后重跑 dispatch'), true);
          return 1;
        }
      }

      const explicitCompTarget = values.get('--completion-target') || null;
      const parentId = storyFeatureArg || featKind.blueprintId;
      const routingSentence = '/story init 发起本单开发。登记后按真实依赖继续施工、验证与收尾。已有请求或运行时，先取当前持有者的下一动作。影响业务结果的歧义或缺少实际许可时，向有权人澄清。';
      const decisionGuidance = '先从本单目的和验收确定这次实际工作与应交结果。点名的稿件逐件传入，用户可见影响按真实依据提交。已有运行先续原任务。';

      // Check parent run, CU readiness, ownership, and candidate BEFORE any disk write!
      const candidateCheck = {
        ...(reqFileArg ? { expectedRequirementPath: reqFileArg } : {}),
        ...(reqTextArg ? { requirement: reqTextArg } : {}),
        ...(reqPhasesArg?.length ? { expectedPhases: reqPhasesArg } : {}),
        ...(reqResList.length ? { expectedResults: reqResList } : {}),
        ...(explicitCompTarget ? { completionTarget: explicitCompTarget } : {}),
        ...(hasAnyImpact ? { impactBehaviorChange: String(impactChange) === 'true', impactBasis: impactBasisList } : {}),
      };
      const target = inspectCuDeliveryTarget(projectRoot, parentId, feature, {
        explicitPhase,
        candidateCheck,
        ...(reqFileArg ? { requirementFile: reqFileArg } : {}),
        ...(reqTextArg ? { requirement: reqTextArg } : {}),
        noCache: true,
      });

      if (target.parent_run_active) {
        const isMismatch = Boolean(target.requirement_mismatch);
        emit({
          ok: !isMismatch && Boolean(target.next_public_command),
          ...(isMismatch ? { blocked: true, owner: 'initial_design_run', requirement_mismatch: true, mismatch_reasons: target.mismatch_reasons ?? [], missing: [target.reason] } : {}),
          feature, kind: 'cu', prepared: false, prepare_only: prepareOnly,
          scope: 'frozen', scope_owner: 'initial_design_run', run_id: target.run_id,
          parent_run: { feature: target.parent_run.feature, run_id: target.parent_run.run_id, adapter: target.parent_run.adapter },
          routing: routingSentence,
          next_public_command: isMismatch ? null : target.next_public_command,
          status_command: target.status_command,
          reason: target.reason,
        }, jsonMode);
        return (!isMismatch && target.next_public_command) ? 0 : 1;
      }

      if (!target.ok || !target.entry || target.entry.state === 'blocked') {
        const missing = [target.entry?.reason || target.reason || '当前 CU 受阻，无法进入施工'];
        emit({
          ok: false, feature, kind: 'cu', prepared: false, prepare_only: prepareOnly,
          blocked: true, owner: target.entry?.owner || target.owner || 'design',
          ...(target.entry?.explicit_change_mismatch ? { explicit_change_mismatch: true, mismatch_reasons: target.entry.mismatch_reasons } : {}),
          ...(target.entry?.owner_request_unverifiable ? { owner_request_unverifiable: true } : {}),
          ...(target.entry?.status_command ? { status_command: target.entry.status_command } : {}),
          ...(target.entry?.navigation_command ? { navigation_command: target.entry.navigation_command } : {}),
          ...(target.entry?.openable_artifacts?.length ? { openable_artifacts: target.entry.openable_artifacts } : {}),
          ...(target.entry?.deficits?.length ? { deficits: target.entry.deficits } : {}),
          ...(target.entry?.phase_closures ? { phase_closures: target.entry.phase_closures } : {}),
          ...(target.entry?.pending_receipt_projections?.length ? { pending_receipt_projections: target.entry.pending_receipt_projections } : {}),
          missing, routing: routingSentence, next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const entry = target.entry;
      const uxRaw = values.has('--ux') ? values.get('--ux') : undefined;
      const uxListArg = uxRaw !== undefined ? uxRaw.split(',').map(s => s.trim()).filter(Boolean) : undefined;
      const adoptParent = mustVerifyStoryFeature || parentId || null;
      const runUnifiedUxCheck = (reqFileForCheck, reqTextForCheck) => verifyDispatchUxAndImages(projectRoot, feature, {
        requirementFile: reqFileForCheck || null,
        requirement: reqFileForCheck ? null : (reqTextForCheck || null),
        uxPaths: uxListArg,
        parentFeature: adoptParent,
      });

      // S04 §2.2: 仅在原生将重新发现附件（prepare-run / freeze-scope）或显式传入 --ux / 新需求输入时核图片；
      // 已签发复读（goal-mode-entry --next / harness-runner）与已满足结果（satisfied）无显式输入变更时沿原证据放行，不因事后旁图阻断
      const existingReqFileForCheck = reqFileArg || entry.candidate?.requirement_path || entry.resolved?.requirement_path || null;
      const isReassemblingAttachments = entry.next === 'prepare-run' || entry.next === 'freeze-scope';
      const hasExplicitInputOverride = uxListArg !== undefined || Boolean(reqFileArg) || Boolean(reqTextArg);
      const needsPreReuseUxCheck = (
        (isReassemblingAttachments && (hasExplicitInputOverride || Boolean(existingReqFileForCheck)))
        || ((entry.state === 'satisfied' || entry.next === 'goal-mode-entry --next' || entry.next === 'harness-runner') && hasExplicitInputOverride)
      );
      if (needsPreReuseUxCheck) {
        const preUx = runUnifiedUxCheck(existingReqFileForCheck, reqTextArg);
        if (!preUx.ok) {
          emit({
            ok: false, feature, phase: entry.phase || explicitPhase || null, kind: 'cu',
            prepared: false, prepare_only: prepareOnly, blocked: true,
            ux_gaps: preUx.gaps,
            missing: preUx.gaps.map(g => g.reason),
            routing: routingSentence,
            next_public_command: null,
          }, jsonMode);
          return 1;
        }
      }
      // 1) Already satisfied -> zero writes
      if (entry.state === 'satisfied') {
        emit({
          ok: true, feature, phase: entry.phase || explicitPhase || null, kind: 'cu',
          scope: entry.resolved?.scope ?? 'frozen', scope_owner: entry.scope_owner ?? entry.resolved?.scope_owner ?? null,
          run_id: entry.run_id ?? entry.resolved?.run_id ?? null,
          prepared: false, prepare_only: prepareOnly, already_satisfied: true,
          routing: routingSentence,
          ...(entry.openable_artifacts ? { openable_artifacts: entry.openable_artifacts } : {}),
          ...(entry.verified_artifacts ? { verified_artifacts: entry.verified_artifacts } : {}),
          ...(entry.phase_closures ? { phase_closures: entry.phase_closures } : {}),
          ...(entry.pending_receipt_projections?.length ? { pending_receipt_projections: entry.pending_receipt_projections } : {}),
          ...(entry.reused ? { reused_scope: entry.reused } : {}),
          next_public_command: null,
        }, jsonMode);
        return 0;
      }

      // 2) Already frozen or active run -> DO NOT rewrite bound cu-requirement.md; return exact continuation command
      if (entry.next === 'goal-mode-entry --next' || entry.next === 'harness-runner') {
        const phase = entry.phase || explicitPhase || 'plan';
        const boundReqPath = entry.resolved?.requirement_path ?? null;
        emit({
          ok: true, feature, phase, kind: 'cu',
          scope: entry.resolved?.scope ?? 'frozen',
          scope_owner: entry.scope_owner ?? entry.resolved?.scope_owner ?? null,
          run_id: entry.run_id ?? entry.resolved?.run_id ?? null,
          prepared: false, reused_binding: true, prepare_only: prepareOnly, already_satisfied: false,
          routing: routingSentence,
          requirement_path: boundReqPath,
          next_public_command: entry.next_public_command,
          ...(entry.status_command ? { status_command: entry.status_command } : {}),
          ...(entry.openable_artifacts?.length ? { openable_artifacts: entry.openable_artifacts } : {}),
          ...(entry.deficits?.length ? { deficits: entry.deficits } : {}),
          ...(entry.phase_closures ? { phase_closures: entry.phase_closures } : {}),
          ...(entry.pending_receipt_projections?.length ? { pending_receipt_projections: entry.pending_receipt_projections } : {}),
          ...(entry.reason ? { reason: entry.reason } : {}),
        }, jsonMode);
        return 0;
      }

      // 3) Matching candidate already exists (not frozen yet) -> DO NOT rewrite bound cu-requirement.md!
      if (entry.next === 'prepare-run' || entry.next === 'freeze-scope') {
        const cand = entry.candidate;
        const boundReqPath = cand?.requirement_path || reqFileArg || null;
        if (entry.next === 'freeze-scope') {
          emit({
            ok: true, feature, phase: entry.phase || explicitPhase || null, kind: 'cu',
            scope: 'not_frozen', scope_owner: 'feature', run_id: null,
            prepared: false, reused_binding: true, prepare_only: prepareOnly, already_satisfied: false,
            routing: routingSentence,
            requirement_path: boundReqPath,
            candidate: { completion_target: cand.completion_target, phase_chain: cand.phase_chain, requested_results: cand.requested_results },
            next_public_command: entry.next_public_command,
            reason: entry.reason,
          }, jsonMode);
          return 0;
        }
        // Full development candidate ready -> build `--prepare-run --run-mode attended` with real --adapter & forwarded launch-pin flags (NEVER `<adapter>`)
        const adapterArg = String(values.get('--adapter') ?? '').trim();
        if (!adapterArg) {
          emit({
            ok: true, feature, phase: entry.phase || null, kind: 'cu',
            scope: 'not_frozen', scope_owner: null, run_id: null,
            prepared: false, reused_binding: true, prepare_only: prepareOnly, already_satisfied: false,
            needs_launch_adapter: true,
            routing: routingSentence,
            requirement_path: boundReqPath,
            candidate: { completion_target: cand.completion_target, phase_chain: cand.phase_chain, requested_results: cand.requested_results },
            next_public_command: null,
            reason: '候选作用域已就绪：请由当前前台显式传入 --adapter <当前adapter> 及适用的原生启动来源参数（如 --frontend-request-file/... 或 --adapter-model/...）获取 --prepare-run 命令',
          }, jsonMode);
          return 0;
        }
        if (!boundReqPath && !reqTextArg) {
          emit(failResult(feature, 'inline_requirement_needed', '该候选作用域绑定为内联需求（无 requirement_path），生成 --prepare-run 命令须显式补传与候选一致的 --requirement "<原文>"', '补传原 --requirement "<原文>" 后重跑 dispatch'), true);
          return 1;
        }
        const pinArgv = [];
        for (const flag of LAUNCH_PIN_FLAGS) {
          const val = values.get(flag);
          if (val !== undefined && String(val).trim() !== '') pinArgv.push(flag, String(val));
        }
        const runArgv = [
          'npx', 'ts-node', '--transpile-only', '--project', 'framework/harness/tsconfig.json',
          'framework/harness/scripts/goal-mode-entry.ts',
          '--project-root', '.',
          '--prepare-run', '--run-mode', 'attended',
          '--feature', feature,
          '--adapter', adapterArg,
          ...pinArgv,
          ...(boundReqPath ? ['--requirement-file', boundReqPath] : ['--requirement', reqTextArg]),
        ];
        const nextPublicCmd = runArgv.map((tok, idx) => (idx < 6 || tok.startsWith('--') ? tok : quoteToken(tok))).join(' ');
        emit({
          ok: true, feature, phase: entry.phase || null, kind: 'cu',
          scope: 'not_frozen', scope_owner: null, run_id: null,
          prepared: false, reused_binding: true, prepare_only: prepareOnly, already_satisfied: false,
          routing: routingSentence,
          requirement_path: boundReqPath,
          candidate: { completion_target: cand.completion_target, phase_chain: cand.phase_chain, requested_results: cand.requested_results },
          next_public_argv: runArgv,
          next_public_command: nextPublicCmd,
        }, jsonMode);
        return 0;
      }

      // 4) True first preparation (ready CU with NO candidate yet) -> require explicit requested_phases & requested_results BEFORE writing anything!
      if (!reqPhasesArg?.length || !reqResList.length) {
        emit({
          ok: false, feature, kind: 'cu', prepared: false, prepare_only: prepareOnly,
          needs_decision: true,
          unit_brief: entry.unit_brief ?? null,
          guidance: decisionGuidance,
          routing: routingSentence,
          missing: [
            ...(!reqPhasesArg?.length ? ['缺少 --requested-phases（须由主会话按实际工作明确给出，不默认填充六阶段）'] : []),
            ...(!reqResList.length ? ['缺少 --requested-results（须由主会话逐项明确给出，不用阶段名代结果）'] : []),
          ],
          next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const compTarget = explicitCompTarget || 'feature';
      const phase = explicitPhase || reqPhasesArg[0];
      let cuReq = null;
      let reqBasisFile = null;
      let uxGaps = [];
      if (reqFileArg) {
        // Explicit requirement file provided -> unified adoption + native image discovery verification
        const absReq = path.isAbsolute(reqFileArg) ? reqFileArg : path.resolve(projectRoot, reqFileArg);
        if (!fs.existsSync(absReq)) {
          emit(failResult(feature, 'requirement_file_missing', `指定的需求原件不存在：${reqFileArg}`, '传入真实存在的 --requirement-file'), true);
          return 1;
        }
        reqBasisFile = path.relative(path.resolve(projectRoot), absReq).split(path.sep).join('/');
        const uxChk = runUnifiedUxCheck(reqBasisFile, null);
        uxGaps = uxChk.gaps;
        cuReq = { ok: uxChk.ok, feature, path: reqBasisFile, ux_images: uxChk.ux_expected, ux_discovered_images: uxChk.discovered, ux_gaps: uxGaps, explicit_requirement_file: true };
      } else if (reqTextArg) {
        const uxChk = runUnifiedUxCheck(null, reqTextArg);
        uxGaps = uxChk.gaps;
        cuReq = { ok: uxChk.ok, feature, path: null, ux_images: uxChk.ux_expected, ux_discovered_images: uxChk.discovered, ux_gaps: uxGaps, inline_requirement: true };
      } else {
        cuReq = prepareCuRequirement(projectRoot, feature, {
          phase,
          uxPaths: uxListArg,
          adapter: values.get('--adapter'),
          fidelity: values.get('--fidelity'),
          storyFeature: explicitStoryFeature,
          preserveExisting: flags.has('--preserve-existing'),
        });
        reqBasisFile = cuReq.path;
        uxGaps = cuReq.ux_gaps ?? [];
      }

      if (uxGaps.length) {
        emit({
          ok: false, feature, phase, kind: 'cu', prepared: Boolean(cuReq?.path && !reqFileArg),
          prepare_only: prepareOnly, blocked: true,
          ux_gaps: uxGaps,
          missing: uxGaps.map(g => g.reason),
          cu_requirement: cuReq,
          routing: routingSentence,
          next_public_command: null,
        }, jsonMode);
        return 1;
      }

      const prepArgv = [
        'npx', 'ts-node', '--transpile-only', '--project', 'framework/harness/tsconfig.json',
        'framework/harness/scripts/goal-mode-entry.ts',
        '--project-root', '.',
        '--prepare-scope',
        '--feature', feature,
        '--completion-target', compTarget,
        '--requested-phases', reqPhasesArg.join(','),
        ...reqResList.flatMap(r => ['--requested-results', r]),
        ...(hasAnyImpact ? [
          '--impact-behavior-change', String(impactChange),
          '--impact-reason', String(impactReason),
          ...impactBasisList.flatMap(b => ['--impact-basis', b]),
        ] : []),
        ...(reqBasisFile ? ['--requirement-file', reqBasisFile] : ['--requirement', reqTextArg]),
      ];
      const nextPublicCmd = prepArgv.map((tok, idx) => (idx < 6 || tok.startsWith('--') || tok === reqPhasesArg.join(',') ? tok : quoteToken(tok))).join(' ');

      emit({
        ok: true, feature, phase, kind: 'cu',
        scope: 'not_frozen', scope_owner: null, run_id: null,
        prepared: true, prepare_only: prepareOnly, already_satisfied: false,
        routing: routingSentence,
        cu_requirement: cuReq,
        next_public_argv: prepArgv,
        next_public_command: nextPublicCmd,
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
