/**
 * story.js — /story 需求系统对接的公共 CLI 入口（本仓为本地替身；部署环境各自实现入口及其内部模块）
 *
 * 分层：
 *   story.js（入口：参数解析 → 校验 → 分发）
 *     ├─ fetch.js    fetch（fetchUpstream 只读取回本单关联的 AR / SR / RR 正文、评审回稿与附件）
 *     ├─ archive.js  archive（archiveOne，交付集合逐件写入并读回）
 *     └─ restore.js  restore（restoreOne，照取材回执里的恢复准备写回那次覆盖前的正文）
 *   mcp.js（需求系统访问层）  dirs.js（路径）  token.js（取 token，独立入口）
 *
 * 命令接口（目标仓对接入口，凭据由同目录 token.js 在进程内解析，不经命令行传密钥）：
 *   node story.js <archive|restore|fetch> <AR单号> [--project-root <abs>] [--out <取材批次目录> | --batch-dir <批次目录>]
 *
 *   人类可读日志走 stderr；命令执行完 stdout 最后一行是单行 JSON：
 *   archive → {"mode":"archive","reqNo":"...","archived":true,"backupPath":"...","verified":true,
 *              "items":[...],"success":true}
 *             AR/story.md 写成系统正文、系统要求时的 blueprint/component-blueprint.review.md（设计参考）传为附件，逐件读回，
 *             读回记进 AR/story-src/fetched.json；交付哪几件照回执里发布前核对记下的 delivery；覆盖前系统正文备份到需求目录 `.backups/cloud/`。
 *   restore → {"mode":"restore","reqNo":"...","restored":true,"verified":true,"success":true}
 *             照取材回执里的恢复准备（`restore`）把那次覆盖前的备份写回系统正文并读回；没有准备、远端在准备之后变了或读回不一致即失败。
 *   fetch --batch-dir 仅写本批。fetch --out 供更新读取，登记取回与评审回流。
 *   fetch   → {"mode":"fetch","reqNo":"...","out":"...","parentNo":"SR...","rrNo":"RR...","fetched":3,"failed":0,
 *              "items":[...],"success":true}
 *             只读取材，起单与 update 都用它：上游正文写进 --out（必填，本单来源收件箱下的取材批次），
 *             批次回执 .receipt.json 逐件给角色、单号与标题；发布过的本单正文按交付回流件、评审回稿、评审记录附件
 *             与设计参考附件按评审输入写进 inbox/review/<同一批次>/（该批次另有回执，失败与系统上没有的件也逐件记）；
 *             外部当前状态写 AR/story-src/fetched.json（含当次评审批次 review_out）；items[].status 为 fetched / same / absent / failed。
 *             系统上查无此单即失败；有 failed 时 success 为 false、退出码非 0。一个业务文件都不写。
 *
 *   两层错误：
 *   - 参数错（缺命令、缺单号、多余位置参数、单号不是 AR 开头、fetch 缺 --out/--batch-dir）→ 用法与原因写 stderr，
 *     退出码 1，**不写 stdout JSON**。只有 AR 开头的单挂在需求系统上，其余是本地需求，
 *     在访问系统之前就在这里失败。
 *   - 凭据缺失或命令执行出错 → 写 {"mode":"...","reqNo":"...","success":false,"error":"..."}，退出码 1。
 *
 * 凭据由同目录 token.js 在进程内解析，不接受命令行位置密钥参数。
 */
'use strict';
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { fetchUpstream } = require('./fetch');
const { archiveOne } = require('./archive');
const { restoreOne } = require('./restore');
const { PROJECT_ROOT } = require('./dirs');

const USAGE = '用法：node story.js <archive|restore|fetch> <AR单号> '
  + '[--project-root <abs>] [--out <取材批次目录> | --batch-dir <批次目录>]';
const MODES = ['archive', 'restore', 'fetch'];

function resolveAdapterToken() {
  const tokScript = path.join(__dirname, 'token.js');
  if (!fs.existsSync(tokScript)) return null;
  const r = spawnSync(process.execPath, [tokScript], {
    cwd: fs.existsSync(PROJECT_ROOT) ? PROJECT_ROOT : __dirname,
    encoding: 'utf8',
    timeout: 30000,
  });
  const out = String(r.stdout || '').trim().split(/\r?\n/)[0]?.trim();
  return r.status === 0 && out ? out : null;
}

function usageError(reason) {
  console.error(`[story.js] ${reason}\n${USAGE}`);
  process.exit(1);
}

function option(name) {
  const at = process.argv.indexOf(name);
  return at >= 0 ? process.argv[at + 1] : undefined;
}

const [mode, reqNo, maybeExtra] = process.argv.slice(2);

async function main() {
  if (!MODES.includes(mode)) usageError(`不认识的命令：${mode ?? '（缺）'}`);
  if (!reqNo) usageError('缺单号');
  if (maybeExtra && !maybeExtra.startsWith('--')) {
    usageError('不接受位置密钥或多余位置参数；凭据由同目录 token.js 在进程内解析');
  }
  if (!reqNo.startsWith('AR')) {
    usageError(`${reqNo} 是本地需求：只有 AR 开头的需求挂在需求系统上，${mode} 不适用（不访问系统）。`
      + '本地需求的材料由人直接放进 inbox/');
  }
  const mcpToken = resolveAdapterToken();
  if (!mcpToken) {
    console.log(JSON.stringify({
      mode,
      reqNo,
      success: false,
      reason: 'token_missing',
      error: `目标环境未配置访问凭据（请检查 ${path.relative(PROJECT_ROOT, path.join(__dirname, 'token.js')).replace(/\\/g, '/')}）`,
    }));
    process.exit(1);
  }

  if (mode === 'archive' || mode === 'restore') {
    const result = await (mode === 'archive' ? archiveOne(reqNo, mcpToken) : restoreOne(reqNo, mcpToken));
    if (!result.verified) {
      // 读回与上传内容不一致：远端写了但核验不成立，不记整体成功
      console.log(JSON.stringify({ mode, reqNo, ...result, success: false,
        error: '归档核验失败：系统侧读回的内容与上传的不一致，重跑这一条命令后再登记' }));
      process.exit(1);
    }
    return result;
  }
  const batch = option('--batch-dir'), out = batch || option('--out');
  if (!out || (batch && option('--out'))) usageError('fetch 只取件用 --batch-dir，更新取回用 --out，二者只选一项');
  const result = await fetchUpstream(reqNo, mcpToken, { outDir: path.resolve(PROJECT_ROOT, out), batchOnly: !!batch });
  if (result.failed) {
    console.log(JSON.stringify({ mode, reqNo, ...result, success: false }));
    process.exit(1);
  }
  return result;
}

main()
  .then(result => console.log(JSON.stringify({ mode, reqNo, ...result, success: true })))
  .catch((e) => {
    console.error(`[story.js] ${e.message}`);
    console.log(JSON.stringify({ mode, reqNo, success: false, error: e.message }));
    process.exit(1);
  });
