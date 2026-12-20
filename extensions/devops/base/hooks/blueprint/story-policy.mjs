// story.publication_requirement@1 — 纯只读企业成文规则动作，不写盘、不自决上传。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { decideStory } from '../../skills/story/scripts/core/story-doc.mjs';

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
  const missingRef = verifyRuleRefsReadable(result.rule_refs);
  if (missingRef) {
    return {
      status: 'waiting',
      reason: 'policy_reference_unreadable',
      unlock_condition: `${missingRef}，请恢复本包规则出处后重判。`,
    };
  }
  return result;
}
