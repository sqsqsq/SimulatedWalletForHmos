/**
 * spec 阶段 post_check（实例扩展）—— 本施工单位的验收有没有承接设计里适用的规约判断。
 *
 * 适用性只在设计里（CU 蓝图的规约适用性事实；非 CU 维护 Feature 原生契约里同形态的 `knowledge_facts`）。
 * 本阶段机械核这几件事（通用验收结构、章节编号与阶段阻断归 Maison 原生检查）：
 *   ① **验收承接**——本施工单位承接的每条适用规约条目，acceptance 里有 `knowledge_refs` 列着它的条目；
 *      `knowledge_refs` 列的都是激活规约的条目，且是本单位承接的适用条目；
 *   ② **宿主扩展章**——spec.md「宿主扩展治理项」在，承接的规约与选中模式各有小节，写到的规约与验收编号引得到；
 *   ③ **审查报告**——overlay 判据行、C08 同 subject 首报保护与 WARN/FAIL 处置。
 *
 * 验收是否真的覆盖了规约要求的行为与验证责任，是语义判断，归独立审查。
 *
 * 契约：stdin JSON ctx → stdout JSON result。
 */
import { guard, gate } from '../shared/gate.mjs';
import { activeKnowledge } from '../shared/knowledge.mjs';
import { activation, featureKnowledge, knowledgeAcceptanceProblems, unitDuties } from '../shared/knowledge-application.mjs';
import { hostChapterProblems, stageNarrative } from '../shared/host-chapter.mjs';
import { phaseArtifacts } from '../shared/contracts.mjs';
import { reportProblems } from '../shared/verifier-report.mjs';

export default guard('spec', async (ctx) => {
  const design = { name: '设计里的知识判断', problems: [], skipped: [] };
  const bridge = { name: '验收承接适用规约', problems: [], skipped: [] };
  const groups = [design, bridge];

  const inputs = phaseArtifacts(ctx.projectRoot, ctx.feature, 'spec');
  if (!inputs.dir) return gate(ctx, { problems: inputs.problems });
  groups.unshift({ name: '原生对本阶段输入报的问题', problems: inputs.problems, skipped: [] });
  const acceptance = inputs.acceptance;

  let knowledge = null;
  let judged = null;
  try {
    knowledge = activeKnowledge(ctx.projectRoot);
  } catch (e) {
    design.problems.push(`${e.message}——激活知识派生失败；判断的来源与验收桥都按它核`);
  }
  if (knowledge) {
    judged = featureKnowledge(ctx.projectRoot, ctx.feature, inputs.contracts);
    design.problems.push(...judged.problems);
    const { applied } = unitDuties(judged);
    if (!acceptance) {
      if (applied.length) bridge.skipped.push({ what: '验收承接适用规约', why: inputs.why });
    } else {
      const active = activation(ctx.projectRoot, knowledge);
      bridge.problems.push(...knowledgeAcceptanceProblems({ knowledge, active, judged, acceptance, phase: 'spec' }));
    }
  }

  const narrative = stageNarrative(inputs, 'spec.md');
  const host = { name: '宿主扩展章', problems: [], skipped: [] };
  groups.push(host);
  if (narrative.state === 'unknown') {
    host.skipped.push({ what: '宿主扩展治理项', why: `输出事实未取得（${narrative.reason}），宿主扩展章未执行` });
  } else if (narrative.state === 'not_required') {
    host.skipped.push({ what: '宿主扩展治理项', why: '原生 required_outputs 未要求生成 spec.md；承接在验收条目里' });
  } else if (narrative.state === 'missing') {
    host.problems.push(`原生 required_outputs 要求交付 ${narrative.path}，但文件缺失`);
    host.skipped.push({ what: '宿主扩展治理项', why: `${narrative.path} 缺失，宿主扩展章未执行` });
  } else {
    if (!judged) host.skipped.push({ what: '宿主扩展治理项', why: '激活知识派生失败，承接范围无从确定' });
    else host.problems.push(...hostChapterProblems(narrative.text, { file: 'spec.md', anchor: '宿主扩展治理项', judged, acceptance, acceptanceSource: inputs.acceptanceSource }));
    if (judged && !acceptance) host.skipped.push({ what: '扩展章引用的验收编号', why: inputs.why });
  }

  groups.push({ name: '审查报告', problems: reportProblems(ctx.projectRoot, ctx.feature, 'spec'), skipped: [] });
  return gate(ctx, { groups });
});
