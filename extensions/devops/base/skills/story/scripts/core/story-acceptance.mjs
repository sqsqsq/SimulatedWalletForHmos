/**
 * 正式验收分母提取与范围解析（纯内存，零工作区读盘、零宿主依赖）。
 * 供 story-validate.mjs 与 story-tool.mjs 共用，避免校验端与临时辅助端各写一套分叉口径。
 */

const unique = list => [...new Set(list.filter(Boolean))];
const normRel = p => String(p ?? '').replace(/\\/g, '/').replace(/^\/+/, '');
const isCanonicalBlueprintPath = rel => /(?:^|\/)component-blueprint\.(?:ya?ml|json)$/i.test(normRel(rel));
const isCanonicalChangeUnitPath = rel => /(?:^|\/)change-units\/[^/]+\.(?:ya?ml|json)$/i.test(normRel(rel));

function targetAddressOf(ref) {
  const t = ref?.target ?? ref;
  if (!t || typeof t !== 'object') return null;
  const kind = typeof t.kind === 'string' ? t.kind.trim() : '';
  const id = typeof t.id === 'string' ? t.id.trim() : '';
  const viewId = typeof t.view_id === 'string' ? t.view_id.trim() : '';
  if (!kind || !id) return null;
  if ((kind === 'node' || kind === 'flow') && viewId) return `view:${viewId}/${kind}:${id}`;
  return `${kind}:${id}`;
}

/**
 * 从单份结构化组件蓝图提取全部适用正式验收编号（覆盖每个视图内的 nodes 与 runtime_data_flows，
 * 同时读取 acceptance.criteria 与 acceptance.boundaries 的完整 id；绝不把 verification_refs 当作验收编号）。
 */
export function extractAcceptanceFromBlueprint(bp, { scopedAddresses = null } = {}) {
  const items = [];
  const ids = [];
  const seen = new Set();
  const scopeSet = scopedAddresses instanceof Set && scopedAddresses.size > 0 ? scopedAddresses : null;

  const collectFromAcceptance = (acc, meta) => {
    if (!acc || typeof acc !== 'object') return;
    for (const [field, kind] of [['criteria', 'criteria'], ['boundaries', 'boundary']]) {
      const rows = Array.isArray(acc[field]) ? acc[field] : [];
      for (const row of rows) {
        const id = typeof row?.id === 'string' ? row.id.trim() : '';
        if (!id || seen.has(id)) continue;
        seen.add(id);
        ids.push(id);
        items.push({ id, kind, ...meta });
      }
    }
  };

  const views = Array.isArray(bp?.design_views)
    ? bp.design_views
    : (bp?.design_views && typeof bp.design_views === 'object' ? Object.values(bp.design_views) : []);

  for (let vi = 0; vi < views.length; vi++) {
    const vw = views[vi];
    if (!vw || typeof vw !== 'object') continue;
    const viewId = String(vw.view_id ?? vw.id ?? `view-${vi}`).trim();
    const viewAddr = `view:${viewId}`;
    const viewScoped = !scopeSet || scopeSet.has(viewAddr);

    for (let ni = 0; ni < (Array.isArray(vw.nodes) ? vw.nodes.length : 0); ni++) {
      const nd = vw.nodes[ni];
      if (!nd || typeof nd !== 'object') continue;
      const nodeId = String(nd.node_id ?? nd.id ?? `node-${ni}`).trim();
      const addr = `${viewAddr}/node:${nodeId}`;
      if (scopeSet && !viewScoped && !scopeSet.has(addr)) continue;
      collectFromAcceptance(nd.acceptance, {
        view_id: viewId,
        target_kind: 'node',
        target_id: nodeId,
        address: addr,
      });
    }

    for (let fi = 0; fi < (Array.isArray(vw.runtime_data_flows) ? vw.runtime_data_flows.length : 0); fi++) {
      const fl = vw.runtime_data_flows[fi];
      if (!fl || typeof fl !== 'object') continue;
      const flowId = String(fl.flow_id ?? fl.id ?? `flow-${fi}`).trim();
      const addr = `${viewAddr}/flow:${flowId}`;
      if (scopeSet && !viewScoped && !scopeSet.has(addr)) continue;
      collectFromAcceptance(fl.acceptance, {
        view_id: viewId,
        target_kind: 'flow',
        target_id: flowId,
        address: addr,
      });
    }
  }

  return { ids, items };
}

function classifyBlueprintSource(src, { expectedSha256 = null, subjectId = null } = {}) {
  const rel = normRel(src?.rel);
  const sha = typeof src?.sha256 === 'string' ? src.sha256.trim() : null;
  const isBpPath = isCanonicalBlueprintPath(rel);
  const shaMatch = Boolean(expectedSha256 && sha && sha === expectedSha256);

  if (src?.parseError) {
    return (isBpPath || shaMatch) ? { kind: 'parse_error', rel, reason: src.parseError } : { kind: 'ignore', rel };
  }
  const doc = src?.doc;
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return (isBpPath || shaMatch) ? { kind: 'parse_error', rel, reason: '根节点不是结构化映射对象' } : { kind: 'ignore', rel };
  }

  const bpId = typeof doc.blueprint_id === 'string' && doc.blueprint_id.trim() ? doc.blueprint_id.trim() : null;
  const hasViews = Array.isArray(doc.design_views);
  const hasBlueprintEnvelope = Boolean(bpId && (hasViews || doc.discovery || doc.component_id));

  // 按已签摘要、规范蓝图路径或主体匹配识别正式设计；参考文档里碰巧含同名 design_views 字段不得冒充正式蓝图
  if (shaMatch) {
    return hasViews
      ? { kind: 'blueprint', rel, doc, bpId, matchBy: 'signed_sha256' }
      : { kind: 'parse_error', rel, reason: '缺少结构化 design_views 节点' };
  }
  if (isBpPath) {
    if (!hasViews) return { kind: 'parse_error', rel, reason: '缺少结构化 design_views 节点' };
    if (subjectId && bpId && !subjectId.startsWith('cu-') && bpId !== subjectId) {
      return { kind: 'unrelated_reference', rel, reason: `蓝图主体 ${bpId} 与本次主体 ${subjectId} 不一致` };
    }
    return { kind: 'blueprint', rel, doc, bpId, matchBy: 'canonical_path' };
  }
  if (hasViews && hasBlueprintEnvelope && subjectId && bpId === subjectId) {
    return { kind: 'blueprint', rel, doc, bpId, matchBy: 'subject_id' };
  }
  if (hasViews) {
    return { kind: 'unrelated_reference', rel, reason: '非规范蓝图路径且未命中本次签入设计身份，按参考材料排除在正式验收分母外' };
  }
  return { kind: 'ignore', rel };
}

/**
 * 统一解析正式验收分母（bound / none / from_sources），纯内存零读盘。
 */
export function resolveApplicableAcceptance({
  mode = 'none',
  boundIds = [],
  subjectId = null,
  basis = null,
  sources = [],
  scopeItems = null,
  partialInput = false,
} = {}) {
  if (mode === 'bound') {
    const ids = unique((Array.isArray(boundIds) ? boundIds : []).map(x => (typeof x === 'string' ? x.trim() : '')));
    return {
      status: 'ok',
      mode: 'bound',
      ids,
      items: ids.map(id => ({ id, kind: 'bound', address: null })),
      evidence_files: [],
      scope_reason: ids.length
        ? `采用宿主签入绑定的 ${ids.length} 条正式验收编号`
        : '宿主签入绑定为空集合，无独立正式验收编号',
      gaps: [],
      ignored_references: [],
      unverified_scope: [],
    };
  }

  if (mode === 'none') {
    return {
      status: 'ok',
      mode: 'none',
      ids: [],
      items: [],
      evidence_files: [],
      scope_reason: '本单声明无独立正式验收编号集合',
      gaps: [],
      ignored_references: [],
      unverified_scope: [],
    };
  }

  // from_sources：仅从本次传入/签入的原件确定正式设计、适用范围与验收分母
  const expectedSha = typeof basis?.design?.sha256 === 'string' && basis.design.sha256.trim()
    ? basis.design.sha256.trim() : null;
  const effSubject = typeof subjectId === 'string' && subjectId.trim() ? subjectId.trim() : null;

  const blueprints = [];
  const parseErrors = [];
  const ignoredRefs = [];
  const changeUnits = [];

  for (const src of Array.isArray(sources) ? sources : []) {
    const rel = normRel(src?.rel);
    if (src?.doc && typeof src.doc === 'object' && !Array.isArray(src.doc)
      && typeof src.doc.change_unit_id === 'string' && Array.isArray(src.doc.design_refs)
      && (isCanonicalChangeUnitPath(rel) || src.doc.blueprint_id)) {
      changeUnits.push({ rel, doc: src.doc });
      continue;
    }
    const cls = classifyBlueprintSource(src, { expectedSha256: expectedSha, subjectId: effSubject });
    if (cls.kind === 'blueprint') blueprints.push(cls);
    else if (cls.kind === 'parse_error') parseErrors.push(cls);
    else if (cls.kind === 'unrelated_reference') ignoredRefs.push({ path: cls.rel, reason: cls.reason });
  }

  if (parseErrors.length) {
    return {
      status: 'missing_evidence',
      mode: 'from_sources',
      ids: [],
      items: [],
      evidence_files: parseErrors.map(e => e.rel),
      scope_reason: `已签设计原件解析失败（${parseErrors.map(e => e.rel).join('、')}），待补正结构化来源`,
      gaps: parseErrors.map(pe => ({
        kind: 'missing_evidence',
        file: pe.rel,
        problem: `已签正式设计原件 ${pe.rel} 无法解析验收条款（${pe.reason}），未从作者表格反推正式编号`,
        close_condition: `修复或补签可读的结构化正式设计原件 ${pe.rel} 后重新校验`,
      })),
      ignored_references: ignoredRefs,
      unverified_scope: [],
    };
  }

  if (blueprints.length > 1) {
    // 若其中恰好有一份命中 signed_sha256，以签入摘要唯一确定；否则报歧义缺证
    const shaMatches = blueprints.filter(b => b.matchBy === 'signed_sha256');
    if (shaMatches.length === 1) {
      blueprints.splice(0, blueprints.length, shaMatches[0]);
    } else {
      const paths = blueprints.map(b => b.rel);
      return {
        status: 'missing_evidence',
        mode: 'from_sources',
        ids: [],
        items: [],
        evidence_files: paths,
        scope_reason: `签入来源含多份正式设计（${paths.join('、')}），存在歧义`,
        gaps: [{
          kind: 'missing_evidence',
          files: paths,
          problem: `本次签入来源存在多份正式设计蓝图（${paths.join('、')}），验收分母存在歧义`,
          close_condition: '在原请求明确唯一生效的正式设计来源后重新校验',
        }],
        ignored_references: ignoredRefs,
        unverified_scope: [],
      };
    }
  }

  if (!blueprints.length) {
    const designRequired = Boolean(basis?.kind === 'full' || basis?.design);
    if (designRequired) {
      return {
        status: 'missing_evidence',
        mode: 'from_sources',
        ids: [],
        items: [],
        evidence_files: [],
        scope_reason: '签入来源缺少结构化正式设计蓝图，无法确定正式验收分母',
        gaps: [{
          kind: 'missing_evidence',
          problem: '当前为设计关联稿件但本次签入 sources 中缺少可读的结构化正式设计蓝图，无法确定正式验收编号分母',
          close_condition: '将本单正式设计蓝图随签入来源交入后重新校验，不得从正文表格反推编号',
        }],
        ignored_references: ignoredRefs,
        unverified_scope: partialInput ? ['未传入本单正式设计蓝图，无法核对完整验收分母'] : [],
      };
    }
    return {
      status: 'ok',
      mode: 'from_sources',
      ids: [],
      items: [],
      evidence_files: [],
      scope_reason: '已核本次签入来源不含结构化正式设计蓝图，本单无独立正式验收编号集合',
      gaps: [],
      ignored_references: ignoredRefs,
      unverified_scope: partialInput ? ['本次仅传入局部文件，未见结构化正式设计蓝图'] : [],
    };
  }

  const bp = blueprints[0];
  let scopedAddresses = null;
  const cuEvidence = [];

  // 若本次明确为单个 CU 主体且签入来源包含该 CU 文件，则按其 design_refs 确定责任对象范围；完整单覆盖蓝图全部适用节点与运行流
  if (effSubject && effSubject.startsWith('cu-') && changeUnits.length) {
    const cuSuffix = effSubject.includes('--') ? effSubject.split('--').slice(1).join('--') : null;
    const matchedCus = changeUnits.filter(u =>
      u.doc.change_unit_id === effSubject || (cuSuffix && u.doc.change_unit_id === cuSuffix));
    if (matchedCus.length === 1) {
      const addrs = new Set();
      for (const ref of matchedCus[0].doc.design_refs ?? []) {
        const addr = targetAddressOf(ref);
        if (addr) addrs.add(addr);
      }
      if (addrs.size) {
        scopedAddresses = addrs;
        cuEvidence.push(matchedCus[0].rel);
      }
    }
  }

  const extracted = extractAcceptanceFromBlueprint(bp.doc, { scopedAddresses });
  const traceCount = Array.isArray(bp.doc?.discovery?.requirement_traceability)
    ? bp.doc.discovery.requirement_traceability.length : 0;
  const scopeCount = Array.isArray(scopeItems) && scopeItems.length
    ? scopeItems.length
    : (Array.isArray(bp.doc?.discovery?.inputs?.current_scope_items) ? bp.doc.discovery.inputs.current_scope_items.length : 0);

  const scopeNote = [
    scopedAddresses ? `按 CU 责任范围（${scopedAddresses.size} 项设计定位）` : '覆盖全部视图节点与运行数据流',
    scopeCount ? `范围条目 ${scopeCount} 项` : null,
    traceCount ? `需求追溯 ${traceCount} 条` : null,
    ignoredRefs.length ? `已排除无关参考件 ${ignoredRefs.length} 份` : null,
  ].filter(Boolean).join('，');

  const unverified = [];
  if (partialInput && !scopedAddresses && changeUnits.length > 0) {
    unverified.push(`临时工具仅传入 ${changeUnits.length} 份变更单元局部文件，本次按传入蓝图全量视图核对`);
  }

  return {
    status: 'ok',
    mode: 'from_sources',
    ids: extracted.ids,
    items: extracted.items,
    evidence_files: unique([bp.rel, ...cuEvidence]),
    scope_reason: extracted.ids.length
      ? `从本次签入正式设计 ${bp.rel} 提取 ${extracted.ids.length} 条正式验收编号（${scopeNote}）`
      : `已核本次签入正式设计 ${bp.rel}（${scopeNote}），当前结构化节点与运行流无独立验收编号`,
    gaps: [],
    ignored_references: ignoredRefs,
    unverified_scope: unverified,
  };
}
