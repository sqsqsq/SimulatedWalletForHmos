/**
 * 业务工程对接层静态合同与分用途评估器（严格只读、零写盘、不执行未知企业脚本）。
 *
 * 证据层次分开表达：
 *   1. file_exists / non_empty / executable_non_empty（先剥除 JS 注释再判可执行体，注释写参数绝不充当静态合同）
 *   2. static_interpretable / static_contract（按单脚本可执行入口核静态相容性，不依赖旧错误文案）
 *   3. controlled_contract_verified（仅采信外部传入的受控目录契约实证，本模块不主动运行未知企业脚本）
 *   4. live_verified（仅采信外部传入的获准远端实证，默认 false）
 *
 * 用途严格隔离：局部缺陷仅阻断真正依赖该能力的用途，绝不以全局问题串染其他用途。
 */
import { lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const ADAPTER_SCRIPTS_REL = 'adapters/scripts';
const ADAPTER_FEEDBACK_REL = 'adapters/skills/feedback/SKILL.md';

const PURPOSE_CAPABILITIES = Object.freeze({
  general: Object.freeze(['fetch', 'credentials']),
  local_story: Object.freeze([]),
  archive: Object.freeze(['credentials', 'archive']),
  restore: Object.freeze(['credentials', 'restore']),
  policy: Object.freeze([]),
  validation: Object.freeze([]),
  tools: Object.freeze([]),
  usage: Object.freeze([]),
});

const REGEX_PREV_RE = /(?:^|[\n\r=([{,;:!?&|~^+\-*%<>]|\b(?:return|case|throw|in|of|typeof|void|delete|yield|await|new|else|do))\s*$/;

/**
 * 剥除 JS 单行/块级注释，保留字符串字面量与模板字面量中的内容，避免注释里的参数名或符号名冒充可执行代码。
 */
function stripJsComments(source) {
  const text = String(source ?? '');
  let out = '';
  let i = 0;
  const n = text.length;
  while (i < n) {
    const ch = text[i];
    const next = text[i + 1];
    // 单引号 / 双引号字符串
    if (ch === '\'' || ch === '"') {
      const quote = ch;
      out += ch;
      i += 1;
      while (i < n) {
        const c = text[i];
        out += c;
        i += 1;
        if (c === '\\' && i < n) {
          out += text[i];
          i += 1;
        } else if (c === quote) {
          break;
        }
      }
      continue;
    }
    // 模板字面量
    if (ch === '`') {
      out += ch;
      i += 1;
      while (i < n) {
        const c = text[i];
        out += c;
        i += 1;
        if (c === '\\' && i < n) {
          out += text[i];
          i += 1;
        } else if (c === '`') {
          break;
        }
      }
      continue;
    }
    // 单行注释
    if (ch === '/' && next === '/') {
      i += 2;
      while (i < n && text[i] !== '\n') i += 1;
      continue;
    }
    // 块级注释
    if (ch === '/' && next === '*') {
      i += 2;
      while (i < n && !(text[i] === '*' && text[i + 1] === '/')) {
        if (text[i] === '\n') out += '\n';
        i += 1;
      }
      if (i < n) i += 2;
      out += ' ';
      continue;
    }
    // 正则字面量（按前导 token 区分除法，防止 /https?:\/\// 被误作注释）
    if (ch === '/' && next !== '/' && next !== '*' && REGEX_PREV_RE.test(out)) {
      out += ch;
      i += 1;
      let inClass = false;
      while (i < n) {
        const c = text[i];
        out += c;
        i += 1;
        if (c === '\\' && i < n) {
          out += text[i];
          i += 1;
        } else if (c === '[') {
          inClass = true;
        } else if (c === ']') {
          inClass = false;
        } else if (c === '/' && !inClass) {
          break;
        } else if (c === '\n') {
          break;
        }
      }
      continue;
    }
    out += ch;
    i += 1;
  }
  return out;
}

function inspectOrdinaryFile(absPath, { js = true } = {}) {
  const st = lstatSync(absPath, { throwIfNoEntry: false });
  if (!st || st.isSymbolicLink() || !st.isFile()) {
    return {
      file_exists: false,
      non_empty: false,
      executable_non_empty: false,
      static_interpretable: false,
      raw: null,
      code: '',
    };
  }
  const raw = readFileSync(absPath, 'utf8');
  const nonEmpty = raw.trim().length > 0;
  const code = js ? stripJsComments(raw) : raw;
  const execNonEmpty = code.trim().length > 0;
  return {
    file_exists: true,
    non_empty: nonEmpty,
    executable_non_empty: execNonEmpty,
    static_interpretable: execNonEmpty,
    raw,
    code,
  };
}

function inspectFetchContract(file, ev = null) {
  const controlled = ev?.controlled_contract_verified === true;
  const live = ev?.live_verified === true;
  if (!file.file_exists) {
    return {
      capability: 'fetch',
      script: 'story.js',
      file_exists: false,
      non_empty: false,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'missing',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: '缺少需求系统取材脚本 story.js',
      unlock_action: '在 adapters/scripts/ 提供实现 fetch --batch-dir 协议的 story.js',
    };
  }
  if (!file.executable_non_empty) {
    return {
      capability: 'fetch',
      script: 'story.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'empty',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: 'story.js 无可执行代码（空白或仅含注释），不能承担取材入口',
      unlock_action: '在 story.js 实现可执行的 fetch 与 --batch-dir 批次取材协议（注释不能代替实现）',
    };
  }
  const code = file.code;
  const hasBatchDir = /['"`]--batch-dir['"`]/.test(code);
  const hasFetchEntry = /['"`]fetch['"`]|\bfetchUpstream\b/.test(code);
  const hasLegacyOutOnly = /['"`]--out['"`]/.test(code) && !hasBatchDir;
  if (hasBatchDir && hasFetchEntry) {
    return {
      capability: 'fetch',
      script: 'story.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: true,
      static_interpretable: true,
      static_contract: 'static_contract_ok',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: null,
      unlock_action: null,
    };
  }
  if (hasLegacyOutOnly) {
    return {
      capability: 'fetch',
      script: 'story.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: true,
      static_interpretable: true,
      static_contract: 'incompatible',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: 'story.js 仅声明旧 --out 参数而缺少 --batch-dir 批次取材协议支持',
      unlock_action: '按现行批次取材契约在 story.js 补齐 fetch --batch-dir 支持（凭据在进程内由 token.js 解析）',
    };
  }
  return {
    capability: 'fetch',
    script: 'story.js',
    file_exists: true,
    non_empty: file.non_empty,
    executable_non_empty: true,
    static_interpretable: true,
    static_contract: 'presence_only',
    controlled_contract_verified: controlled,
    live_verified: live,
    issue: 'story.js 可执行代码未声明 fetch 与 --batch-dir 批次取材协议入口（仅存在非空脚本，不能判为可用）',
    unlock_action: '在 story.js 可执行代码实现 fetch --batch-dir 批次取材入口并复核',
  };
}

function inspectCredentialsContract(file, ev = null) {
  const controlled = ev?.controlled_contract_verified === true;
  const live = ev?.live_verified === true;
  if (!file.file_exists) {
    return {
      capability: 'credentials',
      script: 'token.js',
      file_exists: false,
      non_empty: false,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'missing',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: '缺少进程内凭据脚本 token.js',
      unlock_action: '在 adapters/scripts/ 提供输出有效凭据的 token.js（凭据不经模型或命令行位置参数传递）',
    };
  }
  if (!file.executable_non_empty) {
    return {
      capability: 'credentials',
      script: 'token.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'empty',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: 'token.js 无可执行代码（空白或仅含注释），无法提供进程内凭据入口',
      unlock_action: '在 token.js 实现可执行的凭据读取与标准输出（或导出）逻辑',
    };
  }
  const hasOutputOrExport = /\b(?:process\.stdout\.write|console\.log|writeSync|module\.exports|exports\.)\b|\bexport\s+(?:default|function|const|async|\{)/.test(file.code);
  if (hasOutputOrExport) {
    return {
      capability: 'credentials',
      script: 'token.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: true,
      static_interpretable: true,
      static_contract: 'static_contract_ok',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: null,
      unlock_action: null,
    };
  }
  return {
    capability: 'credentials',
    script: 'token.js',
    file_exists: true,
    non_empty: file.non_empty,
    executable_non_empty: true,
    static_interpretable: true,
    static_contract: 'presence_only',
    controlled_contract_verified: controlled,
    live_verified: live,
    issue: 'token.js 可执行代码未声明凭据标准输出或模块导出入口',
    unlock_action: '在 token.js 输出纯文本凭据到 stdout 或导出凭据解析入口',
  };
}

function inspectArchiveContract(file, ev = null) {
  const controlled = ev?.controlled_contract_verified === true;
  const live = ev?.live_verified === true;
  if (!file.file_exists) {
    return {
      capability: 'archive',
      script: 'archive.js',
      file_exists: false,
      non_empty: false,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'missing',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: '缺少归档对接脚本 archive.js（导出 archiveOne）',
      unlock_action: '如需平台归档，在 adapters/scripts/ 提供导出 archiveOne 的 archive.js（仅本地稿无需配置）',
    };
  }
  if (!file.executable_non_empty) {
    return {
      capability: 'archive',
      script: 'archive.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'empty',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: 'archive.js 无可执行代码（空白或仅含注释），缺少 archiveOne 导出',
      unlock_action: '在 archive.js 实现并导出 archiveOne 契约入口',
    };
  }
  const code = file.code;
  const exportsArchiveOne = /\bexports\.archiveOne\s*=/.test(code)
    || /\bmodule\.exports\s*=\s*\{[^}]*\barchiveOne\b/.test(code)
    || /\bexport\s+(?:async\s+)?function\s+archiveOne\b/.test(code)
    || /\bexport\s+(?:const|let|var)\s+archiveOne\b/.test(code)
    || /\bexport\s*\{[^}]*\barchiveOne\b/.test(code);
  if (exportsArchiveOne) {
    return {
      capability: 'archive',
      script: 'archive.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: true,
      static_interpretable: true,
      static_contract: 'static_contract_ok',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: null,
      unlock_action: null,
    };
  }
  const hasModuleExports = /\bmodule\.exports\b|\bexports\.|\bexport\s+/.test(code);
  return {
    capability: 'archive',
    script: 'archive.js',
    file_exists: true,
    non_empty: file.non_empty,
    executable_non_empty: true,
    static_interpretable: true,
    static_contract: hasModuleExports ? 'incompatible' : 'presence_only',
    controlled_contract_verified: controlled,
    live_verified: live,
    issue: hasModuleExports
      ? 'archive.js 未导出 archiveOne 契约入口'
      : 'archive.js 仅存在非空脚本，可执行代码未导出 archiveOne 契约入口',
    unlock_action: '在 archive.js 导出 archiveOne（含当前目标核对、覆盖前备份与同件读回）',
  };
}

function inspectRestoreContract(file, ev = null) {
  const controlled = ev?.controlled_contract_verified === true;
  const live = ev?.live_verified === true;
  if (!file.file_exists) {
    return {
      capability: 'restore',
      script: 'restore.js',
      file_exists: false,
      non_empty: false,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'missing',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: '缺少平台恢复对接脚本 restore.js（导出 restoreFromArchive）',
      unlock_action: '如需平台远端恢复，在 adapters/scripts/ 提供导出 restoreFromArchive 的 restore.js',
    };
  }
  if (!file.executable_non_empty) {
    return {
      capability: 'restore',
      script: 'restore.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: false,
      static_interpretable: false,
      static_contract: 'empty',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: 'restore.js 无可执行代码（空白或仅含注释），缺少 restoreFromArchive 导出',
      unlock_action: '在 restore.js 实现并导出 restoreFromArchive 契约入口',
    };
  }
  const code = file.code;
  const exportsRestore = /\bexports\.restoreFromArchive\s*=/.test(code)
    || /\bmodule\.exports\s*=\s*\{[^}]*\brestoreFromArchive\b/.test(code)
    || /\bexport\s+(?:async\s+)?function\s+restoreFromArchive\b/.test(code)
    || /\bexport\s+(?:const|let|var)\s+restoreFromArchive\b/.test(code)
    || /\bexport\s*\{[^}]*\brestoreFromArchive\b/.test(code);
  if (exportsRestore) {
    return {
      capability: 'restore',
      script: 'restore.js',
      file_exists: true,
      non_empty: file.non_empty,
      executable_non_empty: true,
      static_interpretable: true,
      static_contract: 'static_contract_ok',
      controlled_contract_verified: controlled,
      live_verified: live,
      issue: null,
      unlock_action: null,
    };
  }
  const hasIncompatibleMarker = /\bmodule\.exports\b|\bexports\.|\bexport\s+|\brestoreOne\b/.test(code);
  return {
    capability: 'restore',
    script: 'restore.js',
    file_exists: true,
    non_empty: file.non_empty,
    executable_non_empty: true,
    static_interpretable: true,
    static_contract: hasIncompatibleMarker ? 'incompatible' : 'presence_only',
    controlled_contract_verified: controlled,
    live_verified: live,
    issue: hasIncompatibleMarker
      ? 'restore.js 未导出 restoreFromArchive 契约入口'
      : 'restore.js 仅存在非空脚本，可执行代码未导出 restoreFromArchive 契约入口',
    unlock_action: '在 restore.js 导出 restoreFromArchive（按指定原操作核对冲突与读回）',
  };
}

function summarizePurpose(purpose, requiredCaps, layers) {
  if (!requiredCaps.length) {
    return {
      purpose,
      required: [],
      ready: true,
      status: 'not_required',
      gaps: [],
      unlock_actions: [],
      controlled_contract_verified: true,
      live_verified: false,
      note: '当前用途不要求外部需求平台凭据、取件或归档脚本',
    };
  }
  const reqLayers = requiredCaps.map(c => layers[c]);
  const allMissing = reqLayers.every(l => l.static_contract === 'missing');
  const anyMissingOrEmpty = reqLayers.some(l => l.static_contract === 'missing' || l.static_contract === 'empty');
  const anyUnmet = reqLayers.some(l => l.static_contract !== 'static_contract_ok');
  const gaps = reqLayers.filter(l => l.static_contract !== 'static_contract_ok').map(l => l.issue).filter(Boolean);
  const unlockActions = reqLayers.filter(l => l.static_contract !== 'static_contract_ok').map(l => l.unlock_action).filter(Boolean);
  let status;
  if (allMissing) status = 'missing';
  else if (anyMissingOrEmpty) status = 'partial';
  else if (anyUnmet) status = 'incompatible';
  else status = 'present';

  const controlledAll = !anyUnmet && reqLayers.every(l => l.controlled_contract_verified);
  const liveAll = !anyUnmet && reqLayers.every(l => l.live_verified);
  return {
    purpose,
    required: [...requiredCaps],
    ready: !anyUnmet,
    status,
    gaps,
    unlock_actions: unlockActions,
    controlled_contract_verified: controlledAll,
    live_verified: liveAll,
    note: !anyUnmet
      ? (liveAll
        ? '当前用途所需对接脚本已核静态相容并具有获准远端实证'
        : (controlledAll
          ? '当前用途所需对接脚本已核静态相容与受控契约实证；未执行真实远端读写验证'
          : '当前用途所需对接脚本已核存在、可执行且静态入口相容；未执行真实远端读写验证'))
      : null,
  };
}

/**
 * 评估目标仓 `<ext>/devops/adapters/` 的静态合同与逐用途状态（纯只读）。
 */
export function evaluateAdapterContract(ownerDir, extDirRel, { purpose = 'general', evidence = null } = {}) {
  const normPurpose = Object.hasOwn(PURPOSE_CAPABILITIES, purpose) ? purpose : 'general';
  const scriptsDir = join(ownerDir, ...ADAPTER_SCRIPTS_REL.split('/'));
  const storyFile = inspectOrdinaryFile(join(scriptsDir, 'story.js'), { js: true });
  const tokenFile = inspectOrdinaryFile(join(scriptsDir, 'token.js'), { js: true });
  const archiveFile = inspectOrdinaryFile(join(scriptsDir, 'archive.js'), { js: true });
  const restoreFile = inspectOrdinaryFile(join(scriptsDir, 'restore.js'), { js: true });
  const feedbackFile = inspectOrdinaryFile(join(ownerDir, ...ADAPTER_FEEDBACK_REL.split('/')), { js: false });

  const layers = {
    fetch: inspectFetchContract(storyFile, evidence?.fetch),
    credentials: inspectCredentialsContract(tokenFile, evidence?.credentials),
    archive: inspectArchiveContract(archiveFile, evidence?.archive),
    restore: inspectRestoreContract(restoreFile, evidence?.restore),
  };

  const byPurpose = {};
  for (const [p, reqCaps] of Object.entries(PURPOSE_CAPABILITIES)) {
    byPurpose[p] = summarizePurpose(p, reqCaps, layers);
  }
  const activeEval = byPurpose[normPurpose];
  const activeRequiredSet = new Set(activeEval.required);

  // 非当前用途的已存在脚本若静态不兼容，仅列为非阻断提示（advisories），绝不跨用途阻断
  const advisories = [];
  for (const [cap, info] of Object.entries(layers)) {
    if (activeRequiredSet.has(cap)) continue;
    if (info.file_exists && info.static_contract !== 'static_contract_ok' && info.issue) {
      advisories.push({ capability: cap, script: info.script, static_contract: info.static_contract, issue: info.issue });
    }
  }

  return {
    dir: `${extDirRel}/devops/${ADAPTER_SCRIPTS_REL}`,
    purpose: normPurpose,
    story: storyFile.executable_non_empty,
    token: tokenFile.executable_non_empty,
    feedback: feedbackFile.non_empty,
    status: activeEval.status,
    verified_live: activeEval.live_verified,
    controlled_contract_verified: activeEval.controlled_contract_verified,
    files: {
      story: { exists: storyFile.file_exists, non_empty: storyFile.non_empty, executable_non_empty: storyFile.executable_non_empty },
      token: { exists: tokenFile.file_exists, non_empty: tokenFile.non_empty, executable_non_empty: tokenFile.executable_non_empty },
      archive: { exists: archiveFile.file_exists, non_empty: archiveFile.non_empty, executable_non_empty: archiveFile.executable_non_empty },
      restore: { exists: restoreFile.file_exists, non_empty: restoreFile.non_empty, executable_non_empty: restoreFile.executable_non_empty },
      feedback: { exists: feedbackFile.file_exists, non_empty: feedbackFile.non_empty, required: false },
    },
    capabilities: {
      fetch: layers.fetch.static_contract,
      credentials: layers.credentials.static_contract,
      archive: layers.archive.static_contract,
      restore: layers.restore.static_contract,
    },
    evidence_layers: {
      fetch: layers.fetch,
      credentials: layers.credentials,
      archive: layers.archive,
      restore: layers.restore,
      feedback: {
        capability: 'feedback',
        file_exists: feedbackFile.file_exists,
        non_empty: feedbackFile.non_empty,
        required: false,
        note: '可选工具使用反馈入口，独立于业务审查意见，缺件不阻断任何用途',
      },
    },
    purpose_evaluation: activeEval,
    by_purpose: byPurpose,
    advisories,
    note: activeEval.note,
  };
}

/**
 * 按指定用途格式化当前真正阻断该用途的对接缺口；非依赖能力的缺陷不阻断。
 */
export function formatAdapterGap(adapterResult, purpose = adapterResult?.purpose ?? 'general') {
  const evalForPurpose = adapterResult?.by_purpose?.[purpose] ?? adapterResult?.purpose_evaluation;
  if (!evalForPurpose || evalForPurpose.ready) return null;
  const dir = adapterResult?.dir ?? 'adapters/scripts';
  return `用途 ${evalForPurpose.purpose} 对接未就位（${evalForPurpose.status}，${dir}）：${evalForPurpose.gaps.join('；')}——${evalForPurpose.unlock_actions.join('；')}`;
}
