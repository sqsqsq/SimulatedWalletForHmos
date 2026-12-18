import { deleteEnvKeyCaseInsensitive } from './process-integrity';

/** goal-runner harness spawn sets this; suppresses global .current-phase.json writes. */
export const MAISON_GOAL_RUNNER_ENV = 'MAISON_GOAL_RUNNER';

/** goal-runner headless agent trees inherit MAISON_GOAL_HEADLESS from agent-invoke. */
export const MAISON_GOAL_HEADLESS_ENV = 'MAISON_GOAL_HEADLESS';

/** Comma-separated goal manifest `unattended.allowed_tools` for harness-runner image_input 降级。 */
// MAISON_GOAL_ALLOWED_TOOLS_ENV 已退役（plan a8e5c3f9 t1）：注入与消费一并删除——
// allowed_tools 是审批清单，headless 全权限下不构成任何执行/能力判断的输入。

/**
 * plan d7f3a9c4 t3：最终裁决后的 model pin value（生产代码与测试共用同一 SSOT）。
 * 注入纪律沿用 `MAISON_GOAL_RUN_ID`：注入前先清大小写变体再写唯一大写键；无 pin 时
 * **删除/不注入**（不得把 undefined/空串/`unknown` 当 pin）。子进程消费方取不到即按无 pin
 * 处理（现状语义，不得臆造）。
 */
export const MAISON_GOAL_MODEL_PIN_ENV = 'MAISON_GOAL_MODEL_PIN';

/**
 * plan d7f3a9c4 t3：model pin env 注入的**唯一执行器**（三条子进程路径共用 + 测试共用）：
 * 先按大小写不敏感清理全部变体（Windows 混写残留会与注入键并存，读取哪个是未定义行为），
 * 再写唯一大写键；无 pin（undefined/空串）时只清理不写入——不得把 undefined/空串/`unknown`
 * 当 pin。调用方在**任何**子进程 spawn 前对本键执行一次，即保证「无 pin 不泄漏陈旧值」。
 */
export function applyGoalModelPinEnv(env: NodeJS.ProcessEnv, modelPinValue: string | undefined): void {
  deleteEnvKeyCaseInsensitive(env, MAISON_GOAL_MODEL_PIN_ENV);
  if (modelPinValue) {
    env[MAISON_GOAL_MODEL_PIN_ENV] = modelPinValue;
  }
}

export function isGoalOrchestrationEnv(): boolean {
  return (
    process.env[MAISON_GOAL_RUNNER_ENV] === '1' || process.env[MAISON_GOAL_HEADLESS_ENV] === '1'
  );
}

/** True when spawned from goal-runner headless agent invoke (not harness-runner). */
export function isGoalHeadlessEnv(): boolean {
  return process.env[MAISON_GOAL_HEADLESS_ENV] === '1';
}

/**
 * goal run 内 agent 侧 harness（agent 自跑）——只计算、不写正式 vision 账本
 * （b7e4d2a9 Todo3 单写者唯一谓词；check-spec attestation 与 harness-runner
 * visual-rounds journal 分流都必须消费本函数，不得各自造判定）。
 * 信号取并集：adapter 工具子进程实测会丢部分 env（2026-07-27 宿主实锤：cursor 丢
 * MAISON_GOAL_HEADLESS 留 MAISON_GOAL_RUN_ID——单一信号判定必翻车）；任一 goal 信号
 * 在场即为 goal CLI；自检与外层 gate 均只产 proposal，正式写者是 runtime。
 */
export function hasGoalExecutionSignal(): boolean {
  return require('../../../agents/shared/goal-execution-signal.cjs').hasGoalExecutionSignal(process.env);
}

/** Direct harness runs may opt into a committed diff base; every goal context ignores it. */
export function resolveHarnessDiffBaseRef(): string | undefined {
  if (hasGoalExecutionSignal()) return undefined;
  const value = (process.env.HARNESS_DIFF_BASE_REF ?? '').trim();
  return value || undefined;
}

export function isAgentSideGoalHarness(): boolean {
  return hasGoalExecutionSignal();
}
