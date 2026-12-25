#!/usr/bin/env node
/** 列出企业与项目两处知识：各自的状态、问题、启用原件及适用条件。只读。 */
import * as fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { KNOWLEDGE_SOURCES, knowledgeManifestPath, knowledgeSource, parseKnowledgeManifest, projectKnowledgeRemains } from './knowledge.mjs';
import { enterpriseOf, extensionRoot, LEFTOVER_ENTERPRISE, relDisplay } from './paths.mjs';

/** 清单不在：正常没有返回 null，本该有而没有返回原因。 */
function missingManifest(projectRoot, source) {
  if (source === 'enterprise') return '已安装的完整包缺少企业知识清单，请恢复包内文件';
  const { files, tracked } = projectKnowledgeRemains(projectRoot);
  if (!files.length && !tracked) return null;
  const why = [...(tracked ? ['版本库仍跟踪它'] : []), ...(files.length ? [`目录里还有 ${files.join('、')}`] : [])].join('，');
  return `项目知识清单采用过，现在丢了（${why}）。请从版本库恢复，没有提交过就用 /story adapt 重新登记`;
}

export function listKnowledge(projectRoot) {
  const root = extensionRoot(projectRoot);
  const result = { sources: [], enabled: [], disabled: [] };
  for (const source of Object.keys(KNOWLEDGE_SOURCES)) {
    const file = knowledgeManifestPath(projectRoot, source);
    const row = { source, manifest_path: relDisplay(projectRoot, file), state: 'ok', issues: [] };
    result.sources.push(row);
    const report = (at, error) => {
      const environment = error?.category === 'environment';
      row.issues.push({
        path: at,
        code: environment ? 'yaml_parser_unavailable' : error?.category === 'syntax' ? 'yaml_syntax_error' : 'knowledge_unavailable',
        owner: environment ? 'environment' : source,
        message: error.message,
      });
    };
    let entries;
    try {
      // 有没有企业层只看插件清单。基础包旁边残留的旧 adapters 不是本次装的，不读
      if (source === 'enterprise') {
        const { declared, leftover } = enterpriseOf(projectRoot);
        if (!declared) { Object.assign(row, { state: 'absent' }, leftover && { note: LEFTOVER_ENTERPRISE }); continue; }
      }
      if (!fs.existsSync(file)) {
        const lost = missingManifest(projectRoot, source);
        if (lost === null) { row.state = 'absent'; continue; }
        throw new Error(lost);
      }
      const issues = [];
      ({ entries } = parseKnowledgeManifest(projectRoot, source, issues));
      row.issues.push(...issues.map(i => ({ ...i, owner: source })));
    } catch (error) {
      row.state = 'invalid';
      report(row.manifest_path, error);
      continue;
    }
    if (!entries.length && !row.issues.length) {
      const waiting = source === 'project' ? projectKnowledgeRemains(projectRoot).files : [];
      row.state = waiting.length ? 'invalid' : 'empty';
      for (const p of waiting) report(relDisplay(projectRoot, path.join(path.dirname(file), p)), new Error('原件还没有登记进项目知识清单'));
      continue;
    }
    for (const entry of entries) {
      const ref = { source, id: `${source}:${entry.path}`, path: relDisplay(projectRoot, path.join(root, entry.file)) };
      if (!entry.enabled) { result.disabled.push(ref); continue; }
      try {
        const { kind, form, appliesWhen } = knowledgeSource(root, entry.file, projectRoot);
        result.enabled.push({ ...ref, kind, form, applies_when: appliesWhen });
      } catch (error) { report(ref.path, error); }
    }
    if (row.issues.length) row.state = 'partial';
  }
  return result;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  if (args.length && (args.length !== 2 || args[0] !== '--project-root')) {
    console.error('用法：knowledge-task.mjs [--project-root <工程根>]');
    process.exit(2);
  }
  const result = listKnowledge(path.resolve(args[1] ?? '.'));
  console.log(JSON.stringify(result));
  // 知识有缺只由 state 表达。读不了 YAML 时什么都没查到，才算命令失败
  if (result.sources.some(s => s.issues.some(i => i.owner === 'environment'))) process.exitCode = 1;
}
