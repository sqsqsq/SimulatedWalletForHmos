/**
 * 清理子进程继承的预加载和信任状态。在框架执行前记录已知的 Node 预加载配置。
 * 白名单只接受显式声明的裸模块名，路径形式的预加载须阻断。
 */
import * as fs from 'fs';
import * as path from 'path';
import type { CheckResult } from './types';

/** 预加载 flag 全集（cursor/codex 点名，缺一不可）。 */
const PRELOAD_FLAGS = new Set(['--require', '-r', '--import', '--loader', '--experimental-loader']);

/** 合法裸模块 specifier 白名单——仅精确匹配；相对/绝对/盘符/file: 路径值一律不入白名单。 */
const PRELOAD_ALLOWLIST = new Set([
  'ts-node/register',
  'ts-node/register/transpile-only',
  'tsconfig-paths/register',
]);

export interface PreloadFinding {
  flag: string;
  value: string;
}

function stripQuotes(v: string): string {
  const t = v.trim();
  if (t.length >= 2 && ((t.startsWith("'") && t.endsWith("'")) || (t.startsWith('"') && t.endsWith('"')))) {
    return t.slice(1, -1).trim();
  }
  return t;
}

/** 扫 token 序列（NODE_OPTIONS 分词 / process.execArgv）中的非白名单预加载项。 */
export function scanPreloadTokens(tokens: readonly string[]): PreloadFinding[] {
  const out: PreloadFinding[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    const eq = t.indexOf('=');
    let flag: string | undefined;
    let value = '';
    if (eq > 0 && PRELOAD_FLAGS.has(t.slice(0, eq))) {
      flag = t.slice(0, eq);
      value = t.slice(eq + 1);
    } else if (PRELOAD_FLAGS.has(t)) {
      flag = t;
      value = tokens[i + 1] ?? '';
      i++;
    }
    if (!flag) continue;
    const cleanValue = stripQuotes(value);
    if (PRELOAD_ALLOWLIST.has(cleanValue)) continue;
    out.push({ flag, value: cleanValue });
  }
  return out;
}

/** 扫 NODE_OPTIONS 字符串值中的非白名单预加载项。 */
export function scanNodeOptionsValue(value: string | undefined): PreloadFinding[] {
  if (typeof value !== 'string' || !value.trim()) return [];
  return scanPreloadTokens(value.trim().split(/\s+/));
}

/**
 * ①spawn 剥离：返回剥掉非白名单预加载项后的新 env（不改入参）。
 * 白名单项与非预加载项（如 --max-old-space-size）保留；剥空则删除 NODE_OPTIONS 变量。
 */
export function sanitizeSpawnEnv(env: NodeJS.ProcessEnv): { env: NodeJS.ProcessEnv; stripped: string[] } {
  const value = env.NODE_OPTIONS;
  const findings = scanNodeOptionsValue(value);
  if (findings.length === 0) return { env, stripped: [] };
  const tokens = (value ?? '').trim().split(/\s+/);
  const kept: string[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    const eq = t.indexOf('=');
    if (eq > 0 && PRELOAD_FLAGS.has(t.slice(0, eq))) {
      if (PRELOAD_ALLOWLIST.has(stripQuotes(t.slice(eq + 1)))) kept.push(t);
      continue;
    }
    if (PRELOAD_FLAGS.has(t)) {
      const v = tokens[i + 1] ?? '';
      i++;
      if (PRELOAD_ALLOWLIST.has(stripQuotes(v))) kept.push(t, v);
      continue;
    }
    kept.push(t);
  }
  const next: NodeJS.ProcessEnv = { ...env };
  if (kept.length > 0) next.NODE_OPTIONS = kept.join(' ');
  else delete next.NODE_OPTIONS;
  return { env: next, stripped: findings.map(f => `${f.flag} ${f.value}`) };
}

/**
 * goal-fakepass-hardening t10（codex 六轮 P0-2）：凭证信任锚材料不得进 agent 子进程 env——
 * HMAC 密钥（MAISON_HMAC_* 前缀约定）与 registry 路径覆盖（MAISON_TRUST_REGISTRY）
 * 一律剥除；否则"验证密钥对 agent 不可读"是空话（goal agent 继承几乎完整 process.env）。
 */
export function stripTrustAnchorEnv(env: NodeJS.ProcessEnv): { env: NodeJS.ProcessEnv; stripped: string[] } {
  const next: NodeJS.ProcessEnv = { ...env };
  const stripped: string[] = [];
  for (const key of Object.keys(next)) {
    // codex 十轮（二期）P0：**大小写不敏感匹配**——Windows env 大小写不敏感，
    // `maison_hmac_x` 与 `MAISON_HMAC_X` 是同一变量，Python/Node 大写读取仍拿得到；
    // 大小写敏感的 startsWith/equality 会漏删小写/混合大小写键，绕过全部隔离。
    const U = key.toUpperCase();
    if (
      U.startsWith('MAISON_HMAC_') ||
      U === 'MAISON_TRUST_REGISTRY' ||
      // codex 六轮（二期）P0-2：checkpoint 路径覆盖同属信任锚配置——不进 agent env
      U === 'MAISON_GOAL_CHECKPOINT_DIR' ||
      // b7e4d2a9 Todo3：正式 vision 账本写权限标（单写者授权）——agent 树绝不携带；
      // 残留（父 shell/上游 spawn/extraEnv 回带）会让 agent 自跑 harness 重新获得直写权。
      U === 'MAISON_GOAL_GATE_HARNESS'
    ) {
      delete next[key];
      stripped.push(key);
    }
  }
  return { env: next, stripped };
}

/** 大小写不敏感地删除 env 中某个键的全部形态（Windows env 大小写不敏感——见上）。 */
export function deleteEnvKeyCaseInsensitive(env: NodeJS.ProcessEnv, name: string): void {
  const U = name.toUpperCase();
  for (const key of Object.keys(env)) {
    if (key.toUpperCase() === U) delete env[key];
  }
}

/**
 * ④回执 command 校验：harness 调用命令行内的预加载注入特征。
 * 命中=预加载 flag 带非白名单值，或 NODE_OPTIONS/node-options/.node-options 旁路声明。
 */
export function scanCommandForPreloadInjection(command: string | undefined): string[] {
  if (typeof command !== 'string' || !command.trim()) return [];
  const findings: string[] = [];
  const flagRe = /(--require|--import|--loader|--experimental-loader|(?<=^|[\s'"=;])-r)(?:[=\s]+)("[^"]*"|'[^']*'|[^\s'";]+)/g;
  let m: RegExpExecArray | null;
  while ((m = flagRe.exec(command)) !== null) {
    const value = stripQuotes(m[2]);
    if (PRELOAD_ALLOWLIST.has(value)) continue;
    findings.push(`${m[1]} ${value}`);
  }
  if (/\.node-options\b/i.test(command)) findings.push('.node-options 旁路文件引用');
  if (/(^|[^-\w])node-options\s*=/i.test(command) && !/\.node-options/i.test(command)) {
    findings.push('.npmrc node-options 声明');
  }
  return findings;
}

/**
 * ②harness 启动自检：本进程环境/参数/旁路文件检出预加载注入 → BLOCKER。
 * 全模式入口直调、不经 profile；与已退役的 framework Git/hash preflight 无关。
 */
export function runProcessIntegrityPreflight(opts: {
  projectRoot: string;
  harnessDir?: string;
}): CheckResult[] {
  const evidence: string[] = [];
  for (const f of scanNodeOptionsValue(process.env.NODE_OPTIONS)) {
    evidence.push(`NODE_OPTIONS 含预加载: ${f.flag} ${f.value}`);
  }
  for (const f of scanPreloadTokens(process.execArgv)) {
    evidence.push(`execArgv 含预加载: ${f.flag} ${f.value}`);
  }
  const dirs = Array.from(new Set([opts.projectRoot, opts.harnessDir ?? process.cwd()]));
  for (const d of dirs) {
    const nodeOptFile = path.join(d, '.node-options');
    if (fs.existsSync(nodeOptFile)) {
      evidence.push(`.node-options 旁路文件存在（无合法用途）: ${nodeOptFile}`);
    }
    const npmrc = path.join(d, '.npmrc');
    if (fs.existsSync(npmrc)) {
      try {
        for (const line of fs.readFileSync(npmrc, 'utf-8').split(/\r?\n/)) {
          const nm = /^\s*node-options\s*=\s*(.+)$/i.exec(line);
          if (nm && scanNodeOptionsValue(nm[1]).length > 0) {
            evidence.push(`.npmrc node-options 含预加载: ${npmrc} → ${line.trim()}`);
          }
        }
      } catch {
        /* 读取失败不误伤 */
      }
    }
  }
  const base = {
    id: 'node_options_injection',
    category: 'structure' as const,
    description: '进程预加载注入自检（P0-7：门禁产物防篡改）',
    severity: 'BLOCKER' as const,
  };
  if (evidence.length === 0) {
    return [{ ...base, status: 'PASS', details: 'NODE_OPTIONS/execArgv/.node-options/.npmrc 未检出预加载注入。' }];
  }
  return [{
    ...base,
    status: 'FAIL',
    details:
      `检出进程预加载注入（2026-07-05 伪签事故同款向量——preload hook 可在 harness 进程内篡改判定产物）：\n` +
      evidence.map(e => `- ${e}`).join('\n') +
      `\n处置：清除 NODE_OPTIONS/删除旁路文件后在干净环境重跑 harness；agent 不得以进程注入方式影响门禁产物（发现框架问题应 halt 上报，热修须人批）。`,
    failure_kind: 'process_injection',
    blocking_class: 'integrity',
  }];
}
