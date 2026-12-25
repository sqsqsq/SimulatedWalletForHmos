/**
 * 企业对接脚本（`<ext>/devops/adapters/scripts/`）在场检查：每种用途只看要用的文件在不在。
 * 不解析脚本内容，不执行脚本，不要求凭据。文件在只说明装上了，能不能用以实际取件、归档、恢复的结果为准。
 */
import { lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const PURPOSE_FILES = {
  fetch: ['story.js', 'token.js'],
  archive: ['archive.js', 'token.js'],
  restore: ['restore.js', 'token.js'],
};

function presence(file) {
  const st = lstatSync(file, { throwIfNoEntry: false });
  if (!st) return 'missing';
  if (!st.isFile()) return 'invalid_type';
  return readFileSync(file, 'utf8').trim() ? 'present' : 'empty';
}

/** 逐用途返回 `ready`、有问题的文件和一句说明。 */
export function adapterFiles(pluginDir) {
  const dir = join(pluginDir, 'adapters', 'scripts');
  return Object.fromEntries(Object.entries(PURPOSE_FILES).map(([purpose, names]) => {
    const problems = names.map(name => ({ file: `adapters/scripts/${name}`, state: presence(join(dir, name)) })).filter(p => p.state !== 'present');
    return [purpose, {
      ready: !problems.length,
      problems,
      note: problems.length ? `缺对接文件：${problems.map(p => `${p.file}（${p.state}）`).join('、')}` : '文件在，未在真实环境核过',
    }];
  }));
}
