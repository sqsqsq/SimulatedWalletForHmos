/**
 * 稿件解析入口：只读本次签入的正文、资源、编辑源、查看件与来源，交回引用、正式图和断开的关系。
 * 不扫目录、不启动进程，也不判定通过。
 */
import * as path from 'node:path';
import { readSignedFile } from '../shared/paths.mjs';
import { describeStory } from '../../skills/story/scripts/core/story-check.mjs';

const MAX_BYTES = 64 * 1024;
const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });

export default function describe(input = {}) {
  const { document, resources = [], editor_sources: editorSources = [], view_paths: viewPaths = [], sources = [], rule_refs: ruleRefs = [] } = input;
  if (!input.project_root || !input.scope_sha256 || !document?.path || !document?.sha256) return waiting('invalid_description_input', '缺少工程根、范围摘要或已签正文，请由宿主重新签发后续办。');
  const root = path.resolve(input.project_root), files = new Map();
  const signed = [document, ...resources, ...viewPaths, ...sources, ...ruleRefs, ...editorSources.map(r => ({ path: r?.source, sha256: r?.sha256 }))];
  for (const entry of signed) {
    const file = String(entry?.path ?? '').split('#', 1)[0], got = readSignedFile(root, file, entry?.sha256 ?? null);
    if (!got.ok) return waiting('signed_input_drift', `签入文件 ${file} 不可读或已变化（${got.reason}），请核对同版实物后重新签发。`);
    files.set(got.rel, got.bytes);
  }
  const { references, subjects, requires_reference_evidence, findings } = describeStory({
    storyText: files.get(document.path).toString('utf8'), storyPath: document.path, files, resources, editorSources, viewPaths, sources, ruleRefs,
    userMessages: input.user_messages ?? [], displayRequired: input.display_required === true,
  });
  const result = { status: 'success', scope_sha256: input.scope_sha256, references, subjects, requires_reference_evidence, findings };
  const bytes = Buffer.byteLength(JSON.stringify(result));
  return bytes <= MAX_BYTES ? result
    : waiting('description_too_large', `解析结果共 ${bytes} 字节，超过 ${MAX_BYTES}：${subjects.length} 张图、${references.length} 处引用。请把附录里逐条列出的链接收进一份随稿清单。`);
}
