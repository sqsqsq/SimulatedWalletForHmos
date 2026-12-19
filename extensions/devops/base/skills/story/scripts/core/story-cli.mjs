#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { resolveProjectPaths, relDisplay } from '../../../../hooks/shared/paths.mjs';
import { readBlueprint } from '../../../../hooks/shared/framework-access.mjs';
import { MaterialError, resolveAdoptedMaterials, acquire, importSources, previewSource, applyMeetingCorrections, retireSource, materializeScope } from './materials.mjs';
import { checkFile } from './story-check.mjs';
import { readingWork, switchView, structureSource } from './figures.mjs';
import { publicationStatus, publish, feedback } from './publish.mjs';
import { recordUsage } from './usage.mjs';
import { updateInputs, updateRecord, updatePrepare, updateFeedback, updateClose, updateRestore } from './update.mjs';

const commands = {
  init: '<编号或目录> [--source-dir <目录>] [--out <批次目录>]',
  status: '--feature <编号>（只读，含已登记会议、引用版本和缺件）',
  import: '--feature <编号> [--meeting-corrections --meeting <路径> | --preview <文件> | --scope <JSON>]',
  check: '--feature <编号> [--acceptance <JSON>]',
  view: '--feature <编号> --mode status|prepare|mermaid|svg|toggle [--id <图号>]',
  update: '--feature <编号> --update-id <本轮编号> --action inputs|prepare|status|feedback|close|restore [--request <原话>] [--data <JSON或文件>]',
  feedback: '--text <原话> 或标准输入',
  publish: '--feature <编号> --status|--archive [--sha256 <摘要>]|--restore [--archive-id <归档号>] [--cancel-conflict <版本>]',
};

function fail(rule, observed, file = '') {
  return {ok:false, error:{rule, observed, path:file}, deliverable:false, problems:[observed]};
}
function parseArgs(argv) {
  const positionals = [], flags = new Set(), values = new Map();
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith('--')) {
        values.set(a, next);
        i += 1;
      } else flags.add(a);
    } else if (a === '-h') flags.add('--help');
    else positionals.push(a);
  }
  return { cmd: positionals[0] || null, positionals, flags, values };
}
const emit = (payload, jsonMode, text = null) => process.stdout.write(jsonMode || !text ? `${JSON.stringify(payload)}\n` : text);
const readJsonArg = (raw, root) => {
  const s = String(raw ?? '').trim();
  if (!s) throw new Error('缺少 JSON 参数或文件路径');
  try {
    return JSON.parse(s.startsWith('{') || s.startsWith('[') ? s : fs.readFileSync(path.isAbsolute(s) ? s : path.resolve(root, s), 'utf8'));
  } catch (e) {
    throw new Error(`JSON 参数无效或文件不可读（${e?.message ?? e}）`);
  }
};

function run() {
  const {cmd,positionals,flags,values} = parseArgs(process.argv.slice(2));
  const jsonMode = flags.has('--json');
  const projectRoot = path.resolve(values.get('--project-root') || '.');
  const feature = values.get('--feature') || (cmd === 'init' ? positionals[1] : '');
  if (!cmd || flags.has('--help')) {
    for (const [name, args] of Object.entries(commands)) if (!cmd || name === cmd) console.log('story-cli ' + name + ' ' + args + ' [--project-root <根>] [--json]');
    return 0;
  }
  if (!Object.hasOwn(commands,cmd)) return fail(['next','decide','project','review','dispatch'].includes(cmd) ? 'retired_command' : 'unknown_command','不支持命令 ' + cmd + '，请按当前原生请求续办');
  if (cmd === 'import' && values.has('--preview')) return previewSource(path.resolve(projectRoot, values.get('--preview')));
  if (cmd==='feedback') return feedback(projectRoot,values.get('--text') ?? fs.readFileSync(0,'utf8'));
  if (!feature) return fail('missing_feature', '请指定 --feature 或取件目录');
  if (cmd !== 'init' && !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(feature)) return fail('invalid_feature_id','无效需求编号：' + feature);
  const paths = resolveProjectPaths(projectRoot, feature);
    if (cmd === 'init') {
      const explicitOut = values.get('--out') || null;
      const sourceDir = values.get('--source-dir') || (/[\\/]/.test(feature) || (paths.source==='local' && fs.existsSync(path.resolve(projectRoot, feature))) ? feature : null);
      const id = sourceDir === feature ? path.basename(path.resolve(projectRoot, feature)) : feature;
      if (!id || /[\\/\0]/.test(id) || ['.', '..'].includes(id)) throw new MaterialError('请输入有效编号或现有材料目录');
      const home = resolveProjectPaths(projectRoot, id).featureRoot;
      const stamp = new Date().toISOString().replace(/[:.]/g, '-');
      const destDir = explicitOut ? path.resolve(projectRoot, explicitOut) : path.join(home, 'materials', `batch-${stamp}`);
      const allowedRoots = [projectRoot];
      const res = acquire(
        {
          projectRoot,
          feature: id,
          locator: feature,
          kind: sourceDir ? 'local' : 'auto',
          ...(sourceDir ? { sourceDir } : {}),
          ...(values.get('--token') ? { token: values.get('--token') } : {}),
        },
        destDir,
        { allowedRoots },
      );
      const lines = ['[story init] ' + res.status + ' ' + (res.mode ?? '') + ' ' + (res.feature ?? id)];
      if (res.destination) lines.push('批次 ' + res.destination);
      for (const item of res.items ?? []) {
        lines.push('原件 ' + item.original_path + ' sha256=' + item.original_sha256 + (item.revision ? ' 版本 ' + item.revision : ''));
        if (item.readable_path) lines.push('可读稿 ' + item.readable_path + ' sha256=' + item.readable_sha256 + ' ' + item.status);
      }
      for (const img of res.images ?? []) lines.push('图片 ' + img.path + ' sha256=' + img.sha256);
      for (const review of res.reviews ?? []) lines.push('回流待核 ' + review.path + ' sha256=' + review.sha256);
      for (const m of res.missing ?? []) lines.push('缺项 ' + m.kind + ' ' + m.reason);
      if (res.remote_baseline) lines.push('远端基线 ' + res.remote_baseline.revision + ' sha256=' + res.remote_baseline.sha256);
      if (res.baseline_gap) lines.push(res.baseline_gap);
      if (!res.ok) lines.push(res.reason + ' ' + res.unlock_condition);
      const text = lines.join('\n') + '\n';
      emit(res, jsonMode, text);
      return res.ok ? 0 : 1;
    }

  if (fs.existsSync(paths.legacyFlowPath)) return fail('legacy_2x_flow_unsupported',
    paths.legacyFlowRel + ' 属于旧运行，请在原版本收口或另行取件', paths.legacyFlowRel);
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
    return importSources(projectRoot,feature);
  }
  if (cmd === 'status') {
    const status={ok:true,feature,source:paths.source,story:fs.existsSync(paths.storyPath)};
    if (!fs.existsSync(paths.materialsPath)) return status;
    const designRead=fs.existsSync(paths.blueprintPath) ? readBlueprint(projectRoot,feature) : null;
    const {meetings,adopted_gaps,conflictFiles}=resolveAdoptedMaterials(projectRoot,feature,{designRead});
    return {...status,meetings,adopted_gaps,conflictFiles,design_admitted:designRead?.admitted===true};
  }
  if (cmd === 'check') return checkFile(paths, values.has('--acceptance') ? readJsonArg(values.get('--acceptance'), projectRoot) : [], structureSource);
  if (cmd === 'view') {
    if (flags.has('--id') || values.get('--id')==='') return fail('invalid_figure_id','缺图号，请先查 view --mode status');
    const mode = values.get('--mode') ?? 'status';
    const result = mode === 'status' ? readingWork(paths.featureRoot) : switchView(paths.featureRoot, mode, {id:values.get('--id')});
    return {feature_dir:paths.featureRel,...result};
  }
  if (cmd === 'update') {
    const id = values.get('--update-id');
    const data = values.has('--data') ? readJsonArg(values.get('--data'),projectRoot) : {};
    switch (values.get('--action')) {
      case 'inputs': return updateInputs(paths,id,values.get('--request'),data);
      case 'prepare': case 'status': return updatePrepare(paths,updateRecord(paths,id).record);
      case 'feedback': return updateFeedback(paths,id,data);
      case 'restore': return updateRestore(paths,id);
      case 'close': {
        const result=updateClose(paths,id,data);
        if (result.status!=='closed') return result;
        try { return {...result,usage:recordUsage(paths,'story update',result)}; }
        catch (error) {
          return {...result,usage:{recorded:false,reason:error.message,action:'修复账本后用同一编号 close 只补记录，不重做业务'}};
        }
      }
    }
    return fail('invalid_update','请指定本次更新动作');
  }
  if (flags.has('--status')) return publicationStatus(paths);
  return publish(paths,flags,values);
}

try {
  const result = await run();
  if (typeof result === 'number') process.exitCode = result;
  else {
    console.log(JSON.stringify(result));
    if (result.ok === false || result.problems?.length) process.exitCode = 1;
  }
} catch (error) {
  console.log(JSON.stringify(fail('operation_failed', error.message)));
  process.exitCode = 1;
}
