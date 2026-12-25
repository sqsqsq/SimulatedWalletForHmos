'use strict';
// 固定的宿主只读回件，只供离线用例。它证明插件怎样处理这些回件，不证明宿主会这样答。
// 选定的回件写在同目录 host-read.json，每次查询追加到 host-read.log。`extension`、`feature`、`blueprint`
// 没给固定回件时，用临时工程里那份 Framework 自己的同名检查核真实的安装件与设计件，再按 shape.json 的字段交回。
// 查询写错、办理对象或提供方与原请求不符，和宿主一样直接拒绝，不去翻固定回件。
const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');

const FIELDS = {
  extension: [['plugin_id']], feature: [['feature']], blueprint: [['blueprint_id']],
  requests: [[], ['plugin_id', 'feature', 'locator', 'request_file', 'include_mismatched']],
  delivery: [['request_file'], ['subject_id']],
  activities: [[], ['feature', 'run_id', 'request_file', 'report_file']],
  interaction: [['plugin_id', 'subject_ref', 'basis'], ['request_file', 'operation_ref', 'operation_quote', 'question_ref', 'reply_ref', 'message_ref', 'message_quote']],
};
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

function wrong(q) {
  if (!FIELDS[q?.kind]) return 'kind';
  const [required, optional = []] = FIELDS[q.kind], given = Object.keys(q).filter(k => k !== 'kind');
  const bad = [...given.filter(k => ![...required, ...optional].includes(k)
    || (k === 'include_mismatched' ? typeof q[k] !== 'boolean' : typeof q[k] !== 'string' || !q[k].trim() || /[\0\r\n]/.test(q[k]))), ...required.filter(k => !given.includes(k))];
  const has = k => given.includes(k);
  if (q.kind === 'requests' && !['feature', 'locator', 'request_file'].some(has)) bad.push('feature|locator|request_file');
  if (q.kind === 'activities' && !['feature,run_id', 'report_file', 'request_file'].includes([...given].sort().join())) bad.push('request_file|feature+run_id|report_file');
  if (q.kind === 'interaction') {
    if (q.basis === 'operation' ? has('request_file') || has('operation_ref') : has('request_file') === has('operation_ref')) bad.push('request_file|operation_ref');
    if (has('operation_quote') && q.basis !== 'operation') bad.push('operation_quote');
    if (q.basis === 'reply' ? !has('question_ref') : !['origin', 'operation', 'statement'].includes(q.basis) || has('question_ref') || has('reply_ref')) bad.push('basis|question_ref|reply_ref');
    if (q.basis === 'statement' ? has('message_ref') === has('message_quote') : has('message_ref') || has('message_quote')) bad.push('message_ref|message_quote');
  }
  return bad.join('、');
}

const records = v => (Array.isArray(v) ? v : []).filter(x => x && typeof x === 'object');
const NATIVE = {
  extension(root, framework, q, load) {
    const { extensionRoot, manifest, installations, rows, findings, manifestErrors } = load('extension-inspect').inspectInstanceExtensions(root, framework, { ability: q.plugin_id });
    return { extensionRoot, manifest, installations, rows, findings, manifestErrors };
  },
  feature(root, framework, q, load) {
    const { classifyFeatureId, featureRelativePath } = load('feature-identity'), id = classifyFeatureId(q.feature);
    const dir = `${load('../../config').relFeaturesDir(root)}/${featureRelativePath(q.feature)}`;
    if (id.kind !== 'cu') return { feature: q.feature, kind: 'feature', dir, blueprint_id: null, change_unit_id: null, design_refs: [], blueprint_ref: null };
    const { changeUnit } = load('change-unit-path').loadCanonicalChangeUnit(root, id.blueprintId, id.changeUnitId);
    return { feature: q.feature, kind: 'cu', dir, blueprint_id: id.blueprintId, change_unit_id: id.changeUnitId,
      design_refs: changeUnit.design_refs ?? [], blueprint_ref: changeUnit.component_blueprint_ref ?? null };
  },
  blueprint(root, framework, q, load) {
    const id = q.blueprint_id, rel = f => path.relative(root, f).split(path.sep).join('/');
    const { blueprint, issues, canonicalPath, artifactSha256 } = load('../check-component-blueprint').checkCanonicalComponentBlueprint(root, id);
    const units = load('change-unit-path');
    const located = (ref, extra) => {
      try { return { path: ref, ...extra, sha256: load('blueprint-requirement-traceability').resolveCurrentScopeSource(root, ref).source_sha256.replace(/^sha256:/, '') }; }
      catch (error) { return { path: ref, ...extra, sha256: null, issue: error.message }; }
    };
    const rows = (list, where, key, design) => records(list).flatMap(x => {
      const ref = x.source_ref ?? x.provenance?.source_ref;
      return ref ? [located(ref, { where: `${where}[${x[key]}]`, provenance: x.provenance ?? null, design })] : [];
    });
    const scope = records(blueprint.discovery?.inputs?.current_scope_items), gaps = blueprint.decisions_and_gaps ?? {};
    const review = load('blueprint-review-materialization').blueprintReviewPath(root, id), text = fs.existsSync(review) ? fs.readFileSync(review) : null;
    const reviewIssues = text ? load('blueprint-host-seams').validateBlueprintReviewPublication(text.toString('utf8'), root, id) : [];
    return {
      canonical_path: rel(canonicalPath), blueprint,
      blueprint_ref: { artifact: 'component-blueprint@1', component_id: blueprint.component_id, blueprint_id: id, revision: blueprint.revision,
        source_fingerprint: blueprint.source_fingerprint, artifact_sha256: artifactSha256, target: { kind: 'blueprint', id } },
      admitted: !issues.some(i => i.severity === 'BLOCKER'), issues,
      projection: { status: !text ? 'missing' : reviewIssues.length ? 'stale' : 'valid', path: rel(review), sha256: text && digest(text), issues: reviewIssues },
      units: units.enumerateCanonicalChangeUnits(root, id).map(({ changeUnit: u }) => ({
        id: u.change_unit_id, feature: units.deriveChangeUnitFeatureId(id, u.change_unit_id), design_refs: u.design_refs ?? [] })),
      sources: scope.map(x => located(x.source_ref, { item_id: x.item_id, kind: x.kind, provenance: x.provenance ?? null, where: `discovery.inputs.current_scope_items[${x.item_id}]` })),
      support: [
        ...(blueprint.provenance?.source_ref ? [located(blueprint.provenance.source_ref, { where: 'provenance', provenance: blueprint.provenance, design: false })] : []),
        ...rows(scope, 'discovery.inputs.current_scope_items', 'item_id', false),
        ...rows(blueprint.discovery?.requirement_traceability, 'discovery.requirement_traceability', 'item_id', false),
        ...records(blueprint.design_views).flatMap(v => [...rows(v.nodes, `design_views[${v.view_id}].nodes`, 'node_id', true),
          ...rows(v.runtime_data_flows, `design_views[${v.view_id}].runtime_data_flows`, 'flow_id', true)]),
        ...rows(blueprint.relations, 'relations', 'relation_id', true), ...rows(gaps.decisions, 'decisions_and_gaps.decisions', 'decision_id', true),
        ...rows(gaps.gaps, 'decisions_and_gaps.gaps', 'gap_id', true), ...rows(blueprint.contracts, 'contracts', 'contract_id', true),
      ],
      conflicts: records(blueprint.discovery?.conflicts).flatMap((c, i) => [...rows([c], `discovery.conflicts#${i}`, 'conflict_id', false),
        ...(c.sources ?? []).map(s => located(s.source_ref ?? s.provenance?.source_ref ?? s, { where: `discovery.conflicts[${i}].sources`, provenance: null, design: false }))]),
    };
  },
};

exports.apiVersion = 1;
exports.read = (root, q) => {
  const dir = path.join(root, 'framework', 'harness'), log = path.join(dir, 'host-read.log');
  const given = JSON.parse(fs.readFileSync(path.join(dir, 'host-read.json'), 'utf8'))[q.kind];
  const before = fs.existsSync(log) ? fs.readFileSync(log, 'utf8').split('\n').filter(l => l === JSON.stringify(q)).length : 0;
  fs.appendFileSync(log, `${JSON.stringify(q)}\n`);
  const bad = wrong(q);
  if (bad) return { status: 'invalid', reason: `查询字段缺失、多余或类型不符：${bad}。` };
  if (given?.status) return given;
  if (q.kind === 'requests') {
    const { feature, locator, plugin_id: plugin, request_file: file, include_mismatched: all } = q;
    const items = (given ?? []).map(row => ({ ...row, target_matches: (!feature || [row.subject_id, row.origin_feature].includes(feature)) && (!locator || row.locator === locator)
      && (!plugin || row.plugin_id === plugin || (row.plugin_id === null && !locator)) }));
    if (!file) return { status: 'ok', data: { items: all ? items : items.filter(r => r.target_matches) } };
    const chosen = items.find(r => r.request_file === file);
    if (!chosen) return { status: 'missing', reason: `原请求不存在：${file}` };
    if (!chosen.target_matches && !all) return { status: 'invalid', reason: '所给原请求与指定的主体、外部目标或提供方不符。' };
    const others = items.filter(r => r !== chosen && r.locator && r.locator === chosen.locator && r.plugin_id === chosen.plugin_id && (r.pending_operation_id || r.pending_unknown_reason));
    return { status: 'ok', data: { items: [chosen, ...others] } };
  }
  if (q.kind === 'interaction' && q.request_file) {
    const listed = JSON.parse(fs.readFileSync(path.join(dir, 'host-read.json'), 'utf8')).requests, row = Array.isArray(listed) && listed.find(r => r.request_file === q.request_file);
    if (row && row.plugin_id && row.plugin_id !== q.plugin_id) return { status: 'invalid', reason: '原请求选定的是另一个提供方。' };
    if (row && ![row.subject_id, row.locator, row.request_file].includes(q.subject_ref)) return { status: 'invalid', reason: '所给办理对象与原请求不符。' };
  }
  // 同一查询给了几份回件时按次序取，用来造“读取期间换版”
  const rows = (given ?? []).filter(row => Object.entries(row.when).every(([k, v]) => q[k] === v));
  if (rows.length) return rows[Math.min(before, rows.length - 1)].reply;
  if (!NATIVE[q.kind]) return { status: 'missing', reason: `没有为这次查询准备固定回件：${JSON.stringify(q)}` };
  require(path.join(dir, 'node_modules', 'ts-node')).register({ transpileOnly: true, skipProject: true, compilerOptions: { module: 'commonjs', target: 'es2022', esModuleInterop: true, resolveJsonModule: true } });
  const framework = path.dirname(dir), load = name => require(path.join(dir, 'scripts', 'utils', name));
  try { return { status: 'ok', data: NATIVE[q.kind](root, framework, q, load) }; }
  catch (error) { return { status: /_missing$/.test(error.code ?? '') ? 'missing' : 'invalid', reason: String(error.message).split(/\r?\n/)[0] }; }
};
