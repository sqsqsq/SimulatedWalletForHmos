// 企业成文政策（binding: story-policy）。条件只在同目录 story-policy.json，单号归属只由 adapters/scripts/story.js 判断。
// 只用宿主给的输入，不读请求文件、不访问平台、不写盘。判断不了就返回 waiting，任何失败都不当成“不用写”。
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import { listKnowledge } from '../../base/hooks/shared/knowledge-task.mjs';
import { sourceOf } from '../../base/hooks/shared/paths.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PLUGIN = path.resolve(HERE, '..', '..');
const POLICY_REF = 'adapters/hooks/story-policy.json';
const INTENTS = ['unspecified', 'none', 'local', 'archive'];
const text = value => (typeof value === 'string' && value.trim() ? value.trim() : null);
const waiting = (reason, unlock_condition) => ({ status: 'waiting', reason, unlock_condition });

function loadPolicy() {
  const policy = JSON.parse(fs.readFileSync(path.join(PLUGIN, POLICY_REF), 'utf8').replace(/^\uFEFF/, ''));
  if (typeof policy?.system_ticket_required !== 'boolean' || typeof policy.review_required_when_published !== 'boolean'
    || !Array.isArray(policy.required_scales) || !Array.isArray(policy.exempt_scales)) {
    throw new Error('字段缺失或类型不对');
  }
  return policy;
}

/** 宿主的 subject_id 可能改过大小写。用户原话里唯一命中时按原话恢复。 */
function restoreCasing(id, messages) {
  if (!id || !Array.isArray(messages)) return id;
  const token = new RegExp(`(?<![A-Za-z0-9._-])${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![A-Za-z0-9._-])`, 'ig');
  const found = new Set(messages.flatMap(m => String((typeof m === 'string' ? m : m?.text) ?? '').match(token) ?? []));
  return found.size === 1 ? [...found][0] : id;
}

/** 企业与项目两处的清单和已启用原件都列为出处，任何一件改变都会让旧判断失效。坏一件只少列一件。 */
function knowledgeRuleRefs(projectRoot) {
  const { sources, enabled } = listKnowledge(projectRoot);
  const inPlugin = file => path.relative(PLUGIN, path.resolve(projectRoot, file)).split(path.sep).join('/');
  const manifests = sources.filter(s => !['absent', 'invalid'].includes(s.state)).map(s => s.manifest_path);
  return {
    refs: [...manifests, ...enabled.map(e => e.path).sort()].map(inPlugin),
    broken: sources.flatMap(s => s.issues.map(i => `${i.path}（${i.message}）`)),
  };
}

export default async function evaluateStoryPolicy(payload = {}) {
  let policy;
  try { policy = loadPolicy(); } catch (error) {
    return waiting('policy_contract_unreadable', `成文政策原件 ${POLICY_REF} 不可用（${error.message}），请恢复完整包中的该文件后重判。`);
  }
  const intent = text(payload?.intent?.publication) ?? 'unspecified';
  if (!INTENTS.includes(intent)) {
    return waiting('invalid_publication_intent', `成文意图 ${JSON.stringify(intent)} 不在允许集合（${INTENTS.join(' / ')}）内，请沿原请求核实。`);
  }
  const projectRoot = path.resolve(text(payload?.project_root) ?? path.join(PLUGIN, '..', '..', '..'));
  const locator = text(payload?.source?.locator)?.replace(/^system:/i, '') ?? null;
  const external = locator && !/^local:/i.test(locator) ? locator : null;
  if (external && !/^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(external)) {
    return waiting('invalid_source_locator', `外部来源单号 ${JSON.stringify(external)} 格式不可识别，请沿原请求核实真实单号。`);
  }
  const id = external ?? restoreCasing(text(payload?.subject_id), payload?.user_messages);
  const origin = sourceOf(projectRoot, id);
  if (origin.kind === 'unknown') {
    return waiting('ticket_unidentified', `无法识别${id ? ` ${id} ` : '本单'}是否为企业系统单（${origin.reason}），请恢复 adapters/scripts/story.js 后重判。`);
  }

  const scale = text(payload?.fixed_scale) ?? text(payload?.scale) ?? 'unknown';
  const name = id ? `${id} ` : '本单';
  let required, reason;
  if (origin.kind === 'system' && policy.system_ticket_required) {
    [required, reason] = [true, `${origin.ticket} 是企业系统单，${scale === 'trivial' ? '微型也' : ''}须交 Story`];
  } else if (policy.required_scales.includes(scale)) {
    [required, reason] = [true, `${name}规模为 ${scale}，按企业规则须交 Story`];
  } else if (policy.exempt_scales.includes(scale)) {
    [required, reason] = [false, `${name}不是企业系统单且规模为 ${scale}，按企业规则可免交 Story`];
  } else {
    return waiting('scale_unknown', '本单不是企业系统单且实际规模尚未核定，请核定规模（trivial / small / medium / complex）后重判。');
  }

  const publishes = required || intent === 'local' || intent === 'archive';
  const knowledge = publishes ? knowledgeRuleRefs(projectRoot) : { refs: [], broken: [] };
  return {
    status: 'success',
    required,
    review_required: policy.review_required_when_published && publishes,
    reason: knowledge.broken.length ? `${reason}。未能列入出处的知识：${knowledge.broken.join('；')}` : reason,
    rule_refs: [POLICY_REF, 'base/skills/story/reference/svg.md', ...knowledge.refs],
  };
}
