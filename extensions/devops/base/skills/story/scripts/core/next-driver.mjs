/**
 * Story 单一状态推进器与只读 status 快速通道（`AR/story-src/state.json` 唯一写入者）。
 *
 * 规则与契约：
 * - `readStatus` 严格只读：纯 Node，不加载 ts-node、不写盘、不记 usage、不生成任务或签名；
 * - 遇仅存旧版 `AR/story-src/story-flow.json` 且无 `state.json` 时拒收，保留原件并提示旧版收口或重新 init；
 * - `driveNext` 幂等建骨架与 `state.json`（schema: 1），每次只输出一张五槽短卡（<= 4096 UTF-8 B、<= 35 行）。
 */
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const STORY_SKILL_ROOT = path.resolve(__dirname, '..', '..');
const INBOX_README_TEMPLATE = path.join(STORY_SKILL_ROOT, 'templates', 'inbox-readme.md');
const VALID_FEATURE_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]*$/;

export const sha256Hex = bufOrText => crypto.createHash('sha256').update(bufOrText).digest('hex');

export function canonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${canonicalJson(value[k])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

export function failResult(filePath, rule, observed, action) {
  return { ok: false, error: { path: filePath, rule, observed, action } };
}

export function atomicWriteJson(filePath, doc) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(path.dirname(filePath), `.${path.basename(filePath)}.${process.pid}.${Date.now()}.tmp`);
  const body = `${JSON.stringify(doc, null, 2)}\n`;
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx');
    fs.writeSync(fd, body, null, 'utf8');
    fs.fsyncSync(fd);
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmp, filePath);
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch {}
    }
    try { if (fs.existsSync(tmp)) fs.unlinkSync(tmp); } catch {}
  }
}

export function resolveProjectPaths(projectRoot, feature) {
  const root = path.resolve(projectRoot || '.');
  let featuresDir = 'doc/features';
  let extensionDir = 'doc/extensions';
  const cfgPath = path.join(root, 'framework.config.json');
  let configError = null;
  if (fs.existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
      if (typeof cfg?.paths?.features_dir === 'string' && cfg.paths.features_dir.trim()) {
        featuresDir = cfg.paths.features_dir.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      }
      if (typeof cfg?.paths?.extension_dir === 'string' && cfg.paths.extension_dir.trim()) {
        extensionDir = cfg.paths.extension_dir.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
      }
    } catch (e) {
      configError = String(e?.message ?? e);
    }
  }
  const fRel = `${featuresDir}/${feature}`;
  const featureRoot = path.join(root, ...fRel.split('/'));
  const srcDir = path.join(featureRoot, 'AR', 'story-src');
  const cliRel = `${extensionDir}/devops/base/skills/story/scripts/core/story-cli.mjs`;
  return {
    root,
    feature,
    source: String(feature).startsWith('AR') ? 'system' : 'local',
    featuresDir,
    extensionDir,
    cliCommand: `node ${cliRel}`,
    configError,
    featureRel: fRel,
    featureRoot,
    srcDir,
    inboxDir: path.join(featureRoot, 'inbox'),
    inboxReadmePath: path.join(featureRoot, 'inbox', 'README.md'),
    statePath: path.join(srcDir, 'state.json'),
    stateRel: `${fRel}/AR/story-src/state.json`,
    legacyFlowPath: path.join(srcDir, 'story-flow.json'),
    legacyFlowRel: `${fRel}/AR/story-src/story-flow.json`,
    materialsPath: path.join(srcDir, 'materials.json'),
    materialsRel: `${fRel}/AR/story-src/materials.json`,
    fetchedPath: path.join(srcDir, 'fetched.json'),
    fetchedRel: `${fRel}/AR/story-src/fetched.json`,
    materializationPath: path.join(featureRoot, 'blueprint', 'requirement-source-materialization.json'),
    blueprintPath: path.join(featureRoot, 'blueprint', 'component-blueprint.yaml'),
    reviewProjectionPath: path.join(featureRoot, 'blueprint', 'component-blueprint.review.md'),
    storyPath: path.join(featureRoot, 'AR', 'story.md'),
    publishPath: path.join(srcDir, 'publish.json'),
  };
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return { exists: false, data: null, error: null };
  try {
    return { exists: true, data: JSON.parse(fs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '')), error: null };
  } catch (e) {
    return { exists: true, data: null, error: String(e?.message ?? e) };
  }
}

export function loadStateForFeature(paths) {
  if (!VALID_FEATURE_RE.test(String(paths.feature || ''))) {
    return failResult('feature', 'invalid_feature_id', String(paths.feature || ''), '提供合法需求编号（字母或数字开头，仅含字母数字 . _ : -）');
  }
  if (paths.configError) {
    return failResult('framework.config.json', 'invalid_framework_config', paths.configError, '修复 framework.config.json 后重试');
  }
  const st = readJsonSafe(paths.statePath);
  if (!st.exists && fs.existsSync(paths.legacyFlowPath)) {
    return failResult(
      paths.legacyFlowRel,
      'legacy_2x_flow_unsupported',
      '检测到旧版 AR/story-src/story-flow.json 且无新 state.json',
      '请在旧版完成收口，或清理旧状态文件后用 story-cli next 重新初始化（原文件已保留）',
    );
  }
  if (st.error) {
    return failResult(paths.stateRel, 'corrupt_state_json', st.error, '恢复合法 AR/story-src/state.json 或重新初始化');
  }
  if (st.exists && (st.data?.schema !== 1 || st.data?.feature !== paths.feature)) {
    return failResult(
      paths.stateRel,
      'invalid_state_schema',
      `schema=${String(st.data?.schema)} feature=${String(st.data?.feature)}`,
      '确保 AR/story-src/state.json 具有 schema: 1 且 feature 与当前编号一致',
    );
  }
  return { ok: true, exists: st.exists, state: st.data };
}

function collectEvidence(paths) {
  const candidates = [
    ['AR/story-src/state.json', paths.statePath],
    ['AR/story-src/fetched.json', paths.fetchedPath],
    ['AR/story-src/materials.json', paths.materialsPath],
    ['blueprint/requirement-source-materialization.json', paths.materializationPath],
    ['blueprint/component-blueprint.yaml', paths.blueprintPath],
    ['blueprint/component-blueprint.review.md', paths.reviewProjectionPath],
    ['AR/story.md', paths.storyPath],
    ['AR/story-src/publish.json', paths.publishPath],
  ];
  return candidates.filter(([, abs]) => fs.existsSync(abs)).map(([rel]) => rel);
}

function hasImportedMaterials(matDoc) {
  if (!matDoc) return false;
  if (matDoc.schema === 1 && Array.isArray(matDoc.items)) return matDoc.items.length > 0;
  if (Array.isArray(matDoc.materials)) return matDoc.materials.length > 0;
  return false;
}

function deriveStageState(paths, state) {
  const evidence = collectEvidence(paths);
  const fetched = readJsonSafe(paths.fetchedPath);
  const mat = readJsonSafe(paths.materialsPath);
  if (mat.error) {
    return {
      stage: 'S2', outcome: 'blocked', next: 'import', evidence,
      reason: `materials.json 解析失败：${mat.error}`,
    };
  }
  if (state?.update?.open) {
    return { stage: 'update', outcome: 'action', next: 'update --close', evidence };
  }
  if (!state) {
    return { stage: 'S1', outcome: 'action', next: 'next', evidence };
  }
  const pendingQ = state.pending_question;
  if (pendingQ && pendingQ.id && pendingQ.basis) {
    return {
      stage: pendingQ.stage || 'S2',
      outcome: 'wait',
      kind: 'human_question',
      question: pendingQ.id,
      basis: pendingQ.basis,
      next: 'decide',
      evidence,
    };
  }
  if (!hasImportedMaterials(mat.data)) {
    const needFetch = paths.source === 'system' && !fetched.exists;
    return { stage: 'S1', outcome: 'action', next: needFetch ? 'fetch' : 'import', evidence };
  }
  const confirmed = Boolean(state.gate?.id && state.gate?.basis
    && Array.isArray(state.answers) && state.answers.some(a => a.id === state.gate.id && a.basis === state.gate.basis));
  if (!confirmed || !fs.existsSync(paths.materializationPath)) {
    return { stage: 'S2', outcome: 'action', next: confirmed ? 'next' : 'decide', evidence };
  }
  if (!fs.existsSync(paths.blueprintPath) || !fs.existsSync(paths.reviewProjectionPath)) {
    return { stage: 'S3', outcome: 'action', next: 'next', evidence };
  }
  const storyRegistered = Boolean(state.story?.registered_at && state.story?.story_sha256);
  if (!storyRegistered) {
    return { stage: 'S4', outcome: 'action', next: 'next', evidence };
  }
  const target = state.delivery?.target;
  if (!target) {
    return { stage: 'S5', outcome: 'action', next: 'next', evidence };
  }
  if (target === 'pause' || (target === 'submit' && state.delivery?.receipt)) {
    return { stage: 'S5', outcome: 'complete', next: 'done', evidence };
  }
  return { stage: 'S6', outcome: 'action', next: 'next', evidence };
}

/**
 * 纯 Node 只读状态查询（<= 5s，零写盘、零 ts-node、零计时/任务副作用）。
 */
export function readStatus(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;
  const derived = deriveStageState(paths, loaded.state);
  const out = {
    ok: true,
    feature: paths.feature,
    source: paths.source,
    stage: derived.stage,
    outcome: derived.outcome,
    next: derived.next,
    evidence: derived.evidence,
  };
  if (derived.kind === 'human_question') {
    out.kind = 'human_question';
    out.question = derived.question;
    out.basis = derived.basis;
  }
  if (derived.reason) out.reason = derived.reason;
  return out;
}

function buildTaskCard(paths, status) {
  const lines = [];
  const cmd = paths.cliCommand;
  if (status.stage === 'S1' && status.next === 'fetch') {
    lines.push(
      '当前阶段与唯一目标',
      `S1，为系统单 ${paths.feature} 拉取上游材料并导入工作区。`,
      '',
      '必读输入',
      `${paths.extensionDir}/devops/base/skills/story/SKILL.md §需求系统 Token`,
      '',
      '产出与硬条件',
      `运行 \`node ${paths.extensionDir}/devops/adapters/scripts/story.js fetch ${paths.feature} <token> --project-root . --out ${paths.featureRel}/inbox/fetch-<时刻>\`。`,
      `已备好 ${paths.featureRel}/inbox/ 本地补料后，运行导入并登记材料索引。`,
      '',
      '合法豁免',
      '系统单缺件按 absent 记录，可由用户补充到 inbox/ 后一并导入。',
      '',
      '完成后的命令',
      `${cmd} import --feature ${paths.feature}`,
    );
  } else if (status.stage === 'S1') {
    lines.push(
      '当前阶段与唯一目标',
      `S1，将 ${paths.feature} 收件箱中的材料导入索引并生成可读稿。`,
      '',
      '必读输入',
      `${paths.featureRel}/inbox/ 中的原件与可选 .classify.json`,
      `${paths.extensionDir}/devops/base/skills/story/rules/inbox_import.md`,
      '',
      '产出与硬条件',
      `写入 ${paths.materialsRel}（保留原件与版本摘要，区分同名异目录）。`,
      '',
      '合法豁免',
      '本地需求不请求需求系统或 Token。',
      '',
      '完成后的命令',
      `${cmd} import --feature ${paths.feature}`,
    );
  } else if (status.stage === 'S2' && status.outcome === 'wait') {
    lines.push(
      '当前阶段与唯一目标',
      `S2，等待用户对 ${paths.feature} 当前材料范围给出真实答复。`,
      '',
      '必读输入',
      `${paths.materialsRel} 与本轮提问（question=${status.question}，basis=${status.basis}）`,
      '',
      '产出与硬条件',
      '把用户原话与选择写入 input JSON，禁止模型代答或推测。',
      '',
      '合法豁免',
      '需补充材料时先放进 inbox/ 并重跑 import，不强行确认。',
      '',
      '完成后的命令',
      `${cmd} decide --feature ${paths.feature} --input ${paths.featureRel}/AR/story-src/answer-input.json`,
    );
  } else if (status.stage === 'S2') {
    lines.push(
      '当前阶段与唯一目标',
      `S2，完成 ${paths.feature} 读会/初析、材料确认与蓝图来源物化。`,
      '',
      '必读输入',
      `${paths.materialsRel} 及阅读稿；有会议材料时读 phases/meeting-read.md`,
      `${paths.extensionDir}/devops/base/skills/story/rules/init_analysis.md`,
      '',
      '产出与硬条件',
      '材料确认入 state.json，系统/蓝图条目按原生校验生成来源物化。',
      '',
      '合法豁免',
      '无会议材料跳过读会；已确认同基线材料直接复用。',
      '',
      '完成后的命令',
      `${cmd} next --feature ${paths.feature}`,
    );
  } else if (status.stage === 'S3') {
    lines.push(
      '当前阶段与唯一目标',
      `S3，完成 ${paths.feature} 同根组件蓝图设计、独立质询与准入。`,
      '',
      '必读输入',
      `${paths.extensionDir}/devops/base/hooks/blueprint/author.md`,
      `${paths.materialsRel} 采用版本与有效人答`,
      '',
      '产出与硬条件',
      `生成 ${paths.featureRel}/blueprint/component-blueprint.yaml、独立质询回复及原生评审投影。`,
      '',
      '合法豁免',
      '无外部/持久化写副作用的操作可不挂 operation_outcomes；外部未定记 open_decision。',
      '',
      '完成后的命令',
      `${cmd} review --feature ${paths.feature} --prepare --reader task`,
    );
  } else if (status.outcome === 'complete') {
    lines.push(
      '当前阶段与唯一目标',
      `${paths.feature} 已达到当前授权终点（stage=${status.stage}）。`,
      '',
      '必读输入',
      status.evidence.join('、') || paths.stateRel,
      '',
      '产出与硬条件',
      '交付物与登记/回执已落盘，如需变更走 /story update。',
      '',
      '合法豁免',
      '未授权后继阶段不启动。',
      '',
      '完成后的命令',
      `${cmd} status --feature ${paths.feature} --json`,
    );
  } else {
    lines.push(
      '当前阶段与唯一目标',
      `${status.stage}，推进 ${paths.feature} 的当前门动作（${status.next}）。`,
      '',
      '必读输入',
      status.evidence.slice(0, 4).join('、') || paths.stateRel,
      '',
      '产出与硬条件',
      '按当前阶段契约产出并核验对应权威对象。',
      '',
      '合法豁免',
      '仅执行已获授权范围内的阶段。',
      '',
      '完成后的命令',
      `${cmd} status --feature ${paths.feature} --json`,
    );
  }
  const card = `${lines.join('\n')}\n`;
  if (Buffer.byteLength(card, 'utf8') > 4096 || lines.length > 35) {
    throw new Error(`内部错误：生成任务卡超出上限（${Buffer.byteLength(card, 'utf8')} B / ${lines.length} 行）`);
  }
  return card;
}

/**
 * 推进或初始化需求工作区：幂等建骨架与 `state.json`（schema: 1），并输出单张五槽短卡。
 */
export function driveNext(projectRoot, feature) {
  const paths = resolveProjectPaths(projectRoot, feature);
  const loaded = loadStateForFeature(paths);
  if (!loaded.ok) return loaded;

  let initialized = false;
  if (!loaded.exists) {
    fs.mkdirSync(paths.inboxDir, { recursive: true });
    fs.mkdirSync(paths.srcDir, { recursive: true });
    if (!fs.existsSync(paths.inboxReadmePath) && fs.existsSync(INBOX_README_TEMPLATE)) {
      fs.copyFileSync(INBOX_README_TEMPLATE, paths.inboxReadmePath);
    }
    atomicWriteJson(paths.statePath, { schema: 1, feature: paths.feature });
    initialized = true;
  }
  const status = readStatus(paths.root, paths.feature);
  if (!status.ok) return status;
  const card = buildTaskCard(paths, status);
  return { ...status, initialized, card };
}
