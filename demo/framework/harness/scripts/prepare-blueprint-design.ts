import minimist from 'minimist';
import * as path from 'path';
import { detectRepoLayout } from '../repo-layout';
import { materializeBlueprintSkillInputs } from './utils/blueprint-skill-projection';
import { changeUnitQuestioningPlanHandoff } from './utils/design-questioning-construction';

function prepareBlueprintDesignResult(args: string[]) {
  const argv = minimist(args, { string: ['feature', 'project-root', 'framework-root', 'phase'] });
  if (!argv.feature) throw new Error('required: --feature <canonical CU feature id>');
  const phase = argv.phase;
  if (phase !== undefined && phase !== 'spec' && phase !== 'plan') throw new Error('--phase must be spec or plan');
  const layout = detectRepoLayout(__dirname);
  const projectRoot = argv['project-root'] ? path.resolve(argv['project-root']) : layout.projectRoot;
  const written = materializeBlueprintSkillInputs(projectRoot, argv.feature,
    argv['framework-root'] ? path.resolve(argv['framework-root']) : layout.frameworkRoot, undefined, phase);
  const handoff = phase === 'plan' ? changeUnitQuestioningPlanHandoff(projectRoot, argv.feature) : [];
  return { written, ...(handoff.length ? { questioning_plan_handoff: handoff } : {}) };
}
export function prepareBlueprintDesign(args: string[]): string[] { return prepareBlueprintDesignResult(args).written; }
if (require.main === module) {
  try { console.log(JSON.stringify(prepareBlueprintDesignResult(process.argv.slice(2)))); }
  catch (error) { console.error(String(error)); process.exitCode = 1; }
}
