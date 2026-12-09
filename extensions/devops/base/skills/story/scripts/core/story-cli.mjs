#!/usr/bin/env node
/** Story Extension 单一 Node ESM 命令行前台（`story-cli`）。 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import {
  atomicWriteJson, canonicalJson, driveNext, failResult, loadStateForFeature, readStatus, resolveProjectPaths, sha256Hex,
} from './next-driver.mjs';
import {
  captionImage, fillScopeItems, importSources, markImageUnused, markImageUsed, MaterialError, materializeScope, previewSource, retireSource,
} from './materials.mjs';
import {
  admitAndPublishBlueprint, buildFeedbackEnvelope, computeMaterialBasis, decide, GateError, prepareMaterialGate,
  prepareQuestioning, receiveQuestioning, validateOperationOutcomes,
} from './gates.mjs';
import { readBlueprint } from '../../../../hooks/shared/framework-access.mjs';

const COMMANDS = ['status', 'next', 'import', 'decide', 'project', 'check', 'view', 'review', 'publish', 'update'];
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
  '运行 `<命令> --help` 查看单条命令参数。',
].join('\n');
const HELP_BY_CMD = {
  status: '用法: story-cli status --feature <编号> [--project-root <根>] [--json]\n只读查询当前阶段、来源与等待状态；零写盘、不加载 ts-node。',
  next: '用法: story-cli next --feature <编号> [--project-root <根>] [--json]\n首次建骨架与 state.json，并输出当前门的单张五槽短卡。',
  import: '用法: story-cli import --feature <编号> [--scope <json>] [--retire <key>] [--caption-image <p>] [--preview <p>] [--json]',
  decide: '用法: story-cli decide --feature <编号> --input <json> [--project-root <根>] [--json]\n核验问号与基线摘要后原子写入 state.json。',
  project: '用法: story-cli project --feature <编号> [--project-root <根>] [--json]',
  check: '用法: story-cli check --feature <编号> [--deliver|--outcomes|--draft] [--project-root <根>] [--json]',
  view: '用法: story-cli view --feature <编号> [--status|--mode mermaid|svg] [--project-root <根>] [--json]',
  review: '用法: story-cli review --feature <编号> (--prepare | --receive --task <p> --completion <j> --receipt <j> | --admit | --feedback <j>)',
  publish: '用法: story-cli publish --feature <编号> (--register|--archive|--restore) [--project-root <根>] [--json]',
  update: '用法: story-cli update --feature <编号> (--prepare|--close|--restore) [--project-root <根>] [--json]',
};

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
  if (!s) throw new Error('缺少 JSON 参数或文件路径');
  return JSON.parse(s.startsWith('{') || s.startsWith('[') ? s : fs.readFileSync(path.isAbsolute(s) ? s : path.resolve(root, s), 'utf8'));
};
const readJsonSafe = p => { try { return fs.existsSync(p) ? JSON.parse(fs.readFileSync(p, 'utf8')) : null; } catch { return null; } };

function main() {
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
    if (cmd === 'status') {
      const res = readStatus(projectRoot, feature);
      emit(res, jsonMode, res.ok ? `${res.feature}: stage=${res.stage} outcome=${res.outcome} next=${res.next}\n` : null);
      return res.ok ? 0 : 1;
    }
    if (cmd === 'next') {
      let res = driveNext(projectRoot, feature);
      if (res.ok && res.stage === 'S2' && res.outcome === 'action' && res.next === 'decide') {
        const gaps = readJsonSafe(path.join(paths.srcDir, '.material-gaps.json'));
        prepareMaterialGate(projectRoot, feature, { missing: gaps?.missing ?? [], why: gaps?.why ?? '' });
        res = driveNext(projectRoot, feature);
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
    if (cmd === 'check' && flags.has('--outcomes')) {
      const read = readBlueprint(projectRoot, values.get('--blueprint') || feature, 'draft', feature);
      if (read.status !== 'ok') throw new GateError(`蓝图 ${feature} 不可读（${read.status}）`);
      const problems = validateOperationOutcomes(projectRoot, read.blueprint);
      emit({ ok: problems.length === 0, feature, problems }, true); return problems.length ? 1 : 0;
    }
    if (cmd === 'check' && flags.has('--deliver')) {
      const loaded = loadStateForFeature(paths);
      if (!loaded.ok) { emit(loaded, true); return 1; }
      const problems = (loaded.state?.story?.registered_at && loaded.state?.story?.story_sha256) ? [] : ['尚未登记当前正式 Story（AR/story-src/state.json 缺有效 story 登记）'];
      emit({ ok: true, feature: paths.feature, deliverable: problems.length === 0, problems }, true); return 0;
    }
    if (cmd === 'view' && flags.has('--status')) {
      const loaded = loadStateForFeature(paths);
      if (!loaded.ok) { emit(loaded, true); return 1; }
      emit({ ok: true, feature: paths.feature, applicable: false, complete: false, items: [], problems: [], next: fs.existsSync(paths.storyPath) ? 'next' : 'wait_story', basis_digest: sha256Hex(canonicalJson({ feature: paths.feature, state: loaded.state ?? null })) }, true);
      return 0;
    }
    if (cmd === 'review') {
      const bpId = values.get('--blueprint') || feature;
      if (values.get('--feedback')) { emit(buildFeedbackEnvelope(projectRoot, bpId, readJsonArg(values.get('--feedback'), projectRoot)), jsonMode); return 0; }
      if (flags.has('--admit')) { emit(admitAndPublishBlueprint(projectRoot, bpId, { candidatePath: values.get('--candidate') || null }), jsonMode); return 0; }
      if (flags.has('--prepare')) {
        emit(prepareQuestioning(projectRoot, bpId, {
          candidatePath: values.get('--candidate') || null, beforeBlueprintPath: values.get('--before') || null,
          previousReplyPath: values.get('--previous-reply') || null,
          changedDependencies: values.get('--changed') ? values.get('--changed').split(',').filter(Boolean) : [], forceFull: flags.has('--full'),
        }), jsonMode); return 0;
      }
      if (flags.has('--receive')) {
        emit(receiveQuestioning(projectRoot, bpId, {
          taskPath: values.get('--task'), completion: readJsonArg(values.get('--completion'), projectRoot),
          receipt: values.get('--receipt'), providerId: values.get('--provider') || 'independent-reviewer', previousReplyPath: values.get('--previous-reply') || null,
        }), jsonMode); return 0;
      }
    }
    void atomicWriteJson;
    emit(failResult('story-cli', 'command_not_wired_yet', `${cmd} 将在对应实施步接入`, '运行 status / next / import / decide / review'), true);
    return 1;
  } catch (err) {
    emit(failResult(feature || 'story-cli', err instanceof MaterialError ? 'material_error' : err instanceof GateError ? 'gate_error' : 'cli_error', String(err?.message ?? err), '按错误提示修正输入或先运行 story-cli next'), true);
    return 1;
  }
}

process.exitCode = main();
