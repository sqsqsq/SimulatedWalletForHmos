import { loadFrameworkConfig, getOuterLayerIds } from '../../config';
import { AstAnalyzer, type FileAnalysis } from './ast-analyzer';
import type { CheckContext, CheckResult } from './types';

export function checkLayerCompliance(ctx: Pick<CheckContext, 'projectRoot' | 'phaseRule'>, analyses: FileAnalysis[]): CheckResult[] {
  const cfg = loadFrameworkConfig(ctx.projectRoot);
  const analyzer = new AstAnalyzer(ctx.projectRoot, cfg.architecture);
  const violations: Array<{ file: string; msg: string }> = [];

  for (const a of analyses) {
    for (const v of analyzer.checkInternalLayerCompliance(a)) {
      violations.push({ file: v.file, msg: v.message });
    }
  }

  if (violations.length === 0) {
    return [{ id: 'layer_compliance', category: 'structure', description: ctx.phaseRule.structure_checks?.layer_compliance?.description?.trim() ?? 'layer_compliance', severity: 'BLOCKER', status: analyses.length > 0 ? 'PASS' : 'SKIP', details: analyses.length > 0 ? `${analyses.length} 个文件均符合模块内分层规则。` : '无可分析的宿主源码文件（按 profile 源码后缀、实际 diff 与可读定位线索选择）。' }];
  }

  // 按 DSL 顺序给出依赖方向提示：[shared → data → domain → presentation] 之类
  const innerLayers = cfg.architecture.module_inner_layers;
  const directionHint = innerLayers.length > 1
    ? `依赖方向：${[...innerLayers].reverse().join(' → ')}（索引大的层可依赖索引小的，反之禁止）`
    : `内层仅 ${innerLayers[0]}，无需跨层依赖。`;

  return [{
    id: 'layer_compliance', category: 'structure',
    description: ctx.phaseRule.structure_checks?.layer_compliance?.description?.trim() ?? 'layer_compliance',
    severity: 'BLOCKER', status: 'FAIL',
    details: `${violations.length} 处分层违规：\n${violations.slice(0, 10).map(v => `  - ${v.msg}`).join('\n')}${violations.length > 10 ? `\n  ... 还有 ${violations.length - 10} 处` : ''}`,
    affected_files: [...new Set(violations.map(v => v.file))],
    suggestion: directionHint,
  }];
}

export function checkInterModuleDependency(ctx: Pick<CheckContext, 'projectRoot' | 'phaseRule'>, analyses: FileAnalysis[]): CheckResult[] {
  const cfg = loadFrameworkConfig(ctx.projectRoot);
  const analyzer = new AstAnalyzer(ctx.projectRoot, cfg.architecture);
  const violations: Array<{ file: string; msg: string }> = [];

  for (const a of analyses) {
    for (const v of analyzer.checkArchLayerCompliance(a)) {
      violations.push({ file: v.file, msg: v.message });
    }
  }

  const unresolved = analyses.flatMap(a => a.imports.filter(imp => imp.unresolved)
    .map(imp => `${a.filePath}:${imp.lineNumber} ${imp.modulePath}`));
  if (violations.length === 0 && unresolved.length) {
    return [{ id: 'inter_module_dependency', category: 'structure', description: ctx.phaseRule.structure_checks?.inter_module_dependency?.description?.trim() ?? 'inter_module_dependency',
      severity: 'BLOCKER', status: 'WARN', details: `静态导入目标未解析，不能证明跨模块出口合规：\n${unresolved.join('\n')}`,
      suggestion: '按现有 catalog/config 核对别名或动态目标，并补本请求的真实依赖验证。' }];
  }
  if (violations.length === 0) {
    return [{ id: 'inter_module_dependency', category: 'structure', description: ctx.phaseRule.structure_checks?.inter_module_dependency?.description?.trim() ?? 'inter_module_dependency', severity: 'BLOCKER', status: analyses.length > 0 ? 'PASS' : 'SKIP', details: analyses.length > 0 ? `${analyses.length} 个文件均符合分层依赖规则。` : '无可分析的宿主源码文件（按 profile 源码后缀、实际 diff 与可读定位线索选择）。' }];
  }

  const outerIds = getOuterLayerIds(cfg.architecture);
  const directionHint = outerIds.length > 0
    ? `依赖方向由 framework.config.json 的 architecture.outer_layers[].can_depend_on 决定，当前 outer layers：${outerIds.join(' / ')}。`
    : '未在 architecture.outer_layers 中声明任何层。';

  return [{
    id: 'inter_module_dependency', category: 'structure',
    description: ctx.phaseRule.structure_checks?.inter_module_dependency?.description?.trim() ?? 'inter_module_dependency',
    severity: 'BLOCKER', status: 'FAIL',
    details: `${violations.length} 处跨模块依赖违规：\n${violations.slice(0, 10).map(v => `  - ${v.msg}`).join('\n')}${violations.length > 10 ? `\n  ... 还有 ${violations.length - 10} 处` : ''}`,
    affected_files: [...new Set(violations.map(v => v.file))],
    suggestion: directionHint,
  }];
}

/** Check the real source files selected by the engineering request. */
export function checkArchitectureFiles(projectRoot: string, files: string[], phaseRule: CheckContext['phaseRule']): CheckResult[] {
  const analyses = new AstAnalyzer(projectRoot).analyzeFiles(files.filter(file => /\.(?:ets|[cm]?[jt]sx?)$/.test(file)));
  const context = { projectRoot, phaseRule };
  return [...checkLayerCompliance(context, analyses), ...checkInterModuleDependency(context, analyses)];
}
