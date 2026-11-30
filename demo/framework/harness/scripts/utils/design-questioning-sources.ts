import * as path from 'path';
import { featuresDirPath, resolveFeatureArtifact } from '../../config';
import { blueprintSourceRefFiles } from './blueprint-skill-projection';
import { asRecord, type BlueprintRecord } from './component-blueprint-model';
import { extractHeadings, extractTables, getSectionContent } from './markdown-parser';
import { readPhaseRecoveryFile } from './phase-write-boundary';

/** Show prior source locators for things that the current design explicitly names or cites. */
export function predecessorQuestioningSources(projectRoot: string, feature: string, blueprint: BlueprintRecord,
  requirement: string | undefined, requirementSources: readonly string[] = [], mode: 'locations' | 'excerpts' = 'excerpts'): { instruction: string; files: string[] } | undefined {
  const read = (file: string) => {
    try { return readPhaseRecoveryFile(projectRoot, file).bytes?.toString('utf8'); }
    catch { return undefined; }
  };
  const currentText = [requirement, ...requirementSources.flatMap(ref => {
    const file = path.resolve(projectRoot, ref.split('#')[0]);
    return /\.(?:md|txt)$/i.test(file) ? [read(file)] : [];
  })].filter(Boolean).join('\n');
  const background = asRecord(blueprint.review_summary)?.background;
  const names = new Set<string>();
  for (const text of [currentText, background]) if (typeof text === 'string') {
    const mentions = /(?:上一轮(?:需求)?|上一个需求|上一需求|前序(?:需求|\s*Feature)?|\b(?:prior|previous)\s+feature)\s*[:：]?\s*[`（(]?([A-Za-z0-9][A-Za-z0-9._-]*)/gi;
    for (const match of text.matchAll(mentions)) names.add(match[1]);
  }
  const features = featuresDirPath(projectRoot);
  const isCurrent = (id: string) => process.platform === 'win32' ? id.toLowerCase() === feature.toLowerCase() : id === feature;
  const referencedFeature = (file: string) => {
    const [id, child] = path.relative(features, path.resolve(projectRoot, file.split('#')[0])).split(path.sep);
    return child && /^[A-Za-z0-9][A-Za-z0-9._-]*$/.test(id) && !isCurrent(id) ? id : undefined;
  };
  for (const file of blueprintSourceRefFiles(projectRoot, blueprint, true, ref => !!referencedFeature(ref))) names.add(referencedFeature(file)!);

  const files: string[] = [];
  const lines: string[] = [];
  let quoteBudget = 6;
  for (const id of names) try {
    if (isCurrent(id)) continue;
    const spec = resolveFeatureArtifact(projectRoot, id, 'spec.md');
    const original = spec.exists ? read(spec.actualPath) : undefined;
    if (!original) continue;
    const relative = path.relative(projectRoot, spec.actualPath).replace(/\\/g, '/');
    files.push(spec.actualPath);
    lines.push(`- ${id} 正式 spec · ${relative}`);
    const heading = extractHeadings(original).find(entry => entry.text.includes('术语映射表'));
    const section = getSectionContent(original, '术语映射表');
    const table = section && extractTables(section)[0];
    if (!heading || !table || !table.headers[0]?.includes('术语')) continue;
    const originalLines = original.split(/\r?\n/);
    for (const [index, row] of table.rows.entries()) {
      if (quoteBudget === 0) break;
      const term = row[0]?.trim().replace(/^`(.+)`$/, '$1');
      if (!term || /^\{.*\}$/.test(term) || !currentText.includes(term)) continue;
      const line = heading.lineNumber + table.lineNumber + index + 2;
      const text = originalLines[line - 1].trim();
      const location = `  - ${relative}#L${line}`;
      lines.push(mode === 'locations' ? location : `${location} · ${text.length > 240 ? text.slice(0, 240) + '…' : text}`);
      quoteBudget--;
    }
  } catch { /* A missing or unusable optional source leaves the regular review inputs in place. */ }
  return lines.length ? { files, instruction: ['## 已具名的前序来源',
    mode === 'locations' ? '以下位置只供核源阶段按需读取。用本轮原始需求和宿主事实判断适用条件及行为。'
      : '以下位置与原文行供识别已有对象。用本轮原始需求和宿主事实判断适用条件及行为。', ...lines].join('\n') } : undefined;
}
