#!/usr/bin/env node

import * as path from 'path';
import * as fs from 'fs';
import minimist from 'minimist';
import { featureFilePath } from '../config';
import { resolveProbeFrameworkRoot } from '../repo-layout';
import { isInitialDesignManifest, loadGoalRunManifestFromRun } from './utils/goal-manifest';
import { findInitialDesignRun, projectInitialDesignDelivery } from './utils/initial-design-delivery';
import { assessFeature as assessFeatureCompletion } from './utils/feature-assessment';

export function parseAssessCliArgs(args: string[]): ReturnType<typeof minimist> {
  return minimist(args, {
    string: ['feature', 'project-root', 'framework-root', 'goal-end', 'mode', 'through-phase', 'run-id', 'attempt-id'],
    boolean: ['write'],
    default: { write: false },
  });
}

function main(): void {
  const argv = parseAssessCliArgs(process.argv.slice(2));
  const feature = String(argv.feature ?? '').trim();
  if (!feature) {
    console.error('用法: assess.ts --feature <slug> [--project-root <path>] [--run-id <id>]');
    process.exitCode = 2;
    return;
  }
  const projectRoot = path.resolve(String(argv['project-root'] ?? process.cwd()));
  const frameworkRoot = argv['framework-root']
    ? path.resolve(String(argv['framework-root']))
    : undefined;
  if (argv.write) throw new Error('assess 只读展示当前原件。使用原 Goal 的 --next 继续。');
  const runId = argv['run-id'] ? String(argv['run-id']) : undefined;
  const manifest = runId
    ? fs.existsSync(featureFilePath(projectRoot, feature, `goal-runs/${runId}/manifest.json`))
      ? loadGoalRunManifestFromRun(projectRoot, runId, { feature }) : undefined
    : findInitialDesignRun({ projectRoot, feature }) ?? undefined;
  if (manifest && isInitialDesignManifest(manifest)) {
    console.log(JSON.stringify(projectInitialDesignDelivery({ projectRoot,
      frameworkRoot: frameworkRoot ?? resolveProbeFrameworkRoot(projectRoot, path.resolve(__dirname, '..')), manifest }), null, 2));
    return;
  }
  const a = assessFeatureCompletion(projectRoot, feature, { frameworkRoot, runId });
  console.log(JSON.stringify({ feature, complete: a.complete, current_disposition: a.currentDisposition,
    record: a.record, uncovered: a.obligations.filter(o => o.status === 'uncovered'), blocking: a.blocking }, null, 2));
}

if (require.main === module) {
  try {
    main();
  } catch (error) {
    console.error(`[assess] ${(error as Error).message}`);
    process.exitCode = 1;
  }
}
