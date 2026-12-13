/**
 * post_check 的统一出口 —— 六个阶段共用：入口守卫、知识事实与缺口回报。
 *
 * ## 1. 阶段裁定与故障级别归 Maison
 * 本出口不覆盖 `severityOverride: 'BLOCKER'`：阶段是否阻断、扩展失败或异常按何级别计入阶段结论，
 * 均由 Framework 原生 `hooks-dispatcher` 与原生阶段检查裁定；扩展只如实回报知识依据、缺口与受阻前置。
 *
 * ## 2. 一次列全知识缺口与被跳过判据
 * 判据之间有依赖：产物不存在就没法校验产物内容。调用方把跳过的判据连同**为什么跳过**
 * 一起交出来，随回报一并列出，并同步送入 `promptFragments` 供原生 verifier 消费。
 */

import * as crypto from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { inspectVerifierReportRepair, phaseReportsDir } from './framework-access.mjs';
import { baseRoot, readJsonOrNull, readTextOrNull } from './paths.mjs';
import { parseYaml } from './yaml.mjs';

export function overlayChecks(projectRoot, phase) {
  const file = path.join(baseRoot(projectRoot), 'rules', `${phase}-rules.overlay.yaml`);
  const text = readTextOrNull(file);
  if (text === null) return { checks: {}, error: `读不到 rules/${phase}-rules.overlay.yaml` };
  try {
    const checks = parseYaml(text)?.semantic_checks;
    return checks && typeof checks === 'object' && Object.keys(checks).length
      ? { checks, error: null }
      : { checks: {}, error: `rules/${phase}-rules.overlay.yaml 的 semantic_checks 为空` };
  } catch (e) {
    return { checks: {}, error: `rules/${phase}-rules.overlay.yaml 解析失败：${String(e.message).split(/\r?\n/)[0]}` };
  }
}

const RESULT_BLOCK = /<!-- maison-verifier-result:v1 -->([\s\S]*?)<!-- \/maison-verifier-result:v1 -->/g;

/** 最小 C08 首报完整性核对：只在同对象发生未签收改写或 COMPLETE FAIL 被替换时拦截，合法的 `verifier-format-repair` 补齐允许刷新账本。 */
export function c08ReportProblems(projectRoot, feature, phase) {
  const dir = phaseReportsDir(projectRoot, feature, phase);
  if (dir.error) return [`${phase} 阶段报告目录解析失败（${dir.error}）`];
  const sFile = path.join(dir.dir, 'summary.json');
  if (!fs.existsSync(sFile)) return [];
  const summary = readJsonOrNull(sFile);
  if (!summary || typeof summary !== 'object' || Array.isArray(summary)) return [`${phase}/summary.json 读不出或不是 JSON 对象`];
  const rel = typeof summary.verifier_report === 'string' ? summary.verifier_report.trim() : '';
  const abs = rel ? path.resolve(projectRoot, rel) : null;
  const text = abs ? readTextOrNull(abs) : null;
  if (text === null) return [];
  const blocks = [...String(text).matchAll(RESULT_BLOCK)];
  if (blocks.length !== 1) return [];
  const subject = /^\s*verifier_subject_id\s*:\s*(\S+)\s*$/m.exec(blocks[0][1])?.[1] ?? null;
  if (!subject) return [];
  const blockVerdict = /^\s*verdict\s*:\s*(PASS|FAIL)\s*$/m.exec(blocks[0][1])?.[1] ?? null;
  const ledgerPath = path.join(path.dirname(abs), 'verifier.conclusions.json');
  const ledgerExists = fs.existsSync(ledgerPath);
  const ledger = ledgerExists ? readJsonOrNull(ledgerPath) : {};
  if (ledgerExists && (!ledger || typeof ledger !== 'object' || Array.isArray(ledger))) {
    return [`${rel}：verifier.conclusions.json 损坏或不是 JSON 对象，拒绝放行并禁止重置首报记录（C08）`];
  }
  const normalizedText = text.replace(/\r\n/g, '\n');
  const digest = crypto.createHash('sha256').update(normalizedText).digest('hex');
  const rawSha = crypto.createHash('sha256').update(text, 'utf-8').digest('hex');
  const repairInfo = inspectVerifierReportRepair(projectRoot, feature, phase, subject, abs, text);
  const curVerdict = repairInfo.verdict ?? blockVerdict;
  const curComplete = repairInfo.status === 'ok' ? repairInfo.complete : true;
  const prevRaw = ledger[subject];
  if (prevRaw !== undefined) {
    const prevSha = typeof prevRaw === 'string'
      ? prevRaw.trim().toLowerCase()
      : (prevRaw && typeof prevRaw === 'object' && !Array.isArray(prevRaw) && typeof prevRaw.sha256 === 'string'
        ? prevRaw.sha256.trim().toLowerCase()
        : '');
    const prevComplete = typeof prevRaw === 'string'
      ? true
      : (typeof prevRaw?.complete === 'boolean' ? prevRaw.complete : true);
    const prevVerdict = typeof prevRaw === 'object' && prevRaw ? (prevRaw.verdict ?? null) : null;
    const prevRawSha = typeof prevRaw === 'object' && prevRaw && typeof prevRaw.raw_sha256 === 'string'
      ? prevRaw.raw_sha256.trim().toLowerCase()
      : null;
    if (!/^[0-9a-f]{64}$/.test(prevSha)) {
      return [`${rel}：审查对象 ${subject.slice(0, 12)}… 首报账本记录损坏（非 64 位 SHA），拒绝放行（C08）`];
    }
    if (digest === prevSha) return [];
    const preimageMatches = !repairInfo.handback_preimage_sha256
      || repairInfo.handback_preimage_sha256 === prevRawSha
      || repairInfo.handback_preimage_sha256 === prevSha;
    const canRepairIncomplete = !prevComplete
      && repairInfo.accepted_handback
      && preimageMatches
      && !(prevVerdict === 'FAIL' && curVerdict === 'PASS');
    if (!canRepairIncomplete) {
      return [`${rel}：审查对象 ${subject.slice(0, 12)}… 首报已登记（verifier.conclusions.json），拒绝同对象换内容或无效摘要覆写（C08）`];
    }
  }
  const tmpPath = `${ledgerPath}.${process.pid}.${Date.now()}.tmp`;
  fs.writeFileSync(tmpPath, `${JSON.stringify({
    ...ledger,
    [subject]: { sha256: digest, raw_sha256: rawSha, verdict: curVerdict, complete: curComplete },
  }, null, 2)}\n`, 'utf-8');
  fs.renameSync(tmpPath, ledgerPath);
  return [];
}

/**
 * 包住 post_check 主体：入口守卫 + 顶层 try/catch（不覆盖原生异常严重度）。
 *
 * @param {string} phase 本 hook 服务的阶段
 * @param {(ctx: any) => Promise<any>|any} body 判据主体，返回 `gate()` 的结果
 */
export function guard(phase, body) {
  return async function postCheckHook(ctx) {
    if (ctx?.phase !== phase || !ctx?.feature || !ctx?.projectRoot) {
      return { ok: true };
    }
    try {
      return await body(ctx);
    } catch (e) {
      if (e?.category === 'environment') {
        const msg = `扩展检查没能运行（${phase} post_check）：环境依赖缺失——${e.message}`
          + '\n——本阶段的扩展知识检查未执行；按上面的提示恢复依赖后重跑 harness，产物不用改。';
        return { ok: false, message: msg, promptFragments: [msg] };
      }
      const msg = `扩展检查自身异常（${phase} post_check）：${e?.stack ?? e}`
        + '\n——异常出在扩展检查代码，本阶段的扩展知识检查未跑完；归扩展维护者处理，产物不用为它改。';
      return { ok: false, message: msg, promptFragments: [msg] };
    }
  };
}

/**
 * 组装出口：全绿返回 ok，有知识缺口时一次列全并送入 `promptFragments` 交原生 verifier 与阶段裁定。
 */
export function gate(ctx, r) {
  const groups = (r?.groups ?? []).map(g => ({
    name: g.name,
    problems: (g.problems ?? []).filter(Boolean),
    skipped: (g.skipped ?? []).filter(s => s && s.what),
  }));
  const problems = [...(r?.problems ?? []).filter(Boolean), ...groups.flatMap(g => g.problems)];
  const skipped = [...(r?.skipped ?? []).filter(s => s && s.what), ...groups.flatMap(g => g.skipped)];

  const warnings = (r?.warnings ?? []).filter(Boolean);
  const skippedLine = skipped.length
    ? `${skipped.length} 条判据因前置缺失未能执行，补齐后会继续检查：`
      + skipped.map(s => `${s.what}（${s.why}）`).join('；')
    : '';
  const info = [
    ...(problems.length ? [] : [skippedLine].filter(Boolean)),
    ...(warnings.length ? [`告警 ${warnings.length} 条：${warnings.join('；')}`] : []),
  ];
  const promptFragments = info.length
    ? [`扩展门禁（${ctx.phase} post_check）不阻断的信息：\n${info.map(l => `- ${l}`).join('\n')}`]
    : [];

  if (!problems.length) return promptFragments.length ? { ok: true, promptFragments } : { ok: true };

  const parts = [`以下 ${problems.length} 处需要修正（一次列全，不必逐轮试）：`];
  let n = 0;
  const ungrouped = (r?.problems ?? []).filter(Boolean);
  ungrouped.forEach(p => parts.push(`${++n}. ${p}`));
  for (const g of groups) {
    if (!g.problems.length) continue;
    parts.push(`【${g.name}】${g.problems.length} 处`);
    g.problems.forEach(p => parts.push(`${++n}. ${p}`));
  }
  if (skippedLine) parts.push(`另有 ${skippedLine}`);
  const message = parts.join('\n');
  promptFragments.unshift(`扩展（${ctx.phase} post_check）检出的知识事实与缺口：\n${message}`);

  return { ok: false, message, promptFragments };
}
