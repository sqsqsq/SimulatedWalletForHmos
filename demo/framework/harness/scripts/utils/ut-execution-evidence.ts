import * as fs from 'fs';
import * as path from 'path';
import type { CheckResult } from './types';
import { validateProjectRelativePath } from './project-relative-path';
import { sha256File } from './evidence-bytes';

/** Project exact native case observations into the existing file#check evidence contract. */
export function executedUtChecks(
  projectRoot: string,
  candidates: readonly { path: string; test: string }[],
  passed: readonly { suite: string; test: string }[],
  executionOriginals: readonly string[] = [],
): CheckResult[] {
  const originals = executionOriginals.flatMap(file => {
    try {
      const relative = validateProjectRelativePath(projectRoot, path.isAbsolute(file) ? path.relative(projectRoot, file) : file, 'native UT original');
      const sha256 = sha256File(path.resolve(projectRoot, relative));
      return sha256 ? [{ path: relative, role: 'artifact', exists: true, sha256 }] : [];
    } catch { return []; }
  });
  return [...new Set(passed.map(item => item.test))].flatMap(test => {
    const matches = [...new Map(candidates.filter(candidate => candidate.test === test).map(candidate => [candidate.path, candidate])).values()];
    if (matches.length !== 1) return [];
    try {
      const file = validateProjectRelativePath(projectRoot, matches[0].path, 'executed UT source');
      if (!fs.readFileSync(path.resolve(projectRoot, file), 'utf8').includes(test)) return [];
      return [{ id: test, category: 'traceability', severity: 'MINOR', status: 'PASS',
        description: 'Native UT case execution', details: `Native runner reported PASS: ${test}`,
        affected_files: [file], ...(originals.length && originals.length === executionOriginals.length
          ? { structured: { source_attempt_dependencies: originals } } : {}) } as CheckResult];
    } catch { return []; }
  });
}
