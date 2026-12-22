#!/usr/bin/env node
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { knowledgeSource, BIZ_KNOWLEDGE_MANIFEST, parseBizKnowledgeManifest } from './knowledge.mjs';
import { extensionRoot, relDisplay } from './paths.mjs';

export function listKnowledge(projectRoot, subject) {
  const root = extensionRoot(projectRoot);
  const manifest = relDisplay(projectRoot, path.join(root, BIZ_KNOWLEDGE_MANIFEST));
  const result = { manifest_path: manifest, enabled: [], disabled: [], issues: [] };
  try {
    const { entries } = parseBizKnowledgeManifest(projectRoot, root, path.resolve(projectRoot,manifest), result.issues);
    for (const entry of entries) {
      const ref = { id: entry.path, path: relDisplay(projectRoot, path.join(root, entry.file)) };
      if (!entry.enabled) result.disabled.push(ref);
      else {
        try {
          const { kind, form, appliesWhen } = knowledgeSource(root, entry.file, projectRoot);
          result.enabled.push({ ...ref, kind, form, applies_when: appliesWhen });
        } catch (error) {
          result.issues.push({path: ref.path, code: 'knowledge_unavailable', message: error.message});
        }
      }
    }
  } catch (error) {
    result.issues.push({ path: manifest, code: 'knowledge_unavailable', message: error.message });
  }
  return { status: result.issues.length ? 'incomplete' : 'ok', ...result };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const root = args.indexOf('--project-root');
  const rootArg = root >= 0 && args[root + 1] ? args[root + 1] : '.';
  const result = listKnowledge(path.resolve(rootArg));
  console.log(JSON.stringify(result));
  if (result.issues.length) process.exitCode = 1;
}
