/**
 * dirs.js — 目录路径常量与路径函数，所有命令共用。
 *
 * 工程根：命令行带 `--project-root <abs>` 时用它；不带时从本文件上溯查找 `framework.config.json`，
 * 找不到时直接报错（退出按旧目录层级上溯三级猜根的回退）。
 *
 * 需求系统内容的备份在需求目录 `.backups/cloud/`：归档覆盖系统正文前从系统取下的那一版，restore 按归档记下的路径从这里取。
 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');

function argValue(name) {
  const at = process.argv.indexOf(name);
  return at >= 0 ? process.argv[at + 1] : undefined;
}

function findProjectRoot(from) {
  for (let d = path.resolve(from); ; d = path.dirname(d)) {
    if (fs.existsSync(path.join(d, 'framework.config.json'))) return d;
    if (d === path.dirname(d)) {
      throw new Error(`找不到工程根（未传 --project-root 且自 ${path.resolve(from)} 向上未找到 framework.config.json）：不能按目录层级猜工程根`);
    }
  }
}

const PROJECT_ROOT = path.resolve(argValue('--project-root') ?? findProjectRoot(__dirname));

function readFeaturesDir(root) {
  try {
    const cfg = JSON.parse(fs.readFileSync(path.join(root, 'framework.config.json'), 'utf-8'));
    const dir = cfg.paths && cfg.paths.features_dir;
    if (typeof dir === 'string' && dir.trim()) return dir.trim();
  } catch (_) {
    /* 没有配置就用默认 */
  }
  return 'doc/features';
}

const FEATURES_DIR = path.join(PROJECT_ROOT, readFeaturesDir(PROJECT_ROOT));

/** 需求目录：`<features>/<单号>`。 */
function featureDir(reqNo) {
  return path.join(FEATURES_DIR, reqNo);
}

/** 支持自定义业务根（如直接微型请求的输出目录），未指定时退回默认需求目录。 */
function resolveFeatureRoot(reqNo, overrideDir = null) {
  if (typeof overrideDir === 'string' && overrideDir.trim()) return path.resolve(overrideDir);
  return featureDir(reqNo);
}

/** 需求系统拉取内容的备份目录：`<业务根>/.backups/cloud`。 */
function cloudBackupDir(reqNo, overrideDir = null) {
  return path.join(resolveFeatureRoot(reqNo, overrideDir), '.backups', 'cloud');
}

/** 本地时间戳（备份文件名用），形如 20260924123456。 */
function timestamp() {
  const d = new Date();
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}`
    + `${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
}

module.exports = { PROJECT_ROOT, featureDir, resolveFeatureRoot, cloudBackupDir, timestamp };
