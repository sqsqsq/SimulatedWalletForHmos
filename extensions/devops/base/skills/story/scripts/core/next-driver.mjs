/**
 * Story 单一状态推进器与只读 status 快速通道（`AR/story-src/state.json` 唯一写入者）。
 * - `readStatus` 严格只读：纯 Node，不加载 ts-node、不写盘、不记 usage；
 * - 遇仅存旧版 `AR/story-src/story-flow.json` 且无 `state.json` 时拒收并提示旧版收口或重新 init；
 * - `driveNext` 幂等建骨架与 `state.json`（schema: 1），每次只输出一张五槽短卡（<= 4096 B、<= 35 行）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const INBOX_README_TEMPLATE = path.join(path.resolve(__dirname, '..', '..'), 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;

export const sha256Hex = bufOrText => crypto.createHash('sha256').update(bufOrText).digest('hex');

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export const failResult = (filePath, rule, observed, action) => ({ ok: false, error: { path: filePath, rule, observed, action } });

export function atomicWriteJson(filePath, doc) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(path.dirname(filePath), `.${path.basename(filePath)}.${process.pid}.${Date.now()}.tmp`);
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx');
    fs.writeSync(fd, `${JSON.stringify(doc, null, 2)}\n`, null, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, filePath);
  } finally {
    if (fd !== null) try { fs.closeSync(fd); } catch {}
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
}

export function resolveProjectPaths(projectRoot, feature) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features', extensionDir = 'doc/extensions', configError = null;
  const cfgPath = path.join(root, 'framework.config.json');
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      const clean = s => s.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) featuresDir = clean(cfg.paths.features_dir);
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) extensionDir = clean(cfg.paths.extension_dir);
    } catch (e) { configError = String(e?.message ?? e); }
  }
  const fRel = `${featuresDir}/${feature}`;
  const featureRoot = path.join(root, ...fRel.split('/'));
  const srcDir = path.join(featureRoot, 'AR', 'story-src');
  return {
    root, feature, source: String(feature).startsWith('AR') ? 'system' : 'local', featuresDir, extensionDir,
    cliCommand: `node ${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`,
    configError, featureRel: fRel, featureRoot, srcDir,
    inboxDir: path.join(featureRoot, 'inbox'), inboxReadmePath: path.join(featureRoot, 'inbox', 'README.md'),
    statePath: path.join(srcDir, 'state.json'), stateRel: `${fRel}/AR/story-src/state.json`,
    legacyFlowPath: path.join(srcDir, 'story-flow.json'), legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'), materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'), fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featureRoot, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featureRoot, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featureRoot, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featureRoot, 'AR', 'story.md'), publishPath: path.join(srcDir, 'publish.json'),
  };
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return { exists: false, data: null, error: null };
  try { return { exists: true, data: JSON.parse(fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '')), error: null }; } catch (e) {
    return { exists: true, data: null, error: String(e?.message ?? e) };
  }
}

export function loadStateForFeature(paths) {
  if (!VALID_FEATURE_RE.test(String(paths.feature || ''))) {
    return failResult('feature', 'invalid_feature_id', String(paths.feature || ''), '提供合法需求编号（字母或数字开头，仅含字母数字 . _ : -）');
  }
  if (paths.configError) return failResult('framework.config.json', 'invalid_framework_config', paths.configError, '修复 framework.config.json 后重试');
  const st = readJsonSafe(paths.statePath);
  if (!st.exists && fs.existsSync(paths.legacyFlowPath)) {
    return failResult(paths.legacyFlowRel, 'legacy_2x_flow_unsupported', '检测到旧版 AR/story-src/story-flow.json 且无新 state.json',
      '请在旧版完成收口，或清理旧状态文件后用 story-cli next 重新初始化（原文件已保留）');
  }
  if (st.error) return failResult(paths.stateRel, 'corrupt_state_json', st.error, '恢复合法 AR/story-src/state.json 或重新初始化');
  if (st.exists && (st.data?.schema !== 1 || st.data?.feature !== paths.feature)) {
    return failResult(paths.stateRel, 'invalid_state_schema', `schema=${String(st.data?.schema)} feature=${String(st.data?.feature)}`,
      '确保 AR/story-src/state.json 具有 schema: 1 且 feature 与当前编号一致');
  }
  return { ok: true, exists: st.exists, state: st.data };
}

function deriveStageState(paths, state) {
  const evidence = [
    ['AR/story-src/state.json', paths.statePath], ['AR/story-src/fetched.json', paths.fetchedPath],
    ['AR/story-src/materials.json', paths.materialsPath], ['blueprint/requirement-source-materialization.json', paths.materializationPath],
    ['blueprint/component-blueprint.yaml', paths.blueprintPath], ['blueprint/component-blueprint.review.md', paths.reviewProjectionPath],
    ['AR/story.md', paths.storyPath], ['AR/story-src/publish.json', paths.publishPath],
  ].filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
  const fetched = readJsonSafe(paths.fetchedPath), mat = readJsonSafe(paths.materialsPath);
  if (mat.error) return { stage: 'S2', outcome: 'blocked', next: 'import', evidence, reason: `materials.json 解析失败：${mat.error}` };
  if (state?.update?.open) return { stage: 'update', outcome: 'action', next: 'update --close', evidence };
  if (!state) return { stage: 'S1', outcome: 'action', next: 'next', evidence };
  const hasMat = Boolean(mat.data && ((mat.data.schema === 1 && mat.data.items?.length) || mat.data.materials?.length));
  let materialBasis = null;
  if (hasMat && mat.data?.schema === 1) {
    const adopted = (mat.data.items ?? []).filter(i => i.kind !== 'answer').map(i => [i.id, i.version, i.sha256]);
    materialBasis = sha256Hex(canonicalJson({ digest: mat.data.digest ?? '', adopted }));
  }
  const pq = state.pending_question;
  if (pq?.id && pq?.basis) {
    if (pq.id.startsWith('materials') && materialBasis && pq.basis !== materialBasis) return { stage: 'S2', outcome: 'action', next: 'next', evidence };
    return { stage: pq.stage || 'S2', outcome: 'wait', kind: 'human_question', question: pq.id, basis: pq.basis, next: 'decide', evidence };
  }
  if (!hasMat) return { stage: 'S1', outcome: 'action', next: (paths.source === 'system' && !fetched.exists) ? 'fetch' : 'import', evidence };
  const confirmed = Boolean(state.gate?.id && state.gate?.basis && (materialBasis === null || state.gate.basis === materialBasis)
    && Array.isArray(state.answers) && state.answers.some(a => a.id === state.gate.id && a.basis === state.gate.basis));
  if (!confirmed || !fs.existsSync(paths.materializationPath)) return { stage: 'S2', outcome: 'action', next: confirmed ? 'next' : 'decide', evidence };
  if (!fs.existsSync(paths.blueprintPath) || !fs.existsSync(paths.reviewProjectionPath)) return { stage: 'S3', outcome: 'action', next: 'next', evidence };
  if (!state.story?.registered_at || !state.story?.story_sha256) return { stage: 'S4', outcome: 'action', next: 'next', evidence };
  const target = state.delivery?.target;
  if (!target) return { stage: 'S5', outcome: 'action', next: 'next', evidence };
  if (target === 'pause' || (target === 'submit' && state.delivery?.receipt)) return { stage: 'S5', outcome: 'complete', next: 'done', evidence };
  return { stage: 'S6', outcome: 'action', next: 'next', evidence };
}

export function readStatus(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  const d = deriveStageState(paths, loaded.state);
  return {
    ok: true, feature: paths.feature, source: paths.source, stage: d.stage, outcome: d.outcome, next: d.next, evidence: d.evidence,
    ...(d.kind === 'human_question' ? { kind: 'human_question', question: d.question, basis: d.basis } : {}),
    ...(d.reason ? { reason: d.reason } : {}),
  };
}

const renderCard = (goal, inputs, outputs, exempt, cmd) => {
  const card = ['当前阶段与唯一目标', goal, '', '必读输入', ...inputs, '', '产出与硬条件', ...outputs, '', '合法豁免', exempt, '', '完成后的命令', cmd].join('\n') + '\n';
  if (Buffer.byteLength(card, 'utf8') > 4096 || card.split(/\r?\n/).length > 36) throw new Error('任务卡超出 4KB/35 行限制');
  return card;
};

function buildTaskCard(paths, s) {
  const cli = paths.cliCommand, id = paths.feature;
  if (s.stage === 'S1' && s.next === 'fetch') {
    return renderCard(`S1，为系统单 ${id} 拉取上游材料并导入工作区。`, [`${paths.extensionDir}/devops/base/skills/story/SKILL.md §需求系统 Token`],
      [`运行 \`node ${paths.extensionDir}/devops/adapters/scripts/story.js fetch ${id} <token> --project-root . --out ${paths.featureRel}/inbox/fetch-<时刻>\`。`, `已备好 ${paths.featureRel}/inbox/ 后导入材料索引。`],
      '系统单缺件按 absent 记录，可由用户补充到 inbox/ 后一并导入。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S1') {
    return renderCard(`S1，将 ${id} 收件箱中的材料导入索引并生成可读稿。`, [`${paths.featureRel}/inbox/ 中的原件与可选 .classify.json`, `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`],
      [`写入 ${paths.materialsRel}（保留原件与版本摘要，区分同名异目录）。`], '本地需求不请求需求系统或 Token。', `${cli} import --feature ${id}`);
  }
  if (s.stage === 'S2' && s.outcome === 'wait') {
    return renderCard(`S2，等待用户对 ${id} 当前材料范围给出真实答复。`, [`${paths.materialsRel} 与本轮提问（question=${s.question}，basis=${s.basis}）`],
      ['把用户原话与选择写入 input JSON，禁止模型代答或推测。'], '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
      `${cli} decide --feature ${id} --input ${paths.featureRel}/AR/story-src/answer-input.json`);
  }
  if (s.stage === 'S2') {
    return renderCard(`S2，完成 ${id} 读会/初析、材料确认与蓝图来源物化。`, [`${paths.materialsRel} 及阅读稿；有会议读 phases/meeting-read.md`, `${paths.extensionDir}/devops/base/skills/story/rules/init_analysis.md`],
      ['材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。'], '无会议材料跳过读会；已确认同基线材料直接复用。', `${cli} next --feature ${id}`);
  }
  if (s.stage === 'S3') {
    return renderCard(`S3，完成 ${id} 同根组件蓝图设计、独立质询与准入。`, [`${paths.extensionDir}/devops/base/hooks/blueprint/author.md`, `${paths.materialsRel} 采用版本与有效人答`],
      [`生成 ${paths.featureRel}/blueprint/component-blueprint.yaml、独立质询回复及原生评审投影。`], '无外部/持久化写副作用的操作可不挂 operation_outcomes；外部未定记 open_decision。',
      `${cli} review --feature ${id} --prepare --reader task`);
  }
  if (s.outcome === 'complete') {
    return renderCard(`${id} 已达到当前授权终点（stage=${s.stage}）。`, [s.evidence.join('、') || paths.stateRel], ['交付物与登记/回执已落盘，如需变更走 /story update。'], '未授权后继阶段不启动。', `${cli} status --feature ${id} --json`);
  }
  return renderCard(`${s.stage}，推进 ${id} 的当前门动作（${s.next}）。`, [s.evidence.slice(0, 4).join('、') || paths.stateRel], ['按当前阶段契约产出并核验对应权威对象。'], '仅执行已获授权范围内的阶段。', `${cli} status --feature ${id} --json`);
}

export function driveNext(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  let initialized = false;
  if (!loaded.exists) {
    fs.mkdirSync(paths.inboxDir, { recursive: true });
    fs.mkdirSync(paths.srcDir, { recursive: true });
    if (!fs.existsSync(paths.inboxReadmePath) && fs.existsSync(INBOX_README_TEMPLATE)) fs.copyFileSync(INBOX_README_TEMPLATE, paths.inboxReadmePath);
    atomicWriteJson(paths.statePath, { schema: 1, feature: paths.feature });
    initialized = true;
  }
  const status = readStatus(paths.root, paths.feature);
  return status.ok ? { ...status, initialized, card: buildTaskCard(paths, status) } : status;
}
