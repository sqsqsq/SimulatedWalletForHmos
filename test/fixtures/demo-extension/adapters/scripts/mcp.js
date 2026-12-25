/**
 * mcp.js — 需求系统访问层（本地替身）。
 *
 * 导出 `callMcp(url, method, params)`、两个端点常量、平台能力和取凭据的函数。
 * 命令文件只经它访问需求系统；需求系统在哪、怎么连、用哪份凭据，只有这一层知道。
 *
 * **本替身的需求系统是一个本地目录**，一个子目录就是一张单，只承载 md：
 *
 *     <system>/<单号>/detail.json          {reqNo,type:"RR|SR|AR",title,parentNo?,rrNo?}
 *     <system>/<RR号>/prd.md               产品需求正文
 *     <system>/<SR号>/design.md            系统设计正文
 *     <system>/<AR号>/design.md            开发需求正文（归档覆盖的就是它）。没有这个文件是页面还没建，空文件是建好了没有正文
 *     <system>/<AR号>/attachments/         附件，评审记录传到这里
 *     <system>/<AR号>/review-feedback.md   评审人留下的回稿
 *
 * 目录位置只读环境变量 `STORY_REQUIREMENT_SYSTEM_DIR`，没有设置就按需求系统不可达处理，不猜目录。
 * 方法名是替身自定的，评审回稿按正文名 `review-feedback.md` 用 getBody 取。
 *
 * 写入必须带 `expect`，说明平台上现在应当是什么样：`sha256` 是这一件现在的字节摘要，页面在但没有正文时写 `null`；还没有这一件就写 `absent: true`。
 * 另带 `revision` 时页面还要仍是这个版本，`sha256` 为 `null` 时必须带。没带就拒绝。比对和写入在同一把平台锁里完成，写完返回新版本。
 * 环境变量 `STORY_REQUIREMENT_SYSTEM_CAPABILITIES` 列出平台具备的能力（conditional_write、atomic_create，逗号分隔），不设就是都有。
 *
 * 失败时抛出带 `code` 的错误，补救动作各不相同：
 *   no_system      需求系统不可达（环境没接上，单号还没被查过）
 *   no_ticket      查无此单（单号打错或该单还没建）
 *   bad_detail     单据数据有问题（找需求系统的人）
 *   token_missing  本机没有访问凭据
 *   conflict       平台上的现状与 `expect` 不符，没有写
 *   refused        平台明确拒绝，没有写；`reason` 给出原因
 *   其他或没有      不知道写没写
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const REQUIREMENT_URL = 'local://requirement';
const ATTACHMENT_URL = 'local://attachment';

const SYSTEM_DIR_ENV = 'STORY_REQUIREMENT_SYSTEM_DIR';
const given = process.env.STORY_REQUIREMENT_SYSTEM_CAPABILITIES;
const able = name => given === undefined || given.split(',').includes(name);
const capabilities = { conditional_write: able('conditional_write'), atomic_create: able('atomic_create') };
const sha256Hex = data => crypto.createHash('sha256').update(data).digest('hex');

function systemRoot() {
  const configured = String(process.env[SYSTEM_DIR_ENV] ?? '').trim();
  return configured ? path.resolve(configured) : null;
}

const failure = (code, message, extra = {}) => Object.assign(new Error(message), { code, ...extra });

let token;
/** 本机凭据：由同目录 `token.js` 给出，只在本进程里用，不经命令行、不写进回件。 */
function accessToken() {
  if (token) return token;
  const run = spawnSync(process.execPath, [path.join(__dirname, 'token.js')], { encoding: 'utf8', timeout: 30_000 });
  token = run.status === 0 ? String(run.stdout).trim().split(/\r?\n/)[0].trim() : '';
  if (!token) throw failure('token_missing', '目标环境未配置访问凭据，请检查对接目录里的 token.js');
  return token;
}

function ticketDir(reqNo) {
  const system = systemRoot();
  if (!system || !fs.existsSync(system)) {
    throw failure('no_system', `需求系统不可达：${system ? `${system} 不存在` : `没有设置 ${SYSTEM_DIR_ENV}`}。本地替身以该目录为需求系统，`
      + `请设置环境变量 ${SYSTEM_DIR_ENV} 指向它——这不是「查无此单」，单号本身还没被查过。`);
  }
  const dir = path.join(system, reqNo);
  if (!fs.existsSync(path.join(dir, 'detail.json'))) {
    throw failure('no_ticket', `查无此单：需求系统里没有 ${reqNo}。请确认单号，或确认该单是否已在系统上建立。`);
  }
  return dir;
}

function readOrNull(file, binary) {
  return fs.existsSync(file) ? fs.readFileSync(file, binary ? null : 'utf-8') : null;
}

/** 正文、附件清单和版本的一次快照。平台没有给出版本时，用内容算一个。 */
function snapshot(reqNo) {
  const dir = ticketDir(reqNo), page = path.join(dir, 'design.md'), exists = fs.existsSync(page);
  const body = exists ? fs.readFileSync(page) : null, document_sha256 = body?.length ? sha256Hex(body) : null;
  const attachments = METHODS.listAttachments({ reqNo }), detail = METHODS.getDetail({ reqNo }), meta = detail.sources?.['design.md'];
  const sha256 = sha256Hex(JSON.stringify([document_sha256, attachments]));
  return {
    target: detail.target_unclear === true ? 'unknown' : exists || attachments.length ? 'exists' : 'absent',
    revision: meta?.revision && (meta.sha256 ?? null) === document_sha256 ? String(meta.revision) : `sha256:${sha256}`,
    sha256, document_sha256, attachments,
  };
}

/** 平台的条件写：现状与 `expect` 相符才写。返回写完以后的版本。 */
function guardedWrite(reqNo, file, content, expect) {
  const { absent, sha256, revision } = expect ?? {};
  if ((absent === true) === (sha256 !== undefined) || (sha256 === null && !revision)) throw failure('refused', '写入没有带平台现状的期望', { reason: 'expectation_missing' });
  if (!capabilities.conditional_write && !(absent && !revision && capabilities.atomic_create)) throw failure('refused', '平台不能按期望版本写', { reason: 'conditional_write_unavailable' });
  const lock = path.join(ticketDir(reqNo), '.write.lock');
  try { fs.closeSync(fs.openSync(lock, 'wx')); } catch (e) {
    throw e.code === 'EEXIST' ? failure('refused', `这张单正在被另一次写入占用（${lock}），稍后重试`, { reason: 'platform_busy' }) : e;
  }
  try {
    const now = fs.existsSync(file) ? fs.readFileSync(file) : null;
    const same = absent ? now === null : now !== null && (sha256 === null ? !now.length : sha256Hex(now) === sha256);
    if (!same || (revision && snapshot(reqNo).revision !== revision)) throw failure('conflict', `${path.basename(file)} 在平台上已经不是写前的样子`);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    try { fs.writeFileSync(file, content); } catch (e) {
      if (['EPERM', 'EACCES', 'EROFS'].includes(e.code)) throw failure('refused', `平台不允许写 ${path.basename(file)}`, { reason: 'permission_denied' });
      throw e;
    }
    return { saved: path.relative(systemRoot(), file).split(path.sep).join('/'), revision: snapshot(reqNo).revision };
  } finally { fs.rmSync(lock, { force: true }); }
}

const METHODS = {
  /** { reqNo } → 单据详情对象 */
  getDetail({ reqNo }) {
    const file = path.join(ticketDir(reqNo), 'detail.json');
    try {
      return JSON.parse(fs.readFileSync(file, 'utf-8'));
    } catch (e) {
      throw failure('bad_detail', `单据数据有问题（${reqNo}）：${e.message}。请联系需求系统侧核对该单。`);
    }
  },
  /** { reqNo } → 正文、附件清单和版本的一次快照，见 `snapshot` */
  getScope({ reqNo }) {
    return snapshot(reqNo);
  },
  /** { reqNo, name, binary? } → 正文文本或原始 Buffer；系统上没有这份返回 null（缺正文是常态） */
  getBody({ reqNo, name, binary = false }) {
    return readOrNull(path.join(ticketDir(reqNo), name), binary);
  },
  /** { reqNo, name, content, expect } → 按期望写系统正文 */
  putBody({ reqNo, name, content, expect }) {
    return guardedWrite(reqNo, path.join(ticketDir(reqNo), name), content, expect);
  },
  /** { reqNo, name, content, expect } → 按期望写一个附件 */
  putAttachment({ reqNo, name, content, expect }) {
    return guardedWrite(reqNo, path.join(ticketDir(reqNo), 'attachments', name), content, expect);
  },
  /** { reqNo, name, binary? } → 附件文本或原始 Buffer；没有返回 null */
  getAttachment({ reqNo, name, binary = false }) {
    return readOrNull(path.join(ticketDir(reqNo), 'attachments', name), binary);
  },
  /** { reqNo } → 远端受管附件清单 [{ remote_name, sha256 }]（不含评审记录 review.md） */
  listAttachments({ reqNo }) {
    const dir = ticketDir(reqNo);
    let detail = {};
    try { detail = JSON.parse(fs.readFileSync(path.join(dir, 'detail.json'), 'utf-8')); } catch {}
    if (detail.attachments_unreadable === true) {
      throw failure('permission_denied', `缺少读取 ${reqNo} 远端附件列表权限`);
    }
    const attDir = path.join(dir, 'attachments');
    if (!fs.existsSync(attDir)) return [];
    return fs.readdirSync(attDir, { withFileTypes: true })
      .filter(e => e.isFile() && e.name !== 'review.md')
      .map(e => {
        return { remote_name: e.name, sha256: sha256Hex(fs.readFileSync(path.join(attDir, e.name))) };
      })
      .sort((a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0));
  },
};

/** 替身不看 url，只要求本机有凭据，按 method 读写本地目录。 */
async function callMcp(url, method, params) {
  const handler = METHODS[method];
  if (!handler) throw failure('bad_method', `需求系统不认识的方法：${method}`);
  accessToken();
  return handler(params ?? {});
}

module.exports = { callMcp, accessToken, capabilities, REQUIREMENT_URL, ATTACHMENT_URL };
