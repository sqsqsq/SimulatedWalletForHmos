// story.publication_requirement@1 — 纯只读企业成文规则动作，不写盘、不自决上传。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { decideStory } from '../../skills/story/scripts/core/story-doc.mjs';
import { knowledgeSource, parseBizKnowledgeManifest } from '../shared/knowledge.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN_ROOT = path.resolve(HERE, '..', '..', '..');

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

function collectEnabledConstraintRuleRefs(payload) {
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
    return { refs: [], problem: `项目知识清单不可读：${err?.message ?? err}` };
  }
  const constraintRefs = [];
  for (const entry of parsed.entries ?? []) {
    if (!entry.enabled) continue;
    try {
      const src = knowledgeSource(extRoot, entry.file, projectRoot);
      if (src.kind === 'constraints') {
        constraintRefs.push(`knowledge/${entry.path}`);
      }
    } catch (err) {
      issues.push({ path: entry.file, message: String(err?.message ?? err) });
    }
  }
  if (!constraintRefs.length) return { refs: [], problem: null };
  constraintRefs.sort();
  return { refs: ['knowledge/manifest.yaml', ...constraintRefs], problem: null };
}

export default async function evaluateStoryPolicy(payload = {}) {
  const result = decideStory({
    source: payload?.source ?? null,
    subject_id: payload?.subject_id ?? null,
    user_messages: payload?.user_messages ?? null,
    scale: payload?.scale ?? 'unknown',
    fixed_scale: payload?.fixed_scale ?? null,
    intent: payload?.intent?.publication ?? 'unspecified',
  });
  if (result.status !== 'success') return result;
  const knowledgeRefs = result.required ? collectEnabledConstraintRuleRefs(payload) : { refs: [], problem: null };
  if (knowledgeRefs.problem) {
    return {
      status: 'waiting',
      reason: 'policy_reference_unreadable',
      unlock_condition: `${knowledgeRefs.problem}，请修复项目知识清单后重判。`,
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
