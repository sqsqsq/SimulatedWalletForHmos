import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { managedArchive } from '../../skills/story/scripts/core/publish.mjs';

export default async function archive(input) {
  try {
    return await managedArchive(input);
  } catch (error) {
    if (error?.preSend === true && typeof error.reason === 'string') {
      return {
        status: 'waiting',
        reason: error.reason,
        unlock_condition: String(error.message || '发送前条件未满足，未发出写入。'),
      };
    }
    if (['adapter_missing', 'adapter_load_failed'].includes(error?.reason)) {
      return {
        status: 'waiting',
        reason: error.reason,
        unlock_condition: '目标环境渠道适配器不可用；请先修复环境适配器后再按原操作核对远端原件，保留现状且不重复发送。',
      };
    }
    return {
      status: 'waiting',
      reason: 'write_state_unknown',
      unlock_condition: '请核对原请求、渠道操作记录与回执位置，保留现状，不重复发送。',
    };
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  console.log(JSON.stringify(await archive(JSON.parse(fs.readFileSync(0, 'utf8')))));
}
