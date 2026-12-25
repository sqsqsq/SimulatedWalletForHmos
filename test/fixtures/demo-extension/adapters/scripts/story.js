/**
 * story.js — 需求系统对接的命令入口（本地替身，部署环境各自实现）。
 *
 *   node story.js fetch <AR单号> [--project-root <abs>] (--batch-dir <批次目录> | --out <取材批次目录>) [--delivered-body <摘要>]
 *
 * 只读取回本单关联的 AR / SR / RR 正文、评审回稿与附件。归档和恢复由通用层直接调用同目录的 `archive.js`、`restore.js`，
 * 没有单独的命令：写平台之前要核稿件、版本和用户确认，这些只有通用层知道。
 *
 *   --batch-dir       只写本批
 *   --out             写取材批次，另把取回情况记进 `AR/story-src/fetched.json`，评审件放进 `inbox/review/<同一批次>/`
 *   --delivered-body  以前归档到平台的最后一版正文摘要。给了它，本单正文按交付回流处理，不当材料
 *
 * 日志走 stderr，执行完 stdout 最后一行是单行 JSON：
 *   {"mode":"fetch","reqNo":"…","out":"…","parentNo":"SR…","rrNo":"RR…","fetched":3,"failed":0,"items":[…],"remote_scope":{…},"success":true}
 *   `items[].status` 为 fetched / same / absent / failed。`remote_scope` 是平台现状，见 `archive.js` 的 `readRemoteScope`。
 * 参数错只写 stderr，退出码 1，不写 JSON。没有凭据、查无此单或有件读取失败时写 `success:false`，退出码 1。
 *
 * 作为模块加载时只给 identify()：看单号就知道归不归企业系统，不要求其他渠道文件完好，加载本身没有任何动作。
 */
'use strict';
const path = require('node:path');

/** 只看单号文本。不联网、不取凭据、不读工程、不写文件。 */
function identify(locator) {
  const id = String(locator ?? '').trim();
  if (!/^AR[A-Za-z0-9._-]*$/.test(id)) return { system: false };
  return { system: true, ticket: id, relations: [{ role: 'SR', label: '系统设计' }, { role: 'RR', label: '产品需求' }] };
}

const USAGE = '用法：node story.js fetch <AR单号> [--project-root <abs>] (--batch-dir <批次目录> | --out <取材批次目录>) [--delivered-body <摘要>]';

function usageError(reason) {
  console.error(`[story.js] ${reason}\n${USAGE}`);
  process.exit(1);
}

function option(name) {
  const at = process.argv.indexOf(name);
  return at >= 0 ? process.argv[at + 1] : undefined;
}

const [mode, reqNo, extra] = process.argv.slice(2);

async function main() {
  if (mode !== 'fetch') usageError(`不认识的命令：${mode ?? '（缺）'}`);
  if (!reqNo) usageError('缺单号');
  if (extra && !extra.startsWith('--')) usageError('不接受多余的位置参数。凭据由同目录 token.js 在进程内解析');
  if (!identify(reqNo).system) usageError(`${reqNo} 是本地需求，没有挂在需求系统上，不访问系统。本地需求的材料由人直接放进 inbox/`);
  const batch = option('--batch-dir'), out = batch || option('--out');
  if (!out || (batch && option('--out'))) usageError('--batch-dir 与 --out 二者只选一项');
  const { fetchUpstream } = require('./fetch');
  const { PROJECT_ROOT } = require('./dirs');
  require('./mcp').accessToken();
  return fetchUpstream(reqNo, { outDir: path.resolve(PROJECT_ROOT, out), batchOnly: !!batch, deliveredBody: option('--delivered-body') ?? null });
}

module.exports = { identify };

if (require.main === module) {
  main()
    .then((result) => {
      console.log(JSON.stringify({ mode, reqNo, ...result, success: !result.failed }));
      if (result.failed) process.exitCode = 1;
    })
    .catch((e) => {
      console.error(`[story.js] ${e.message}`);
      console.log(JSON.stringify({ mode, reqNo, success: false, ...(e.code ? { reason: e.code } : {}), error: e.message }));
      process.exitCode = 1;
    });
}
