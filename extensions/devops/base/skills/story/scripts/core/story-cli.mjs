#!/usr/bin/env node
/**
 * Story Extension 单一 Node ESM 命令行前台（`story-cli`）。
 *
 * 机器 JSON 模式（`--json`）下 stdout 只输出一个 JSON 对象，诊断日志进 stderr；
 * 合法等待、合法不适用与终点返回 0；参数、来源、旧 2.x 状态、回件或校验失败返回 1。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import {
  atomicWriteJson, canonicalJson, driveNext, failResult, loadStateForFeature, readStatus, resolveProjectPaths, sha256Hex,
} from './next-driver.mjs';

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
  '  review  --prepare|--receive             派审任务与接收独立报告回件',
  '  publish --register|--archive|--restore  正式登记、远端归档与覆盖恢复',
  '  update  --prepare|--close|--restore     受控更新轮次管理',
  '运行 `<命令> --help` 查看单条命令参数。',
].join('\n');

const HELP_BY_CMD = {
  status: '用法: story-cli status --feature <编号> [--project-root <根>] [--json]\n只读查询当前阶段、来源与等待状态；零写盘、不加载 ts-node。',
  next: '用法: story-cli next --feature <编号> [--project-root <根>] [--json]\n首次建骨架与 state.json，并输出当前门的单张五槽短卡。',
  import: '用法: story-cli import --feature <编号> [--project-root <根>] [--json]\n导入 inbox/ 与系统取材批次至 AR/story-src/materials.json。',
  decide: '用法: story-cli decide --feature <编号> --input <json> [--project-root <根>] [--json]\n核验问号与基线摘要后原子写入 state.json。',
  project: '用法: story-cli project --feature <编号> [--project-root <根>] [--json]\n从已准入蓝图派生确定性附录投影。',
  check: '用法: story-cli check --feature <编号> [--deliver|--draft] [--project-root <根>] [--json]\n检查正文、引用与交付资格（只读）。',
  view: '用法: story-cli view --feature <编号> [--status|--mode mermaid|svg] [--project-root <根>] [--json]\n查询图视图状态或切换显示模式。',
  review: '用法: story-cli review --feature <编号> (--prepare --reader task|unavailable [--reason <事实>] | --receive --task <path> --completion <json> --receipt <json>)',
  publish: '用法: story-cli publish --feature <编号> (--register|--archive|--restore) [--project-root <根>] [--json]',
  update: '用法: story-cli update --feature <编号> (--prepare|--close|--restore) [--project-root <根>] [--json]',
};

function parseArgs(argv) {
  const positionals = [];
  const flags = new Set();
  const values = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith('--')) {
        values.set(a, next);
        i += 1;
      } else {
        flags.add(a);
      }
    } else if (a === '-h') {
      flags.add('--help');
    } else {
      positionals.push(a);
    }
  }
  return { cmd: positionals[0] || null, flags, values };
}

function emit(payload, jsonMode, textFallback = null) {
  if (jsonMode || !textFallback) {
    process.stdout.write(`${JSON.stringify(payload)}\n`);
  } else {
    process.stdout.write(textFallback);
  }
}

function readJsonInput(rawOrPath, projectRoot) {
  const s = String(rawOrPath ?? '').trim();
  if (!s) throw new Error('缺少 JSON 参数或文件路径');
  if (s.startsWith('{') || s.startsWith('[')) return JSON.parse(s);
  const abs = path.isAbsolute(s) ? s : path.resolve(projectRoot, s);
  return JSON.parse(fs.readFileSync(abs, 'utf8'));
}

function main() {
  const { cmd, flags, values } = parseArgs(process.argv.slice(2));
  const jsonMode = flags.has('--json');
  const projectRoot = path.resolve(values.get('--project-root') || '.');
  const feature = values.get('--feature') || '';

  if (!cmd || (flags.has('--help') && !COMMANDS.includes(cmd))) {
    process.stdout.write(`${HELP_GENERAL}\n`);
    return 0;
  }
  if (!COMMANDS.includes(cmd)) {
    emit(failResult('story-cli', 'unknown_command', cmd, `使用 ${COMMANDS.join(' / ')} 之一`), true);
    return 1;
  }
  if (flags.has('--help')) {
    process.stdout.write(`${HELP_BY_CMD[cmd]}\n`);
    return 0;
  }
  if (!feature) {
    emit(failResult('story-cli', 'missing_feature', '缺少 --feature <编号>', '传入 --feature <编号>'), true);
    return 1;
  }

  if (cmd === 'status') {
    const res = readStatus(projectRoot, feature);
    emit(res, jsonMode, res.ok ? `${res.feature}: stage=${res.stage} outcome=${res.outcome} next=${res.next}\n` : null);
    return res.ok ? 0 : 1;
  }

  if (cmd === 'next') {
    const res = driveNext(projectRoot, feature);
    emit(res, jsonMode, res.ok ? res.card : null);
    return res.ok ? 0 : 1;
  }

  if (cmd === 'check' && flags.has('--deliver')) {
    const paths = resolveProjectPaths(projectRoot, feature);
    const loaded = loadStateForFeature(paths);
    if (!loaded.ok) { emit(loaded, true); return 1; }
    const registered = Boolean(loaded.state?.story?.registered_at && loaded.state?.story?.story_sha256);
    const problems = registered ? [] : ['尚未登记当前正式 Story（AR/story-src/state.json 缺有效 story 登记）'];
    emit({ ok: true, feature: paths.feature, deliverable: problems.length === 0, problems }, true);
    return 0;
  }

  if (cmd === 'view' && flags.has('--status')) {
    const paths = resolveProjectPaths(projectRoot, feature);
    const loaded = loadStateForFeature(paths);
    if (!loaded.ok) { emit(loaded, true); return 1; }
    emit({
      ok: true, feature: paths.feature, applicable: false, complete: false,
      items: [], problems: [], next: fs.existsSync(paths.storyPath) ? 'next' : 'wait_story',
      basis_digest: sha256Hex(canonicalJson({ feature: paths.feature, state: loaded.state ?? null })),
    }, true);
    return 0;
  }

  // 验证 atomicWriteJson 可达性（S02 将接入完整 import / decide / review 写盘逻辑）
  if (cmd === 'decide' && values.get('--input')) {
    try { readJsonInput(values.get('--input'), projectRoot); } catch (e) {
      emit(failResult(values.get('--input'), 'invalid_decide_input', String(e?.message ?? e), '提供合法 JSON 回答文件'), true);
      return 1;
    }
  }

  void atomicWriteJson;
  emit(failResult('story-cli', 'command_not_wired_yet', `${cmd} 将在对应实施步接入`, '运行 status 或 next'), true);
  return 1;
}

process.exitCode = main();
