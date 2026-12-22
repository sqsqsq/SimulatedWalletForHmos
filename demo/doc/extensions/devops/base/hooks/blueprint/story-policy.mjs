// story.publication_requirement@1 — 纯只读企业成文规则动作，不写盘、不自决上传。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { decideStory, willPublishStory } from '../../skills/story/scripts/core/story-doc.mjs';
import { knowledgeSource, parseBizKnowledgeManifest } from '../shared/knowledge.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(HERE, '..', '..', '..');
const ALLOWED_KNOWLEDGE_KINDS = new Set(['constraints', 'facts', 'patterns']);

function verifyRuleRefsReadable(ruleRefs) {
  for (const ref of ruleRefs) {
    const file = String(ref).split('#', 1)[0];
    const abs = path.resolve(PLUGIN_ROOT, ...file.split('/'));
    if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) {
      return `规则出处文件不可读：${file}`;
    }
  }
  return null;
}

function collectEnabledKnowledgeRuleRefs(payload) {
  const manifestPath = path.join(PLUGIN_ROOT, 'knowledge', 'manifest.yaml');
  if (!fs.existsSync(manifestPath)) return { refs: [], problem: null };
  const extRoot = path.dirname(PLUGIN_ROOT);
  const projectRoot = typeof payload?.project_root === 'string' && payload.project_root.trim()
    ? path.resolve(payload.project_root)
    : path.resolve(extRoot, '..', '..');
  const issues = [];
  let parsed;
  try {
    parsed = parseBizKnowledgeManifest(projectRoot, extRoot, manifestPath, issues);
  } catch (err) {
    return { refs: [], problem: `项目知识清单不可读（knowledge/manifest.yaml）：${err?.message ?? err}` };
  }
  if (issues.length) {
    const details = issues.map(i => `${i.path || 'knowledge/manifest.yaml'}：${i.message}`).join('；');
    return { refs: [], problem: `项目知识清单存在无效项：${details}` };
  }
  const enabledRefs = [];
  const broken = [];
  for (const entry of parsed.entries ?? []) {
    if (!entry.enabled) continue;
    try {
      const src = knowledgeSource(extRoot, entry.file, projectRoot);
      if (ALLOWED_KNOWLEDGE_KINDS.has(src.kind)) {
        enabledRefs.push(`knowledge/${entry.path}`);
      } else {
        broken.push(`knowledge/${entry.path}（不支持的知识类型 ${src.kind}）`);
      }
    } catch (err) {
      broken.push(`knowledge/${entry.path}（${err?.message ?? err}）`);
    }
  }
  if (broken.length) {
    return { refs: [], problem: `已启用项目知识不可读或损坏：${broken.join('；')}` };
  }
  const uniqueSorted = [...new Set(enabledRefs)].sort();
  return { refs: ['knowledge/manifest.yaml', ...uniqueSorted], problem: null };
}

export default async function evaluateStoryPolicy(payload = {}) {
  const intent = payload?.intent?.publication ?? 'unspecified';
  const result = decideStory({
    source: payload?.source ?? null,
    subject_id: payload?.subject_id ?? null,
    user_messages: payload?.user_messages ?? null,
    scale: payload?.scale ?? 'unknown',
    fixed_scale: payload?.fixed_scale ?? null,
    intent,
  });
  if (result.status !== 'success') return result;
  const shouldBindKnowledge = willPublishStory(result.required, intent);
  const knowledgeRefs = shouldBindKnowledge
    ? collectEnabledKnowledgeRuleRefs(payload)
    : { refs: [], problem: null };
  if (knowledgeRefs.problem) {
    return {
      status: 'waiting',
      reason: 'policy_reference_unreadable',
      unlock_condition: `${knowledgeRefs.problem}，请修复对应项目知识后重判。`,
    };
  }
  const ruleRefs = [...new Set([...(result.rule_refs ?? []), ...knowledgeRefs.refs])];
  const missingRef = verifyRuleRefsReadable(ruleRefs);
  if (missingRef) {
    return {
      status: 'waiting',
      reason: 'policy_reference_unreadable',
      unlock_condition: `${missingRef}，请恢复本包规则出处后重判。`,
    };
  }
  return { ...result, rule_refs: ruleRefs };
}
