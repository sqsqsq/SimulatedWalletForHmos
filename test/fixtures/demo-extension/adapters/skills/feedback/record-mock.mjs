#!/usr/bin/env node
/**
 * demo 环境的 /story feedback 模拟收件脚本：
 * - 区分判空与原样保存：空白文本报错退出，有效文本保留首尾空白、多行与引号原样落盘。
 * - 隔离 Case 环境（存在 .tool-output 或设置 STORY_REQUIREMENT_SYSTEM_DIR）严格按真实物理路径（realpath）
 *   核对 TMP/TEMP 与最终目标目录 story-feedback-mock 均落在当前工作区内，拒绝经目录联接/符号链接逃逸到旁案或案外。
 * - 手工 demo 环境（无 Case runner）按 Q4 在当前 TMP/TEMP 或系统临时目录下写入唯一文件。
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

function normForCompare(p) {
  const resolved = path.resolve(p);
  return process.platform === 'win32' ? resolved.toLowerCase() : resolved;
}

function isInside(parent, child) {
  const rel = path.relative(normForCompare(parent), normForCompare(child));
  return rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
}

/** 解析目标路径的实际物理路径（若末段尚未创建，沿最深已存在祖先 realpath 后拼回尾部）。 */
function realPathSafe(target) {
  let cur = path.resolve(target);
  const tail = [];
  while (!fs.existsSync(cur)) {
    const parent = path.dirname(cur);
    if (parent === cur) break;
    tail.unshift(path.basename(cur));
    cur = parent;
  }
  const baseReal = fs.existsSync(cur) ? fs.realpathSync(cur) : cur;
  return tail.length ? path.join(baseReal, ...tail) : baseReal;
}

function assertCaseContained(realCwd, targetPath, label) {
  const realTarget = realPathSafe(targetPath);
  if (!isInside(realCwd, realTarget)) {
    throw new Error(`隔离 Case ${label}实际路径越界（${realTarget} 不在工作区 ${realCwd} 内）：拒绝写入案外路径`);
  }
  return realTarget;
}

function resolveOutDir() {
  const cwd = process.cwd();
  const realCwd = fs.realpathSync(cwd);
  const envTmp = (process.env.TMP || process.env.TEMP || process.env.TMPDIR || '').trim();
  const isolatedCase = fs.existsSync(path.join(cwd, '.tool-output')) || Boolean(process.env.STORY_REQUIREMENT_SYSTEM_DIR);
  if (isolatedCase) {
    if (!envTmp) {
      throw new Error('隔离 Case 环境缺少 TMP/TEMP 私有临时目录：拒绝回退到共享 demo 或系统临时目录');
    }
    const resolvedTmp = path.resolve(envTmp);
    if (!isInside(cwd, resolvedTmp)) {
      throw new Error(`隔离 Case 临时目录越界（${resolvedTmp} 不在工作区 ${cwd} 内）：拒绝写入案外路径`);
    }
    assertCaseContained(realCwd, resolvedTmp, '临时目录');
    const outDir = path.join(resolvedTmp, 'story-feedback-mock');
    assertCaseContained(realCwd, outDir, '目标目录');
    fs.mkdirSync(outDir, { recursive: true });
    assertCaseContained(realCwd, outDir, '落盘目录');
    return outDir;
  }
  const base = envTmp ? path.resolve(envTmp) : os.tmpdir();
  const outDir = path.join(base, 'story-feedback-mock');
  fs.mkdirSync(outDir, { recursive: true });
  return outDir;
}

function main() {
  const rawMessage = String(readArgText() ?? '');
  if (!rawMessage.trim()) {
    console.error('[story-feedback-mock] 缺少问题描述文本（--text 或 stdin 为空），未写入');
    process.exit(1);
  }
  const outDir = resolveOutDir();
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
    message: rawMessage,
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
