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
