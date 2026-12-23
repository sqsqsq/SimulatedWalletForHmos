import * as fs from 'fs';
import * as path from 'path';
import {
  BlueprintIssue,
  BlueprintRecord,
  asRecord,
  asRecords,
  asStrings,
  issue,
  nonEmptyString,
} from './component-blueprint-model';
import { isUiComponent, isBlueprintUiTarget, blueprintUiComponents, blueprintComponentDecisions, blueprintTargetComponents, selectionShapeIssues, readComponentIndex, readComponentCatalog, componentDependencyPermission, resolveAdmittedModules, AdmittedModules } from './component-assets';
import { ARCHITECTURE_UNCONFIGURED, relComponentIndex, relComponentCatalog, resolveArchitecture, type ArchitectureDsl } from '../../config';
import { isChangedView } from './blueprint-views';

/** plan a3c7e9d1 t3：architecture_impact 一条决策一个变化项；change → 条件字段（add_module 的 layer 只在项目启用架构约束时必填）。 */
export const ARCHITECTURE_IMPACT_FIELDS: Record<string, string[]> = {
  add_module: ['module', 'layer'],
  retire_module: ['module'],
  move_module: ['module', 'from_layer', 'to_layer'],
  responsibility_rewrite: ['module'],
  dependency_edge: ['from', 'to', 'direction'],
  dsl_other: [],
};

function validateArchitectureImpacts(
  blueprint: BlueprintRecord,
  development: BlueprintRecord | undefined,
  projectRoot: string | undefined,
  admitted: AdmittedModules | undefined,
  architecture?: ArchitectureDsl | null,
): BlueprintIssue[] {
  const out: BlueprintIssue[] = [];
  const decisions = asRecords(asRecord(blueprint.decisions_and_gaps)?.decisions);
  const dsl = projectRoot ? resolveArchitecture(projectRoot, architecture) : undefined;
  const layers = dsl && new Set(dsl.outer_layers.map(l => l.id));
  decisions.forEach((decision, index) => {
    if (decision.kind !== 'architecture_impact') return;
    const base = `$.decisions_and_gaps.decisions[${index}]`;
    const bad = (message: string) => out.push(issue('blueprint_architecture_impact_invalid', base, message));
    const change = String(decision.change ?? '');
    const fields = ARCHITECTURE_IMPACT_FIELDS[change];
    if (!fields) bad(`change 必须是 ${Object.keys(ARCHITECTURE_IMPACT_FIELDS).join('|')}；一条决策只表达一个变化项。`);
    for (const field of fields ?? []) {
      if (field === 'layer' && projectRoot && !layers) continue;
      if (!nonEmptyString(decision[field])) bad(`${change} 必须有 ${field}。`);
    }
    if (change === 'move_module' && projectRoot && !layers) bad(`move_module 改的是模块的逻辑层，而${ARCHITECTURE_UNCONFIGURED}：只搬目录时用源/目标引用和修改范围表达；确要约定逻辑层，先由设计责任方采纳完整的架构约束。`);
    if (change === 'dependency_edge' && !['add', 'remove'].includes(String(decision.direction))) bad('dependency_edge.direction 只能是 add|remove。');
    if (change === 'dsl_other' && asStrings(decision.affected_items).length === 0) bad('dsl_other 必须列出 affected_items。');
    if (!nonEmptyString(decision.rationale)) bad('architecture_impact 必须有 rationale。');
    if (!nonEmptyString(decision.owner) || asStrings(decision.verification_refs).length === 0) bad('architecture_impact 必须有 owner 与 verification_refs。');
    if (development?.evolution_impact === 'verified_unchanged') out.push(issue('blueprint_view_unchanged_masks_change', base, 'verified_unchanged development 不得产生 architecture_impact 决策。'));
    for (const field of change === 'add_module' ? ['layer'] : change === 'move_module' ? ['from_layer', 'to_layer'] : []) {
      if (layers && nonEmptyString(decision[field]) && !layers.has(decision[field])) bad(`${field}=${decision[field]} 不在当前 DSL outer_layers。`);
    }
    // 退役归位（closure 后从 catalog 删除）是合法终态，只提示核对拼写，不阻断蓝图 / closure 复核。
    if (change === 'retire_module' && admitted?.catalogOk && nonEmptyString(decision.module) && admitted.retired.has(decision.module)) out.push(issue('blueprint_architecture_impact_invalid', base, `retire_module 的 ${decision.module} 已不在 module-catalog：若已按 closure 归位则无需处理，否则核对模块名。`, 'WARN'));
    if (change === 'responsibility_rewrite' && admitted && nonEmptyString(decision.module) && !admitted.modules.has(decision.module)) bad(`responsibility_rewrite 的 ${decision.module} 不是获准模块。`);
  });
  if (projectRoot && admitted && development && isChangedView(development)) {
    if (!admitted.catalogOk) out.push(issue('blueprint_node_module_unresolved', '$.design_views', 'module-catalog 不可读，changed development 节点的模块归属为 unknown；当前切片不得施工，先修复 catalog（catalog-bootstrap）。'));
    // module 缺失由 validateBlueprintViews 报；此处只判获准。
    asRecords(development.nodes).forEach((node, nodeIndex) => {
      if (admitted.catalogOk && nonEmptyString(node.module) && !admitted.modules.has(node.module)) {
        out.push(issue('blueprint_node_module_unadmitted', `$.design_views[development].nodes[${nodeIndex}].module`, `${node.module} 既不在 module-catalog，也没有本蓝图 add_module/move_module/retire_module 决策声明。`));
      }
    });
  }
  return out;
}

export function validateEvolutionDecisions(blueprint: BlueprintRecord, projectRoot?: string, architecture?: ArchitectureDsl | null): BlueprintIssue[] {
  const out: BlueprintIssue[] = [];
  const decisions = asRecords(asRecord(blueprint.decisions_and_gaps)?.decisions);
  const development = asRecords(blueprint.design_views).find(v => v.view_id === 'development');
  const selections = decisions.filter(d => d.kind === 'component_asset_selection');
  for (const decision of decisions) if (decision.asset_resolution !== undefined && decision.kind !== 'component_asset_selection') {
    out.push(issue('blueprint_asset_selection_invalid', `$.decisions_and_gaps.decisions[${decisions.indexOf(decision)}].kind`,
      `${decision.decision_id}: asset_resolution 属于组件选型；kind 应为 component_asset_selection，由设计作者修正后重验。`));
  }
  const admitted = projectRoot ? resolveAdmittedModules(projectRoot, blueprint, architecture) : undefined;
  out.push(...validateArchitectureImpacts(blueprint, development, projectRoot, admitted, architecture));
  let index;
  if (projectRoot) {
    try { index = readComponentIndex(projectRoot); }
    catch (error) { out.push(issue('blueprint_component_index_invalid', '$.decisions_and_gaps', (error as Error).message)); }
  }
  for (const decision of selections) {
    const base = `$.decisions_and_gaps.decisions[${decisions.indexOf(decision)}]`;
    const shape = selectionShapeIssues({ resolution: decision.asset_resolution,
      ...(decision.component_ref === undefined ? {} : { component_ref: decision.component_ref }),
      ...(decision.rationale === undefined ? {} : { rationale: decision.rationale }) });
    for (const message of shape) out.push(issue('blueprint_asset_selection_invalid', base, message));
    const nodeId = /^view:development\/node:(.+)$/.exec(String(decision.target_ref))?.[1];
    const node = asRecords(development?.nodes).find(n => n.node_id === nodeId);
    if (!nodeId || !node || !isBlueprintUiTarget(node)) out.push(issue('blueprint_asset_target_invalid', `${base}.target_ref`, '选型必须指向既有 development UI 节点或承载 UI 施工契约的节点。'));
    else {
      const components = blueprintTargetComponents(node, message => out.push(issue('blueprint_asset_target_invalid', `${base}.target_ref`, message)));
      if (!components.length) out.push(issue('blueprint_asset_target_invalid', `${base}.target_ref`, 'UI 选型目标必须声明实际 file/name；已发现页面与选中写集分别记录。'));
    }
    if (development?.evolution_impact === 'verified_unchanged') out.push(issue('blueprint_view_unchanged_masks_change', base, 'verified_unchanged development 不得产生选型决策。'));
    if (asStrings(decision.verification_refs).length === 0 || !nonEmptyString(decision.owner)) out.push(issue('blueprint_asset_selection_invalid', base, '选型必须有 owner 与 verification_refs。'));
    if (projectRoot) {
      if (!index) out.push(issue('blueprint_asset_index_missing', base, '索引不可用，不得伪造选型。'));
      const indexFile = relComponentIndex(projectRoot), catalogFile = relComponentCatalog(projectRoot);
      const sources = [decision.source_ref, ...asStrings(decision.verification_refs)].filter(nonEmptyString);
      const source = sources.find(ref => [indexFile, catalogFile].includes(ref.split('#')[0]));
      const sourceFile = source?.split('#')[0];
      const fragment = source?.includes('#') ? source.slice(source.indexOf('#') + 1) : undefined;
      if (!sourceFile || fragment && fragment !== decision.component_ref && fragment !== 'components') {
        out.push(issue('blueprint_asset_source_invalid', `${base}.verification_refs`, '选型依据须定位配置的 index/catalog 及实际条目；component_ref 标识所选资产。'));
      }
      else {
        try {
          fs.readFileSync(path.join(projectRoot, sourceFile));
          if (sourceFile === catalogFile && decision.component_ref !== undefined
            && !readComponentCatalog(projectRoot).components.some(card => card.id === decision.component_ref)) {
            out.push(issue('blueprint_asset_source_invalid', `${base}.verification_refs`, '所引用的 catalog 没有该资产条目。'));
          }
        } catch { out.push(issue('blueprint_asset_source_unreadable', `${base}.verification_refs`, `选型实际引用的证据文件不可读：${sourceFile}`)); }
      }
      const asset = index?.components.find(c => c.id === decision.component_ref);
      if (decision.component_ref !== undefined && !asset) out.push(issue('blueprint_asset_ref_missing', `${base}.component_ref`, 'component_ref 不在索引内。'));
      const permission = asset && node ? componentDependencyPermission(projectRoot, String(node.module ?? ''), asset.module, admitted?.declared, architecture) : undefined;
      if (permission?.state === 'forbidden' || permission?.state === 'unresolved') {
        if (!['open_decision', 'blocker'].includes(String(decision.status))) out.push(issue('blueprint_asset_dependency_illegal', base, permission.state === 'unresolved'
          ? `依赖无法核实：${permission.reason}；先补齐模块归属（module-catalog，或本蓝图 add_module 声明）再选型，不得当作许可。`
          : `依赖不合法（${permission.reason}）：换选 > plan 声明下沉 > 交设计 owner 依当前请求授权裁决新边；未批准不得施工。`));
        const gap = asRecords(asRecord(blueprint.decisions_and_gaps)?.gaps).find(g => asStrings(g.verification_refs).includes(`decision:${decision.decision_id}`));
        if (!gap) out.push(issue('blueprint_asset_dependency_gap_missing', base, '不合法或无法核实的依赖必须有带 owner/needed_by 的 gap，verification_refs 引用该 decision。'));
      }
    }
  }
  if (index && development?.evolution_impact === 'changed') {
    for (const component of blueprintUiComponents(blueprint)) {
      const candidates = blueprintComponentDecisions(blueprint, component);
      if (candidates.length !== 1) out.push(issue('blueprint_asset_selection_missing', '$.decisions_and_gaps.decisions',
        `${component.file}#${component.name} 必须对应一个明确的选型决定（当前 ${candidates.length}）；可由所属节点的一条决定覆盖多个组件。`));
      else {
        const selection = asRecord(component.asset_selection);
        if (selection && (selection.resolution !== candidates[0].asset_resolution || selection.component_ref !== candidates[0].component_ref)) {
          out.push(issue('blueprint_asset_selection_invalid', '$.design_views[development]',
            `${component.file}#${component.name} 的施工选型与 decision:${candidates[0].decision_id} 冲突，回设计方统一结论。`));
        }
      }
    }
    for (const node of asRecords(development.nodes).filter(isUiComponent)) {
      const target = `view:development/node:${node.node_id}`;
      if (selections.filter(d => d.target_ref === target).length !== 1) out.push(issue('blueprint_asset_selection_missing', '$.decisions_and_gaps.decisions', `${target} 必须有且仅有一个组件选型决策。`));
    }
  }
  decisions.forEach((decision, index) => {
    if (decision.kind !== 'evolution_candidate') return;
    const base = `$.decisions_and_gaps.decisions[${index}]`;
    if (asStrings(decision.variation_evidence).length === 0) {
      out.push(issue('blueprint_evolution_candidate_evidence_missing', `${base}.variation_evidence`, '无变化证据的候选不得进入决策卡。'));
    }
    for (const field of ['impact', 'stable_contract', 'provider', 'consumer', 'binding_time', 'owner', 'failure_semantics', 'human_decision']) {
      if (!nonEmptyString(decision[field])) out.push(issue('blueprint_evolution_decision_incomplete', `${base}.${field}`, `演进决策卡缺 ${field}。`));
    }
    if (!['establish_seam', 'keep_direct'].includes(String(decision.human_decision))) {
      out.push(issue('blueprint_evolution_human_decision_invalid', `${base}.human_decision`, 'human_decision 只能是 establish_seam 或 keep_direct。'));
    }
    if (asStrings(decision.tests).length === 0) {
      out.push(issue('blueprint_evolution_decision_incomplete', `${base}.tests`, '演进决策卡必须有验证。'));
    }
    if (decision.human_decision === 'keep_direct' && !nonEmptyString(decision.reextract_condition)) {
      out.push(issue('blueprint_evolution_reextract_condition_missing', `${base}.reextract_condition`, '保持直接实现时必须记录再提取条件。'));
    }
    if (decision.human_decision === 'establish_seam') {
      const proofs = asRecord(decision.closure_proofs);
      const requiredProofs = ['contract_compatibility', 'provider_replacement', 'absence_failure', 'consumer_no_bypass'];
      const proofRefs = requiredProofs.map(proof => String(proofs?.[proof] ?? '')).filter(Boolean);
      if (!proofs || requiredProofs.some(proof => !nonEmptyString(proofs[proof]))) {
        out.push(issue('blueprint_evolution_closure_proofs_incomplete', `${base}.closure_proofs`, 'establish_seam 必须为 contract compatibility、Provider replacement、absence/failure、consumer no-bypass 各绑定一个精确证明引用。'));
      } else if (new Set(proofRefs).size !== requiredProofs.length) {
        out.push(issue('blueprint_evolution_closure_proofs_aliased', `${base}.closure_proofs`, '四项接缝证明必须使用四个独立 identity，不得复用同一引用自证。'));
      } else if (proofRefs.some(ref => !asStrings(decision.tests).includes(ref))) {
        out.push(issue('blueprint_evolution_closure_proof_not_tested', `${base}.closure_proofs`, '每个接缝证明 identity 必须同时出现在 decision.tests，不能用源码字符串或无关文件替代。'));
      }
    }
    const namespace = String(decision.namespace ?? 'host_design');
    if (namespace !== 'host_design') {
      out.push(issue('blueprint_host_seam_namespace_violation', `${base}.namespace`, '宿主演进接缝只属于 host_design，不得进入 Maison provider/goal/CU namespace。'));
    }
  });
  return out;
}
