import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import { featurePhaseReportsDir } from '../../config';
import { isInsideProjectRoot, realProjectPath } from './project-relative-path';
import { requestProtectedPaths } from './capability-resolution-entry-input';

/** The design request's known requirement, if it is bound to one. */
export function designRequestOwner(designRequestFile: string): string | undefined {
  try {
    const owner = (JSON.parse(fs.readFileSync(designRequestFile, 'utf8')) as { blueprint?: { ref?: { blueprint_id?: unknown } } }).blueprint?.ref?.blueprint_id;
    return typeof owner === 'string' && owner ? owner : undefined;
  } catch { return undefined; }
}

/**
 * A named step of a design-bound request writes beside its requirement (plan 4688c97d §6); one directory per request
 * keeps repeated runs of the same request in place. Without a known requirement it keeps its own request directory.
 */
export function namedStepReportDir(projectRoot: string, designRequestFile: string, phase: string): string {
  const owner = designRequestOwner(designRequestFile);
  const designDir = path.dirname(path.resolve(projectRoot, designRequestFile));
  if (!owner) return path.join(designDir, phase);
  const id = crypto.createHash('sha256').update(path.relative(projectRoot, designDir).split(path.sep).join('/')).digest('hex').slice(0, 12);
  return path.join(featurePhaseReportsDir(projectRoot, owner, phase), `request-${id}`);
}

/** Only an execution directory strictly inside the owner's own step reports may sit in a Feature tree. */
export function ownedStepReportDir(projectRoot: string, dir: string, owner: string | undefined, phase: string): boolean {
  if (!owner) return false;
  const root = featurePhaseReportsDir(projectRoot, owner, phase);
  return path.resolve(dir) !== path.resolve(root) && isInsideProjectRoot(root, dir);
}

/** Exactly the execution directory the runner chose for the work-unit tool process now running. */
export function isSignedToolReportDir(projectRoot: string, dir: string, phase: string): boolean {
  try {
    const { feature, runId, invokeId } = JSON.parse(process.env.MAISON_WORK_UNIT_TOOL ?? 'null') ?? {};
    if (typeof feature !== 'string' || typeof runId !== 'string' || typeof invokeId !== 'string' || !/^[\w.-]+$/.test(invokeId)) return false;
    const { workUnitToolDir } = require('./work-unit-tools') as typeof import('./work-unit-tools');
    return path.resolve(dir) === path.resolve(workUnitToolDir(projectRoot, feature, runId, phase, invokeId));
  } catch { return false; }
}

/** 独立操作与 request 使用同一宿主写边界；只有已解析归属的具体阶段输出可进入其所属 Feature 报告目录。 */
export function standaloneReportDir(projectRoot: string, frameworkRoot: string, requested: string, owned?: { feature?: string; phase: string }): string {
  const dir = realProjectPath(projectRoot, requested, 'report-dir');
  if (owned && (ownedStepReportDir(projectRoot, dir, owned.feature, owned.phase) || isSignedToolReportDir(projectRoot, dir, owned.phase))) return dir;
  if (path.resolve(dir) === path.resolve(projectRoot)
    || requestProtectedPaths(projectRoot, frameworkRoot).some(root => isInsideProjectRoot(root, dir))) {
    throw new Error('report-dir 必须是宿主内独立目录，不能写入 framework、.git 或 Feature 证据目录');
  }
  return dir;
}
