/**
 * 蓝图独立质询的候选与范围绑定 —— 首次阅读次序、八问与定向修订复核规程归 Framework `/component-design`
 * 与 P1 §4（`app-component-blueprint-workflow.md`）；本模块仅提供当前候选原始字节摘要、
 * 原件留存位置（`candidate.yaml`/`task.md`/`reply.md`）与原生 `requiredQuestioningScopes`。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';

export { prepareQuestioning, receiveQuestioning, admitAndPublishBlueprint } from '../../skills/story/scripts/core/gates.mjs';

/** 这一轮交什么、原件放哪：范围取原生 requiredQuestioningScopes（`native` 是工程自己的 Framework），轮次取当前候选原始字节的摘要。 */
export function questioningRound(projectRoot, read, native) {
  const bytes = fs.readFileSync(path.join(projectRoot, ...read.canonical_path.split('/')));
  const sha = crypto.createHash('sha256').update(bytes).digest('hex');
  const dir = `${path.posix.dirname(read.canonical_path)}/questioning/${sha.slice(0, 16)}`;
  const scopes = native.module('scripts/utils/blueprint-questioning.ts').requiredQuestioningScopes(read.blueprint);
  return { candidate: `${dir}/candidate.yaml`, candidate_sha256: sha, reply: `${dir}/reply.md`, task: `${dir}/task.md`, scopes: [...scopes] };
}
