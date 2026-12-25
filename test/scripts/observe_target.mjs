// 只读观察一张需求。先核被测 Framework 就是固定的那一份，再只问它的公开只读接口。
// 每次查询的时间、条件、摘要和回件原文都随结果交回，下游只读这份原件，这里不替宿主判断完成或签收。
import { createHash } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { extractAcceptanceFromBlueprint } from '../../extensions/devops/base/skills/story/scripts/core/story-acceptance.mjs';

const METHODS = new Set(['coding', 'ut', 'testing']);

const [rootArg = '', blueprintId = '', phaseList = '', ...flags] = process.argv.slice(2);
const root = path.resolve(rootArg || '.');
const all = name => flags.flatMap((flag, i) => (flag === name ? [String(flags[i + 1] ?? '').trim()] : [])).filter(Boolean);
const feature = all('--feature')[0] || blueprintId;
const runId = all('--run-id')[0] || null;
const named = [...new Set([...all('--publication-request'), ...all('--source-request')])];
const sourceOnly = flags.includes('--source-only');
const phases = phaseList.split(',').map(s => s.trim()).filter(p => METHODS.has(p));
const digest = value => createHash('sha256').update(value).digest('hex');

const out = {
  framework_verified: false, framework_root: null, host_read: { status: 'unavailable', reason: null }, host_replies: [],
  feature, blueprint_id: blueprintId, run_id: null, request_file: null,
  delivery_projection: null, story_publication: null, story_acceptance: null,
  blueprint: null, units: [], sources: [], work_remaining: null, work_remaining_reasons: [], problems: [],
};

/** 被测工程里的 Framework 逐文件等于固定发布树，或等于显式给出的离线候选。核过才加载它的代码。 */
function verifyFramework() {
  const frameworkRoot = path.join(root, 'framework');
  const cwd = fileURLToPath(new URL('../../', import.meta.url));
  const overrideRaw = process.env.STORY_TEST_FRAMEWORK_ROOT;
  if (overrideRaw !== undefined) {
    const cleaned = String(overrideRaw).trim();
    if (!cleaned || !path.isAbsolute(cleaned) || !fs.existsSync(cleaned)) {
      throw new Error('离线候选 STORY_TEST_FRAMEWORK_ROOT 无效或不存在');
    }
    const overrideRoot = fs.realpathSync(cleaned);
    const demoRoot = fs.realpathSync(path.join(cwd, 'demo'));
    if (overrideRoot === demoRoot || overrideRoot.startsWith(demoRoot + path.sep)) {
      throw new Error('离线候选 STORY_TEST_FRAMEWORK_ROOT 不得直接指向 demo/');
    }
    const expectedPath = path.join(overrideRoot, 'RELEASE-MANIFEST.json');
    const sidecarPath = path.join(overrideRoot, 'RELEASE-MANIFEST.sha256');
    if (!fs.existsSync(expectedPath) || !fs.existsSync(sidecarPath)) {
      throw new Error('离线候选缺少 RELEASE-MANIFEST.json 或 RELEASE-MANIFEST.sha256');
    }
    const expectedBuf = fs.readFileSync(expectedPath);
    const manifestSha = createHash('sha256').update(expectedBuf).digest('hex');
    const sidecarToken = fs.readFileSync(sidecarPath, 'utf8').trim().split(/\s+/)[0];
    if (!sidecarToken || sidecarToken !== manifestSha) {
      throw new Error('离线候选 RELEASE-MANIFEST.sha256 与发布清单摘要不符');
    }
    const actualManifestBuf = fs.readFileSync(path.join(frameworkRoot, 'RELEASE-MANIFEST.json'));
    if (!expectedBuf.equals(actualManifestBuf)) {
      throw new Error('隔离工程发布清单与离线候选不符');
    }
    const release = JSON.parse(expectedBuf.toString('utf8'));
    for (const entry of (release.files ?? []).filter(row => row.path.startsWith('harness/'))) {
      const actual = createHash('sha256').update(fs.readFileSync(path.join(frameworkRoot, entry.path))).digest('hex');
      if (actual !== entry.sha256) throw new Error('离线候选文件漂移：' + entry.path);
    }
    out.framework_pin = {
      mode: 'offline_candidate_override',
      framework_root: overrideRoot,
      manifest_sha256: manifestSha,
      version: release.version ?? null,
      source_commit: release.source_commit ?? null,
    };
  } else {
    const pin = JSON.parse(fs.readFileSync(path.join(cwd, 'test/config/framework-under-test.json'), 'utf8'));
    const git = (...args) => execFileSync('git', args, { cwd, encoding: 'utf8', windowsHide: true });
    const tree = git('rev-parse', pin.release_commit + ':' + pin.framework_path).trim();
    if (tree !== pin.tree_oid || pin.local_patch) throw new Error('固定发布树或本地补丁与本次受检包不符');
    const expected = git('cat-file', 'blob', tree + ':RELEASE-MANIFEST.json');
    if (expected !== fs.readFileSync(path.join(frameworkRoot, 'RELEASE-MANIFEST.json'), 'utf8')) {
      throw new Error('隔离工程发布清单与固定包不符');
    }
    const release = JSON.parse(expected);
    for (const entry of release.files.filter(row => row.path.startsWith('harness/'))) {
      const actual = createHash('sha256').update(fs.readFileSync(path.join(frameworkRoot, entry.path))).digest('hex');
      if (actual !== entry.sha256) throw new Error('固定包文件漂移：' + entry.path);
    }
    out.framework_pin = { tree_oid: tree, release_commit: pin.release_commit, source_commit: release.source_commit };
  }
  out.framework_verified = true;
  out.framework_root = 'framework';
}

let api = null;
function ask(query) {
  const asked_at = new Date().toISOString();
  let reply;
  try {
    reply = api.read(root, query);
    if (reply?.status === 'stale') reply = api.read(root, query);
  } catch (error) { reply = { status: 'unavailable', reason: String(error?.message ?? error) }; }
  out.host_replies.push({ asked_at, query, sha256: digest(JSON.stringify(reply)), reply });
  return reply;
}

/** 本次对应哪张原请求。命令里给出的运行号和请求文件只用来在几张里指认，几张都对得上时不猜最近一张。 */
function chooseRequest(run) {
  const found = ask({ kind: 'requests', feature });
  if (found.status !== 'ok' && found.status !== 'missing') out.problems.push(`原请求没有读到：${found.reason ?? found.status}`);
  const pointed = run?.request_file ? [run.request_file] : named;
  const rows = [...new Set([...(found.status === 'ok' ? found.data.items.map(row => row.request_file) : []), ...pointed])].flatMap(request_file => {
    const got = ask({ kind: 'delivery', request_file });
    if (got.status !== 'ok') { out.problems.push(`原请求 ${request_file} 读不到当前状态：${got.reason ?? got.status}`); return []; }
    return (got.data.origin?.source_only === true) === sourceOnly ? [got.data] : [];
  });
  const fit = pointed.length ? rows.filter(row => pointed.includes(row.request_file)) : runId ? [] : rows;
  return { rows: fit, one: fit.length === 1 ? fit[0] : null,
    gap: fit.length > 1 ? `有 ${fit.length} 张原请求都对得上（${fit.map(row => row.request_file).join('、')}），无法唯一定位` : null };
}

/** 出版现状按回件逐项转述。是否签收、审读是否针对当前这一版，都只看宿主给的字段。 */
function publicationOf({ request_file, output_root, publication: p }) {
  const reviewed = p.review?.current === true && p.review?.verdict === 'ready';
  const state = p.required === null ? 'unknown' : p.required === false && !p.local_current ? 'not_required'
    : p.archive_pending || !p.local_current ? 'pending' : p.complete && p.receipt ? 'archived' : reviewed ? 'local_reviewed' : 'local_unreviewed';
  return {
    request_file, output_root, state, mode: p.mode, required: p.required, complete: p.complete, local_current: p.local_current, preview_only: p.preview_only,
    review_required: p.review?.required ?? null, review_verified: reviewed, archive_pending: p.archive_pending, operation_id: p.operation_id,
    document: p.document?.path ?? null, document_sha256: p.document?.sha256 ?? null, attachments: p.attachments ?? [], error: p.reason ?? null,
  };
}

/** 本单适用的验收编号。短设计用原请求核准的那几条；完整设计要宿主确认绑定了本单原件，再取全部正式编号。 */
function acceptanceOf(delivery, design) {
  const basis = delivery?.basis;
  if (delivery && !basis) return { gap: `本单与正式设计尚未核到一起：${delivery.origin_gap ?? delivery.publication?.reason ?? '宿主没有给出依据'}` };
  if (basis?.kind === 'trivial') return { applicable: false, gap: '直接微型请求没有适用的验收编号' };
  if (basis?.acceptance_ids?.length) return { ids: basis.acceptance_ids, source: delivery.request_file };
  if (!design || blueprintId !== feature) return { gap: '没有可核实的同单正式设计' };
  if (!design.admitted) return { gap: '完整设计尚未准入' };
  const { ids } = extractAcceptanceFromBlueprint(design.blueprint);
  return ids.length ? { ids, source: design.canonical_path } : { gap: '正式设计未列可核的验收编号' };
}

function observe() {
  try { verifyFramework(); } catch (error) { out.problems.push(String(error?.message ?? error)); return; }

  try {
    api = createRequire(import.meta.url)(path.join(root, 'framework', 'harness', 'extension-read.cjs'));
    if (api.apiVersion !== 1) throw new Error(`接口版本为 ${api.apiVersion}，需要 1`);
    out.host_read = { status: 'ok', reason: null };
  } catch (error) {
    out.host_read.reason = `宿主公开只读接口不可用：${error.code ?? error.message}`;
    out.problems.push(`${out.host_read.reason}，当前状态未知`);
    return;
  }

  const run = runId ? ask({ kind: 'activities', feature, run_id: runId }) : null;
  if (run && run.status !== 'ok') out.problems.push(`本次运行没有读到：${run.reason ?? run.status}`);
  const { rows, one: delivery, gap } = chooseRequest(run?.data);
  if (gap) out.problems.push(gap);
  const got = delivery && !run ? ask({ kind: 'activities', request_file: delivery.request_file }) : run;
  const work = got?.status === 'ok' ? got.data : null;
  if (got && got !== run && !work) out.problems.push(`已采信的工作没有读到：${got.reason ?? got.status}`);

  if (sourceOnly) {
    for (const row of rows) {
      const source = row.external_source, dir = path.posix.dirname(row.request_file);
      try {
        if (row.origin_gap || source?.locator !== feature) throw new Error(row.origin_gap ?? `取的是 ${source?.locator ?? '未知单号'}`);
        const items = JSON.parse(fs.readFileSync(path.join(root, source.materialization), 'utf8')).items;
        out.sources.push({ request_file: row.request_file, external_source: source,
          inputs: row.source_refs.filter(ref => path.posix.dirname(ref) === dir && path.posix.basename(ref).startsWith('user-')),
          files: [...items.map(item => item.source_ref.split('#')[0]), ...source.material_sources] });
      } catch (error) { out.problems.push(`取件请求 ${row.request_file} 未通过复核：${error.message}`); }
    }
  }

  if (delivery) {
    out.request_file = delivery.request_file;
    out.story_publication = publicationOf(delivery);
  }
  if (!out.story_publication) out.story_publication = { state: 'unknown', error: gap ?? '没有找到本单的原请求' };
  if (work?.run_id) {
    const request = delivery?.request ?? {};
    out.run_id = work.run_id;
    out.delivery_projection = {
      request_file: work.request_file, request_run_id: runId ?? work.run_id, feature: work.feature, run_id: work.run_id, status: work.status,
      complete: work.complete, completion_target: request.target ?? (work.verification_only ? 'verification' : 'delivery'), next_action: request.next_action ?? null,
      owner: request.owner ?? null, unlock_condition: request.unlock_condition ?? null, origin_gap: delivery?.origin_gap ?? null,
      issues: [request.reason, work.child_read_error].filter(Boolean),
    };
  }

  const read = blueprintId ? ask({ kind: 'blueprint', blueprint_id: blueprintId }) : { status: 'missing' };
  const design = read.status === 'ok' ? read.data : null;
  out.blueprint = {
    status: read.status, admitted: design?.admitted === true, projection: design?.projection.status ?? null, canonical_path: design?.canonical_path ?? null,
    issues: design ? design.issues.map(i => `${i.id ?? i.code ?? '问题'}：${i.message ?? ''}`) : [read.reason].filter(Boolean),
  };
  out.story_acceptance = acceptanceOf(delivery, design);

  for (const unit of design?.admitted ? design.units : []) {
    const at = ask({ kind: 'feature', feature: unit.feature }), rows = (work?.activities ?? []).filter(row => row.feature === unit.feature);
    // 列出来的都是已采信的工作；检查要与最后采信的那一版是同一份成果才算数
    const author = rows.findLast(row => row.role === 'work');
    const tool = method => rows.findLast(row => row.role === 'tool' && row.operation === method && (!author || row.subject_ref === author.subject_ref));
    out.units.push({ change_unit_id: unit.id, feature_id: unit.feature, feature_path: at.status === 'ok' ? at.data.dir : null, activities: rows,
      phases: Object.fromEntries(phases.map(method => [method, method === 'coding' && author ? { kind: 'author', accepted: true }
        : tool(method) ? { kind: 'tool', invoke_id: tool(method).invoke_id, successful: true } : { kind: work?.complete === true ? 'not_in_scope' : 'unobserved' }])) });
  }

  const whole = delivery?.request?.complete ?? work?.complete ?? null;
  if (whole !== null) {
    out.work_remaining = !whole;
    if (!whole) out.work_remaining_reasons = [delivery?.request?.reason ?? delivery?.request?.next_action ?? work?.status].filter(Boolean);
  } else if (design && !design.admitted) {
    out.work_remaining = true;
    out.work_remaining_reasons = ['blueprint_not_admitted'];
  }
}

observe();
process.stdout.write(JSON.stringify(out));
