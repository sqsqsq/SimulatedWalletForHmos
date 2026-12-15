/**
 * review 阶段 post_check（实例扩展）—— 逐处落点与完整身份留证。
 *
 * 本阶段的机械判据：
 *   ① **规约 `must`**：契约里每条 `must` 在复核表里都有对应行，按完整 `source_ref` + `落点` 定位（不认短号）。
 *   ② **模式 `pattern_roles`**：契约里每条承担角色的 `pattern_roles` 在复核表里都有对应行，按完整 `pattern_ref` + `role` + `落点` 定位。
 *   同一规约或模式角色挂在多处，每处各自成行；不同来源同短号的规约各自独立配对。
 *
 * 为什么要求「不适用」也写出来：缺席与「做过但没写」在产物上事后完全同形，
 * 而只有前者是缺陷。静默跳过让二者无法区分，于是所有人都只能假设它做过了。
 *
 * 「未落实」的后果按规约声明的强制力：红线阻断，基线要写依据，建议不拦；模式角色「不适用 / 未落实」要写依据。
 * 结论对不对（落实位置是不是真的落实了）是语义判断，归 overlay 的语义判据。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import * as path from 'node:path';
import { lines, readTextOrNull } from '../shared/paths.mjs';
import { phaseArtifacts } from '../shared/contracts.mjs';
import { activeKnowledge } from '../shared/knowledge.mjs';
import { activation, entryOf, knowledgeSource } from '../shared/knowledge-application.mjs';
import { obligationsFromContracts, patternRolesFromContracts } from '../shared/obligations.mjs';
import { c08ReportProblems, guard, gate } from '../shared/gate.mjs';
import { cellByHeader as cellOf, tableCells }
  from '../../skills/story/scripts/core/story-doc.mjs';

const SECTION_TITLE = '知识义务复核';
const VERDICTS = ['落实', '未落实', '不适用'];
const cleanPlaceholder = (s) => String(s ?? '').replace(/^[—\-–\s]+$/, '').trim();

/** 审查报告「知识义务复核」小节里的全部数据表（支持单表合并或分表各自列明）。 */
function reviewTables(text) {
  const rows = lines(text);
  const start = rows.findIndex(l => /^#{2,4}\s+.*知识义务复核/.test(l.trim()));
  if (start < 0) return [];
  const level = (rows[start].trim().match(/^(#{2,4})/) ?? ['', '##'])[1].length;
  const tables = [];
  let current = null;
  for (let i = start + 1; i < rows.length; i++) {
    const s = rows[i].trim();
    const h = s.match(/^(#{2,4})\s+/);
    if (h && h[1].length <= level) break;
    if (!s.startsWith('|')) {
      current = null;
      continue;
    }
    const cells = tableCells(s);
    if (!current) {
      current = { headers: cells, data: [] };
      tables.push(current);
      continue;
    }
    if (cells.every(c => /^[-: ]*$/.test(c))) continue;
    current.data.push({ line: i + 1, cells, headers: current.headers });
  }
  return tables.filter(t => t.data.length > 0);
}

export default guard('review', async (ctx) => {
  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'review');
  // 每个出口都带上原生对本阶段输入报的问题与 C08 完整性核对：输入不成立时，本判据不适用或没跑成都不能自报通过
  const done = (r) => gate(ctx, { ...r, problems: [...inputs.problems, ...(r.problems ?? []), ...(inputs.dir ? c08ReportProblems(ctx.projectRoot, ctx.feature, 'review') : [])] });
  if (!inputs.dir) return done({});
  const contracts = inputs.contracts;
  if (!contracts) return done({ skipped: [{ what: '知识义务复核表', why: inputs.why }] });
  const obligations = obligationsFromContracts(contracts);
  const roles = patternRolesFromContracts(contracts);
  if (!obligations.length && !roles.length) {
    return done({ skipped: [{ what: '知识义务复核表', why: '契约里没有 must，也没有承担模式角色的实体' }] });
  }

  const reportPath = path.join(inputs.dir, 'review', 'review-report.md');
  const text = readTextOrNull(reportPath);
  if (text === null) {
    // 报告缺失由框架的 check-review 负责，但本判据确实没跑成，要报出来
    return done({ skipped: [{ what: '知识义务复核表', why: '审查报告还没生成' }] });
  }

  const tables = reviewTables(text);
  const allRows = tables.flatMap(t => t.data);
  if (!allRows.length) {
    return done({
      problems: [`review/review-report.md 缺「${SECTION_TITLE}」表——门禁在标题含「${SECTION_TITLE}」的小节里读核对表，契约里每条 must 与模式 pattern_roles 各一行结论。`
        + '形态（可用单表或分表）：规约用 | source_ref | 落点（契约实体） | 落实位置（文件:符号） | 结论（落实/未落实/不适用） | 依据 |，'
        + '模式角色用 | pattern_ref | role | 落点（契约实体） | 落实位置（文件:符号） | 结论（落实/未落实/不适用） | 依据 |'
        + '；「不适用」也要写，缺席与「做过但没写」事后完全同形，而只有前者是缺陷'],
    });
  }

  let knowledge;
  try {
    knowledge = activeKnowledge(ctx.projectRoot);
  } catch (e) {
    return done({ problems: [`激活知识派生失败（review 门禁按激活知识取规约的强制力）：${e.message}`] });
  }

  const problems = [];
  const active = activation(ctx.projectRoot, knowledge);
  const col = (row, ...keywords) => {
    for (const kw of keywords) {
      const val = cellOf(row.cells, row.headers, kw);
      if (val !== undefined && val !== '') return val;
    }
    return '';
  };
  const checkRows = (matches, where, force) => {
    const seenVerdicts = new Set();
    for (const row of matches) {
      const verdict = col(row, '结论');
      if (!VERDICTS.includes(verdict)) {
        problems.push(`review/review-report.md 第 ${row.line} 行：${where} 的结论列是「${verdict}」——结论列取值封闭为 ${VERDICTS.join(' / ')}`);
        continue;
      }
      seenVerdicts.add(verdict);
      if (verdict === '未落实' && force === '红线') {
        problems.push(`review/review-report.md 第 ${row.line} 行：${where} 判「未落实」，这条规约是红线——强制力取自激活知识，红线未落实即阻断，不能带着交付`);
        continue;
      }
      // 依据只看**依据列**——把落实位置列算进来会让「不适用 + 空依据」蒙混过关
      // （那一列填着符号名，看着就有内容了）。
      const basis = col(row, '依据').replace(/[|\s—\-]/g, '');
      const needsBasis = verdict === '不适用' || (verdict === '未落实' && (force === '基线' || force === '模式'));
      if (needsBasis && (!basis || basis === verdict)) {
        problems.push(`review/review-report.md 第 ${row.line} 行：${where} 判「${verdict}」但依据列是空的——门禁只读依据列，空或只写结论本身都算空；`
          + (verdict === '不适用' ? '「不适用」三个字不构成依据，依据写本次变更为什么碰不到它'
            : force === '基线' ? '基线可以不做，依据写为什么这一处没落实、用什么补上'
              : '选中模式角色判未落实须写明依据、影响与接续责任'));
      }
    }
    if (seenVerdicts.size > 1) {
      problems.push(`review/review-report.md：${where} 在复核表出现多行且结论冲突（${[...seenVerdicts].join(' / ')}）——同身份同落点须给出唯一明确结论`);
    }
  };

  for (const ob of obligations) {
    if (!ob.sourceRef) {
      problems.push(`contracts.yaml 的 ${ob.entityPath} 有一条 must 缺 source_ref——review 门禁按完整 source_ref + 落点定位复核行`);
      continue;
    }
    const where = `义务 ${ob.sourceRef}（${ob.entityPath}）`;
    const matches = allRows.filter((r) => {
      if (col(r, '落点') !== ob.entityPath) return false;
      const directRef = col(r, 'source_ref');
      if (directRef) return directRef === ob.sourceRef;
      const sharedRef = col(r, '来源引用');
      return sharedRef === ob.sourceRef && !cleanPlaceholder(col(r, 'role', '角色'));
    });
    if (!matches.length) {
      problems.push(`review/review-report.md：${where} 在复核表里没有对应行——门禁按完整 source_ref 列等于「${ob.sourceRef}」且落点列等于「${ob.entityPath}」认行（不再按短号配对），一处落点一行；`
        + '同一规约另一处落点或同短号他源规约的结论代替不了这一处，哪怕这一处是「不适用 + 理由」');
      continue;
    }
    const force = entryOf(knowledge, knowledgeSource(active, ob.sourceRef))?.force;
    checkRows(matches, where, force);
  }

  for (const pr of roles) {
    if (!pr.patternRef || !pr.role) {
      problems.push(`contracts.yaml 的 ${pr.entityPath} 有 pattern_roles 缺 pattern_ref 或 role——review 门禁按 pattern_ref + role + 落点定位复核行`);
      continue;
    }
    const where = `模式角色 ${pr.patternRef}#${pr.role}（${pr.entityPath}）`;
    const matches = allRows.filter(r =>
      col(r, 'pattern_ref', '来源引用') === pr.patternRef
      && col(r, 'role', '角色') === pr.role
      && col(r, '落点') === pr.entityPath);
    if (!matches.length) {
      problems.push(`review/review-report.md：${where} 在复核表里没有对应行——门禁按 pattern_ref 等于「${pr.patternRef}」、role 等于「${pr.role}」且落点等于「${pr.entityPath}」认行；本阶段核实际调用、注册或协作证据`);
      continue;
    }
    checkRows(matches, where, '模式');
  }

  return done({ problems });
});
