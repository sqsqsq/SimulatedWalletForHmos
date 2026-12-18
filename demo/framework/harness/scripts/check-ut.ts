import type { CheckResult, PhaseChecker } from './utils/types';

const checker: PhaseChecker = {
  phase: 'ut',
  subjects: ['request'],
  async check(ctx): Promise<CheckResult[]> {
    if (ctx.subject !== 'request') throw new Error('ut requires a named request');
    return (require('./utils/request-phase') as typeof import('./utils/request-phase')).checkRequestTests(ctx);
  },
};

export default checker;
