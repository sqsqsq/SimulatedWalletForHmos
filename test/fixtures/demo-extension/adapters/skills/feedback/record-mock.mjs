#!/usr/bin/env node
/**
 * demo 环境的 /story feedback 模拟收件脚本：
 * - 隔离 Case 环境（存在 .tool-output 或设置 STORY_REQUIREMENT_SYSTEM_DIR）严格要求 TMP/TEMP 指向当前工作区内私有临时目录；
 *   缺失或指向案外时报错退出，不回退到共享 demo、系统临时目录或旁案。
 * - 手工 demo 环境（无 Case runner）在系统临时目录或当前 TMP/TEMP 下写入唯一文件。
 * - 独占创建（wx）写盘，防止同刻覆盖；失败非零退出，绝不报成功。
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

function readArgText() {
  const idx = process.argv.indexOf('--text');
  if (idx >= 0 && idx + 1 < process.argv.length) return process.argv[idx + 1];
  if (!process.stdin.isTTY) {
    try { return fs.readFileSync(0, 'utf8'); } catch { return ''; }
  }
  return process.argv.slice(2).join(' ');
}

function isInside(parent, child) {
  const rel = path.relative(path.resolve(parent), path.resolve(child));
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

function resolveTempRoot() {
  const cwd = process.cwd();
  const envTmp = (process.env.TMP || process.env.TEMP || process.env.TMPDIR || '').trim();
  const isolatedCase = fs.existsSync(path.join(cwd, '.tool-output')) || Boolean(process.env.STORY_REQUIREMENT_SYSTEM_DIR);
  if (isolatedCase) {
    if (!envTmp) {
      throw new Error('隔离 Case 环境缺少 TMP/TEMP 私有临时目录：拒绝回退到共享 demo 或系统临时目录');
    }
    const resolved = path.resolve(envTmp);
    if (!isInside(cwd, resolved)) {
      throw new Error(`隔离 Case 临时目录越界（${resolved} 不在工作区 ${cwd} 内）：拒绝写入案外路径`);
    }
    return resolved;
  }
  return envTmp ? path.resolve(envTmp) : os.tmpdir();
}

function main() {
  const message = String(readArgText() ?? '').trim();
  if (!message) {
    console.error('[story-feedback-mock] 缺少问题描述文本（--text 或 stdin 为空），未写入');
    process.exit(1);
  }
  const tempRoot = resolveTempRoot();
  const outDir = path.join(tempRoot, 'story-feedback-mock');
  fs.mkdirSync(outDir, { recursive: true });
  const now = new Date();
  const pad = (n, w = 2) => String(n).padStart(w, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`
    + `-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}-${pad(now.getMilliseconds(), 3)}`;
  const filePath = path.join(outDir, `feedback-${stamp}-${crypto.randomBytes(4).toString('hex')}.json`);
  const payload = {
    mode: 'mock',
    sent: false,
    label: '模拟反馈（未外发）',
    received_at: now.toISOString(),
    message,
    saved_to: filePath,
  };
  const fd = fs.openSync(filePath, 'wx');
  try {
    fs.writeFileSync(fd, `${JSON.stringify(payload, null, 2)}\n`, 'utf8');
  } finally {
    fs.closeSync(fd);
  }
  console.log(JSON.stringify(payload));
  console.error(`[story-feedback-mock] 模拟反馈（未外发）：已保存至 ${filePath}`);
}

try {
  main();
} catch (err) {
  console.error(`[story-feedback-mock] 写入失败：${err?.message ?? err}`);
  process.exit(1);
}
