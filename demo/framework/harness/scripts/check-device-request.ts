import { checkRequestTests } from './utils/request-phase';
import type { PhaseChecker } from './utils/types';

const checker: PhaseChecker = {
  phase: 'testing',
  subjects: ['request'],
  check(ctx) {
    if (ctx.subject !== 'request') throw new Error('设备测试需要具名请求');
    return checkRequestTests(ctx);
  },
};

export default checker;
