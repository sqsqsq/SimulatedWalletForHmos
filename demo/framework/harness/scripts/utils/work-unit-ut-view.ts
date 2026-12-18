import { createHash } from 'node:crypto';
import * as fs from 'node:fs';
import { resolveProbeFrameworkRoot } from '../../repo-layout';
import { realProjectPath } from './project-relative-path';
import { workUnitToolCurrent, type WorkUnitToolObservation } from './work-unit-tools';

function caseText(value: unknown): string {
  return typeof value === 'string' ? value.replace(/\s+/gu, ' ').trim() : '';
}

/** Index the named cases present in signed native results. The verifier chooses the relevant cases. */
export function renderUtCaseLocations(projectRoot: string, tool: WorkUnitToolObservation): string {
  if (tool.operation !== 'ut' || !tool.executed || !tool.observations?.length
    || !workUnitToolCurrent(projectRoot, resolveProbeFrameworkRoot(projectRoot), tool, false)) return '';

  const signed = new Map(tool.evidence.map(ref => [ref.path, ref.sha256]));
  const sections: string[] = [];
  for (const ref of tool.observations) {
    if (!/\.json$/iu.test(ref.path) || signed.get(ref.path) !== ref.sha256) continue;
    try {
      const file = realProjectPath(projectRoot, ref.path, 'UT 原件');
      const bytes = fs.readFileSync(file);
      if (createHash('sha256').update(bytes).digest('hex') !== ref.sha256) continue;
      const result = JSON.parse(bytes.toString('utf8'))?.testResult;
      const summary = result?.native_summary;
      const counts = summary && [summary.total, summary.passed, summary.failure, summary.error]
        .every(value => Number.isSafeInteger(value) && value >= 0)
        ? `  #/testResult/native_summary 原生汇总 total=${summary.total}，Pass=${summary.passed}，Failure=${summary.failure}，Error=${summary.error}` : '';
      const cases = ['passed_tests', 'failures'].flatMap(key => {
        const rows: unknown = result?.[key];
        if (!Array.isArray(rows)) return [];
        return rows.flatMap((row, index) => {
          const test = caseText(row?.test);
          const named = test && test !== '<unknown>';
          const code = Number.isSafeInteger(row?.status_code) ? `终态码 ${row.status_code}` : '';
          if (!named && (key === 'passed_tests' || !code)) return [];
          const suite = caseText(row.suite);
          const locator = `#/testResult/${key}/${index}`;
          const title = `  ${locator} ${suite ? suite + ' / ' : ''}${named ? test : '未能定位用例名'}`;
          if (key === 'passed_tests') return [title];
          const raw = caseText(row.stream);
          const short = raw.length > 180 ? raw.slice(0, 180) + '…' : raw;
          const notes = [code, short ? `${short}（${locator}/stream）` : '',
            caseText(row.message) ? `栈见 ${locator}/message` : ''].filter(Boolean);
          return [`${title}。${notes.join('。')}`];
        });
      });
      if (counts || cases.length) sections.push(ref.path, ...(counts ? [counts] : []), ...cases);
    } catch { /* Missing or unreadable originals have no locator to display. */ }
  }
  return sections.length ? ['UT 具名用例索引。文件路径与下方 JSON Pointer 可合并引用。按承诺核对相应用例的实际结果。', ...sections].join('\n') : '';
}
