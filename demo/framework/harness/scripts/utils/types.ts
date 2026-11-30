export interface AdapterModelRouteFields {
  provider?: string;
  reasoning_effort?: string;
  config_source?: string;
  route_identity?: string;
}
export function normalizeModelRouteFields(r: Record<string, unknown>, where = 'adapter_model_pin'): AdapterModelRouteFields {
  const extra: AdapterModelRouteFields = {};
  for (const key of ['provider', 'reasoning_effort', 'config_source', 'route_identity'] as const) {
    if (r[key] === undefined) continue;
    if (typeof r[key] !== 'string' || !(r[key] as string).trim() || /[\u0000-\u001F\u007F]/.test(r[key] as string)) {
      throw new Error(`[model-binding] ${where}.${key} 必须为非空、无控制字符的字符串`);
    }
    extra[key] = (r[key] as string).trim();
    if (key === 'route_identity' && !/^[a-f0-9]{64}$/.test(extra[key]!)) throw new Error('[model-binding] route_identity 必须为 SHA-256 非秘密路由摘要');
    if (key === 'provider' && /^https?:\/\//.test(extra[key]!)) {
      const url = new URL(extra[key]!);
      if (url.username || url.password || [...url.searchParams.keys()].some(name => /^(?:api_?key|token|access_token|secret|sig|signature)$/i.test(name))) {
        throw new Error('[model-binding] provider 必须为非秘密路由身份；凭据应保留在原生认证设置中');
      }
    }
  }
  return extra;
}

export function adapterModelBinding(pin?: { adapter?: string; value: string; source?: string } & AdapterModelRouteFields): string | undefined {
  // A historical automatic alternative is readable, but does not authorize another invocation.
  if (!pin || pin.source === 'approved_alternative') return undefined;
  if (!pin.provider && !pin.reasoning_effort && !pin.config_source && !pin.route_identity) return pin.value;
  return JSON.stringify({ value: pin.value, ...(pin.provider ? { provider: pin.provider } : {}),
    ...(pin.reasoning_effort ? { reasoning_effort: pin.reasoning_effort } : {}),
    ...(pin.config_source ? { config_source: pin.config_source } : {}),
    ...(pin.route_identity ? { route_identity: pin.route_identity } : {}) });
}

// ============================================================================
// Harness 公共类型定义
// ============================================================================

import type { RefElementEntry } from './fidelity-shared';
import type { CapabilityResolution } from './capability-resolution';

/**
 * Claude Code 内核家族 adapter（plan c7a9e2f4）：CLI 参数 / stream-json 信封 /
 * hooks 协议 / slash 机制同源。codeagent=Claude Code CLI fork（物化目录 .cac，
 * 二进制 codeagentcli，2026-07-29 宿主探针实证信封逐字段同构）。
 * 消费方注意：本谓词只覆盖「内核同源」语义（信封解析、argv 复用、事件 forceParse 等）；
 * 文案 / 目录名 / 身份标记类分支勿盲目收编——目录名以各 adapter.yaml target 为准。
 */
export const CLAUDE_KERNEL_ADAPTERS: ReadonlySet<string> = new Set(['claude', 'codeagent']);

export function isClaudeKernelAdapter(name: string | null | undefined): boolean {
  return typeof name === 'string' && CLAUDE_KERNEL_ADAPTERS.has(name);
}

/**
 * 视觉委托（plan ab072691 t1①）：**执行 endpoint 身份**——(adapter, model) 二元组。
 *
 * `model` **必填**：provider 的意义就是「换一个能看图的具体模型」，没有冻结的 model 就没有
 * provider 身份（另见 goal-manifest.AdapterModelPin 对 primary 的同款约束）。本类型刻意
 * 落在 types.ts 而非 goal-manifest.ts——个人级 config、CLI、manifest、invoke 执行器四面
 * 共用，不让 config 层反向依赖 manifest 层。
 */
export interface ProviderRef extends AdapterModelRouteFields {
  adapter: string;
  model: string;
}

/**
 * 视觉委托（plan ab072691 t2①）：本 run 的**视觉路由三态**。
 *
 * - `native`    — primary 自己能看图。现状链零变化（含 primary 金丝雀机制）。
 * - `delegated` — primary 盲 **且** 配了只读视觉 provider **且** 该 provider 静态资格通过。
 * - `blind`     — 其余一切。现状盲档地板。
 *
 * 由 preflight **派生一次并在 run 内不可变**。provider 每次调用的成败只决定「本轮视觉反馈
 * 是否采信」，**不**反向改写 vision_mode / 能力真值 / capability snapshot / manifest
 * （能力真值反写禁令的既有纪律，见 effective-vision-context.ts 头注）。
 */
export type VisionMode = 'native' | 'delegated' | 'blind';

/** 支持的开发阶段（运行时由 workflow YAML 定义；此处为通用字符串别名） */
export type Phase = string;

/** AI prompt 上下文文件条目（文本或 sidecar 图片） */
export interface ContextFileEntry {
  label: string;
  content: string;
  /** Other uses of this original, shown alongside its single inline copy. */
  references?: string[];
  /** path：不内联正文，只给路径清单（verifier 需要时自行 Read；plan 07a41ec6 T7 prompt 瘦身） */
  kind?: 'text' | 'image' | 'path';
  /** 源图片绝对路径（kind=image 时） */
  imagePath?: string;
  mime?: string;
}

/** IDE / 校验脚本常用的已知 phase id（非穷尽） */
export type KnownPhase =
  | 'spec'
  | 'plan'
  | 'coding'
  | 'review'
  | 'ut'
  | 'testing'
  | 'catalog'
  | 'glossary'
  | 'docs'
  | 'init'
  | 'extensions'
  | 'module-graph';

/** catalog / glossary / docs / init / extensions 等全局 phase 使用本哨兵 feature */
export const GLOBAL_FEATURE_SENTINEL = '_global';

/**
 * 向后兼容启发式：未知 workflow 或未加载 workflow 时的兜底。
 * 正常运行时应使用 `isPhaseGlobalInWorkflow(spec, phase)`。
 */
export function isGlobalPhase(phase: Phase): boolean {
  return (
    phase === 'catalog' ||
    phase === 'glossary' ||
    phase === 'docs' ||
    phase === 'init' ||
    phase === 'extensions' ||
    phase === 'module-graph'
  );
}

/** 检查严重等级 */
export type Severity = 'BLOCKER' | 'MAJOR' | 'MINOR';

/** 单项检查结果状态 */
export type CheckStatus = 'PASS' | 'FAIL' | 'WARN' | 'SKIP';

/** 最终裁定（INCOMPLETE：如 UT 编译通过但设备不可用） */
export type Verdict = 'PASS' | 'FAIL' | 'INCOMPLETE';

// --------------------------------------------------------------------------
// Spec 相关类型
// --------------------------------------------------------------------------

/**
 * 规则体类型：优先使用结构化嵌套映射（弱模型友好），
 * 兼容旧版 `rule: |` 块级标量字符串形态，避免迁移过程中破坏兼容。
 */
export type RuleBody = Record<string, unknown> | string;

export interface StructureCheck {
  description: string;
  severity: Severity;
  rule?: RuleBody;
  method?: string;
  check?: string;
  ai_prompt_hint?: string;
}

export interface SemanticCheck {
  description: string;
  severity: Severity;
  ai_prompt_hint?: string;
}

export interface TraceabilityCheck {
  description: string;
  severity: Severity;
  rule?: RuleBody;
  ai_prompt_hint?: string;
}

/** Context Exploration Gate 量化阈值（phase-rules exploration_thresholds 段） */
export interface ExplorationThresholds {
  min_files_inspected?: number;
  min_source_code_paths?: number;
  min_searches?: number;
  min_code_facts?: number;
  require_subagent_when_scope_gte?: number;
  require_subagent_when_contract_files_gt?: number;
  require_subagent_when_review_files_gt?: number;
  require_subagent_when_use_cases_gt?: number;
  exploration_mode_allowed?: string[];
  phase_input_snippets_extra?: string[];
}

/** L1–L4 变更复杂度（exploration_strategy 分类器输出） */
export type ExplorationComplexityLevel =
  | 'L1_trivial'
  | 'L2_small'
  | 'L3_moderate'
  | 'L4_architectural';

export interface ScoringTier {
  gte: number;
  score: number;
}

export interface ScoringDimension {
  id: string;
  weight?: number;
  tiers?: ScoringTier[];
  signal?: string;
  score_if_true?: number;
}

export interface TrivialExemptionCondition {
  intent?: string[];
  /** @deprecated 使用 spec_loc_delta_lt；保留 alias 读取 */
  prd_loc_delta_lt?: number;
  spec_loc_delta_lt?: number;
  single_function_scope?: boolean;
}

export interface ExplorationScoringConfig {
  threshold: number;
  dimensions: ScoringDimension[];
}

/** phase-rules exploration_strategy 段（v2.10 default-on + scoring） */
export interface ExplorationStrategy {
  default_mode?: 'subagent' | 'sequential' | 'minimal';
  trivial_exemption?: {
    enabled?: boolean;
    conditions_any?: TrivialExemptionCondition[];
  };
  scoring?: ExplorationScoringConfig;
  sequential_multiplier?: number;
  sequential_min_files_inspected_add?: number;
}

/** determineExplorationMode 决策结果 */
export interface ExplorationModeDecision {
  requiresSubagent: boolean;
  applySequentialMultiplier: boolean;
  complexity: ExplorationComplexityLevel;
  score?: number;
  scoreThreshold?: number;
  reason: string;
  usedLegacyFallback: boolean;
}

/** context-exploration frontmatter 变更意图字段（schema 1.1.0+） */
export interface ExplorationChangeSignals {
  change_intent?: string;
  estimated_loc_delta?: number;
  touches_layers?: string[];
  adds_new_exports?: boolean;
  single_function_scope?: boolean;
}

/** 阶段级规约 (phase-rules/*.yaml) */
export interface PhaseRuleSpec {
  phase: string;
  version: string;
  applies_to: string | Record<string, string>;
  structure_checks: Record<string, StructureCheck>;
  semantic_checks: Record<string, SemanticCheck>;
  traceability_checks: Record<string, TraceabilityCheck>;
  exploration_thresholds?: ExplorationThresholds;
  exploration_strategy?: ExplorationStrategy;
}

export interface ResourceEntry {
  key: string;
  value: string;
  description?: string;
  /** Materialized repository file authorized separately by contracts.files. */
  path?: string;
  /** Optional additional materialized media file(s), also authorized by contracts.files. */
  media?: string | string[];
}

/**
 * 3.0 canonical navigation：唯一字段 `config_files`——导航注册/配置文件清单
 * （如 main_pages.json / route_map.json）。语义由真实消费者塑形
 * （profiles/hmos-app `page_registration`）；每条路径同样受 `contracts.files` 授权。
 * 历史推测性同义字段（main_pages_file/route_map_file/page_registration_file/
 * route_registration_file/page_files/route_files/pages[]/routes[]）零消费者，已裁撤，
 * 按未知 file-like 字段 fail-closed。
 */
export interface ContractNavigationSpec {
  config_files?: string[];
}

/** 功能级规约 — 接口契约 (features/{name}/contracts.yaml) */
export interface ContractsSpec {
  feature: string;
  source: string;
  version: string;
  modules: Array<{
    name: string;
    layer: string;
    format: string;
    change_type: string;
    package_path: string;
    /** HAR/HSP materialized entry/build/export files; every path must also be in files. */
    har_index?: string;
    builder?: string;
    export_file?: string;
    export_files?: string[];
  }>;
  module_dependencies: Record<string, string[]>;
  data_models: Array<{
    name: string;
    module: string;
    file: string;
    kind: string;
    fields: Array<{
      name: string;
      type: string;
      required: boolean;
      default?: string;
      description?: string;
      source_ref?: string;
    }>;
    computed_properties?: Array<{
      name: string;
      type: string;
      description: string;
    }>;
    values?: Array<{ name: string; value: string }>;
  }>;
  interfaces: Array<{
    module: string;
    layer: string;
    file: string;
    class: string;
    methods: Array<{
      name: string;
      params: Array<{ name: string; type: string }>;
      return: string;
      async: boolean;
      description: string;
    }>;
  }>;
  components: Array<{
    asset_selection?: import('./component-assets').AssetSelection;
    name: string;
    module: string;
    file: string;
    kind: string;
    decorator?: string;
    linked_functions?: string[];
    state?: Array<{ name: string; decorator: string; type: string }>;
    props?: Array<{ name: string; decorator: string; type: string }>;
    events?: Array<{ name: string; description: string }>;
    children?: string[];
    nav_destinations?: string[];
    nav_destination?: string;
    description?: string;
  }>;
  files: string[];
  /** Project conventions applied by this Feature; normalized once by SpecLoader. */
  conventions_applied?: Array<{
    id: string;
    planned_locations: string[];
  }>;
  resource_keys?: Record<string, Record<string, ResourceEntry[]>>;
  /**
   * visual-capability-truth S6（P1-F）：宿主集成契约机器块——scope 一致性与可达性检查的
   * 唯一真源（不从 plan 自由文本猜模块）。requires_modification=true 的 consumer 必须
   * in_scope；false 时须验证实际 consumer binding 已存在（消费点引用/路由注册在案）。
   */
  integration_points?: Array<{
    consumer_module: string;
    provider_module: string;
    requires_modification: boolean;
    entry_symbol?: string;
  }>;
  prd_to_code_traceability?: Array<{
    prd_id: string;
    priority: string;
    key_files: string[];
  }>;
  /** P2：canonical CU 义务到本 Feature 施工落点的 ID-only 投影。 */
  change_unit?: {
    change_unit_ref: import('./change-unit-model').ChangeUnitRef;
    predicate_mappings: Array<{
      predicate_id: string;
      implementation_refs: string[];
      test_refs: string[];
    }>;
    provide_mappings: Array<{
      provide_id: string;
      implementation_refs: string[];
      test_refs: string[];
    }>;
    design_ref_mappings: Array<{
      design_ref: import('./component-blueprint-model').ComponentBlueprintRef;
      implementation_refs: string[];
      verification_refs: string[];
    }>;
  };
  state_management?: Array<{
    data: string;
    scope: string;
    decorator: string;
    holder: string;
    module: string;
    /** P2 CU-bound runtime construction：仍在既有 state_management 内，不新增平行 runtime section。 */
    design_ref?: import('./component-blueprint-model').ComponentBlueprintRef;
    owner_ref?: string;
    contract_refs?: string[];
    ordered_steps?: string[];
    lifecycle_triggers?: string[];
    failure_recovery?: Record<string, unknown>;
    mutations?: Array<{ mutation_id: string; kind?: string; publication_ref?: string; recovery_ref?: string }>;
    publications?: Array<{ publication_id: string }>;
    subscriptions?: Array<{
      subscription_id: string;
      consumer_ref: string;
      publication_ref?: string;
      replay_or_snapshot?: string;
      cleanup?: string;
    }>;
    consumers?: Array<{ consumer_id: string; initial_load_ref?: string; update_ref?: string }>;
  }>;
  navigation?: ContractNavigationSpec;
}

export type ContractFileReferenceKind =
  | 'modules.har_index'
  | 'modules.builder'
  | 'modules.export_file'
  | 'modules.export_files'
  | 'data_models.file'
  | 'interfaces.file'
  | 'components.file'
  | 'resource_keys.path'
  | 'resource_keys.media'
  | 'navigation.config_files'
  | 'prd_to_code_traceability.key_files';

export interface ContractFileReference {
  path: string;
  kind: ContractFileReferenceKind;
  source: string;
}

export interface ContractFileReferenceIssue {
  kind: ContractFileReferenceKind | 'contracts.files' | 'unconsumed_file_field';
  source: string;
  raw: unknown;
  message: string;
}

/** Ephemeral parser projection. It is never serialized beside contracts.yaml. */
export interface ContractReferenceClosure {
  planned_files: string[];
  references: ContractFileReference[];
  invalid_paths: ContractFileReferenceIssue[];
}

/** UT 分层（AC / BD 级别）：
 *  - unit   : 仅 Hypium 业务级 UT 覆盖
 *  - device : 仅真机 UI 自动化覆盖（device-testing）
 *  - both   : UT + Device 共同覆盖
 */
export type UtLayer = 'unit' | 'device' | 'both';

/** 功能级规约 — 验收标准 (features/{name}/acceptance.yaml) */
export interface AcceptanceSpec {
  feature: string;
  source: string;
  version: string;
  criteria: Array<{
    id: string;
    prd_function: string | null;
    priority: string;
    description: string;
    testable: boolean;
    verification_steps: string[];
    expected_result: string;
    data_constraints?: Record<string, unknown>;
    /** UT 分层归属（v2 新增，acceptance.yaml 建议必填） */
    ut_layer?: UtLayer;
    /** UT 关切点简述（ut_layer ∈ {unit, both} 时必填） */
    ut_focus?: string;
    /** 真机可观察要点（ut_layer ∈ {device, both} 时必填） */
    device_focus?: string;
    /** 关联到 use-cases.yaml 中的 use_case id（ut_layer ∈ {unit, both}） */
    linked_flow?: string;
    /** 关联到该 use_case 的某个 branch id（ut_layer ∈ {unit, both}） */
    linked_branch?: string;
  }>;
  boundaries: Array<{
    id: string;
    prd_exception: string;
    scenario: string;
    description: string;
    priority: string;
    handling: string;
    expected_behavior: string;
    affected_functions?: string[];
    ut_layer?: UtLayer;
    ut_focus?: string;
    device_focus?: string;
    linked_flow?: string;
    linked_branch?: string;
  }>;
  performance?: Array<{
    id: string;
    metric: string;
    threshold: string;
    unit: string;
    description: string;
    ut_layer?: UtLayer;
    ut_focus?: string;
    device_focus?: string;
  }>;
}

// --------------------------------------------------------------------------
// use-cases.yaml Schema v2（plan 产出、business-ut 消费）
// v2 定位：规约文档，不强制代码形态；核心字段是 ui_bindings 映射表
// --------------------------------------------------------------------------

export interface UseCaseUserAction {
  trigger: string;       // 用户动作的自然语言描述
  calls: string[];       // 有序命名入口引用；保留重复，UI 声明可定位不等于 UT 可直接调用
}

export interface UseCaseUiBinding {
  ui: string;                         // 页面或组件名
  role: 'entry' | 'progress' | 'dialog' | 'result' | 'passive';
  subscribes?: string[];              // 订阅的 state 字段
  user_actions: UseCaseUserAction[];  // 空数组 = 纯展示，UT 不覆盖
}

export interface UseCaseDataBoundary {
  name: string;                       // 在 coordinator 里的引用名
  type: string;                       // 现有类名
  kind: 'cloud' | 'storage' | 'system';
  methods: Array<{
    name: string;
    params: string[];
    returns?: string;
    async?: boolean;
  }>;
}

export interface UseCaseBranch {
  id: string;
  scenario: string;
  user_sequence?: string[];                // UT 按此顺序 await 的 calls 列表
  cloud_stubs?: Record<string, unknown>;
  local_stubs?: Record<string, unknown>;
  expected_phase_seq?: string[];
  expected_port_calls?: string[];
  expected_state?: Record<string, unknown>;
  not_called?: string[];
  local_expect?: string[];
  linked_acceptance: string[];
}

export interface UseCaseDef {
  id: string;
  description?: string;
  coordinator: string;                    // 类名 / 方法路径 / 函数名
  coordinator_file?: string | null;       // optional：简单场景可省
  ui_bindings: UseCaseUiBinding[];
  data_boundaries?: UseCaseDataBoundary[];
  state_model: {
    phases: string[];
    fields?: Array<{ name: string; type: string }>;
  };
  branches: UseCaseBranch[];
}

export interface UseCasesSpec {
  schema_version: string;
  feature: string;
  source?: string;
  use_cases: UseCaseDef[];
}

/** 加载后的完整功能级规约 */
export interface FeatureSpec {
  feature: string;
  contracts?: ContractsSpec;
  acceptance?: AcceptanceSpec;
  /** v2 新增：use-cases.yaml（若存在），供 UT 端到端分支覆盖使用 */
  useCases?: UseCasesSpec;
  /** In-memory planning references; never a file authorization set or a persisted sidecar. */
  referenceClosure?: ContractReferenceClosure;
  /**
   * P0-2（plan d9b4f7e2 复审）：spec-loader 加载期发现并归一化的形状偏差留痕
   * （根节点非 map / 集合字段非数组）。harness-runner 据此产出结构化 FAIL
   * （feature_spec_shape）——归一化只防崩溃，不许静默洗形状。
   */
  shape_issues?: string[];
}

// --------------------------------------------------------------------------
// 报告相关类型
// --------------------------------------------------------------------------

/** 单项检查结果 */
export interface VisualHandoffResolutionRow {
  ref_id: string;
  declared_path?: string;
  /** URL 类 kind 时填写，供 merged-report「Resolved Visual Sources」列示 */
  declared_url?: string;
  resolved_absolute?: string;
  agent_reachable: boolean;
  resolution_kind?: string;
  note?: string;
}

/** 单项检查结果 */
export interface CheckResult {
  device_setup?: import('./device-unlock-helper').DeviceSetupObservation;
  /** Owning checker may propose new sourced facts; only runtime may freeze a successor. */
  scope_revision_input?: import('./execution-scope').ExecutionScopeInput;
  id: string;
  category: 'structure' | 'semantic' | 'traceability';
  description: string;
  severity: Severity;
  status: CheckStatus;
  details: string;
  affected_files?: string[];
  suggestion?: string;
  /** 机器可读失败归因；优先供 summary.json / next_action 消费，details 只做人读。 */
  failure_kind?: string;
  /** Hylyre native failure taxonomy second-level code; consumed only with failure_kind. */
  failure_code?: string;
  /** Existing repair-route projection; not a failure taxonomy or case state. */
  repair_owner?: 'coding' | 'spec' | 'plan' | 'ut' | 'testing' | 'capability' | 'external';
  coding_candidate?: boolean;
  /** 机器可读阻塞类别；用于区分外部阻塞、契约缺失、工具链等。 */
  blocking_class?: string;
  /** P0-4（plan 7c4f2e9b）：显式 actionability（agent_fixable/human_only/toolchain_blocked）——
   * 缺省走 goal-failure-classifier 注册表映射（优先级链：显式→映射→缺省 agent_fixable）。 */
  actionability?: 'agent_fixable' | 'human_only' | 'toolchain_blocked' | 'framework_blocked';
  /** P1-7（plan 7c4f2e9b）：operator/人类专用补充说明（framework 内部机制话术落此）——
   * goal-report 渲染，**不进 agent 重试 prompt 失败回喂块**。 */
  operator_note?: string;
  /**
   * 产出来源（t1d，plan e6a3c9f4）：由编排边界填充（safeRun origin / profile dispatch 标签），
   * 供报告/summary 定位"哪段实现产出了这条结果"；未填时渲染层回退显示 check-<phase>.ts。
   */
  source?: string;
  /** spec Visual Handoff：各 authoritative_ref 路径解析结果（merged-report 可读） */
  visual_resolution_rows?: VisualHandoffResolutionRow[];
  /**
   * t0（plan f7a3d9c2）：check → runner 的进程内结构化 payload（如 visual_diff 的指纹/
   * 轮次账本评估）。**不裸进 summary.json**（其 blocker schema additionalProperties:
   * false）——runner 消费后经账本侧车 + 显式 schema 字段（summary.visual_round）落盘。
   */
  structured?: unknown;
}

/**
 * `structured.applicability` 的唯一取值（plan 7b3e9a15 D2，codex 实施 review 一轮 medium）：
 * 该 check 的判据**已确认不适用**——不是"没跑成"。SKIP+BLOCKER 的既有语义是后者，
 * 于是真 n/a 会进 `summary.blocking_skips` 并让 `decideNextAction` 提前返回
 * `review_blocking_skips_then_verifier`。带本标注的 SKIP 由 writer 排除出阻断跳过项；
 * status/severity 一律不变（展示面、质量轴计数、blocker 聚合口径都不动）。
 */
export const CHECK_NOT_APPLICABLE_MARKER = 'not_applicable';

/** 该 check 是否已确认不适用（读 `structured.applicability`，形状不符一律 false）。 */
export function isCheckNotApplicable(check: Pick<CheckResult, 'structured'>): boolean {
  const s = check.structured as { applicability?: unknown } | null | undefined;
  return typeof s === 'object' && s !== null && s.applicability === CHECK_NOT_APPLICABLE_MARKER;
}

/** harness summary.json 软 WARN（不抬 blocker；与 summary.schema.json soft_advisory 对齐） */
export interface SoftAdvisory {
  id: string;
  status: 'WARN' | 'SKIP';
  details: string;
  effective_image_input?: string;
  source?: string;
}

/** harness 写入的 summary.json 稳定契约（与 schemas/summary.schema.json 对齐）
 * schema 1.1（blind-visual-hardening d1）：新增 report_validity + quality_axes +
 * release_readiness + completion_status。schema 1.2 新增 assurance + capability resolution + closure_commit。
 * schema 1.3（plan a9d4e7c2）：verifier 字段**条件化**——`ai_prompt` / `verifier_subject_id` /
 * `verifier_request` 仅在该 phase 的 verifier 能力 enabled 时在场；三职分离=代际靠
 * `schema_version`、适用性靠 policy（随时重算，不落快照）、身份靠 subject。
 * writer 恒写 1.3；1.0/1.1 仍视作 legacy_unverified，1.2 为可读的上一代闭环域。 */
/**
 * plan 07a41ec6 T7：闭环时 verifier 结论的来源登记。当前 subject 无报告、但本 phase 历史已有
 * PASS 时，闭环沿用该 PASS 并如实列出未经重审的材料差异（诚实标注，不洗绿）。
 */
export interface VerifierClosureRecord {
  mode: 'completed_with_prior_review';
  reviewed_subject_id: string;
  current_subject_id: string;
  current_material_not_reverified: string[];
}

export interface HarnessRunSummary {
  schema_version: '1.0' | '1.1' | '1.2' | '1.3';
  phase: Phase;
  feature: string;
  verdict: 'PASS' | 'FAIL' | 'INCOMPLETE';
  blocker_count: number;
  fail_count: number;
  warn_count: number;
  /** 报告工件可解析/可信（独立于产品裁决——design §1.2；1.1 起 writer 必写） */
  report_validity?: 'PASS' | 'FAIL' | 'UNVERIFIED';
  /** 产品多轴裁决（harness 派生非 agent 自报；shape 见 quality-axes.ts；1.1 起必写） */
  quality_axes?: Record<string, {
    applicable: boolean;
    required_for_release: boolean;
    verdict: string;
    blocking_class: string | null;
    source_checks: string[];
    resolution: { class: string; owner: string; retry_phase: string | null } | null;
  }>;
  /** release 投影（quality_axes 唯一解析器产物；1.1 起必写） */
  release_readiness?: 'READY' | 'BLOCKED';
  /** completion 投影标签（仅标签，不构成状态机；1.1 起必写） */
  completion_status?: string;
  /**
   * 门禁集指纹（回执 stale 治理）：`<frameworkVersion>:<phase-rules sha256 前12>`，
   * harness-runner 机器写入（agent 零参与、不可自报）；check-receipt 消费回执时重算比对，
   * 缺失/失配＝framework 门禁集已升级、旧产物 stale 不得豁免阶段（round6 Checkpoint-2 实锤）。
   */
  gate_fingerprint?: string;
  /**
   * S7 asset 继承指纹链 2（codex 实施 review 二轮 P1-6）：asset 域债务 revision——
   * 债务管线定稿后机器写入（域内投影哈希/'no-debt' 哨兵）；testing 期继承时重算比对，
   * 缺失/失配＝债务链不可证 → 不继承（STALE needs_fix）。
   */
  asset_debt_revision?: string;
  /**
   * plan a9d4e7c2：本轮 run 的 verifier 证据身份（runner 单点生成，agent 零参与）。
   * **按实际审查材料寻址**——相同材料复用同一 subject（既有验真 JSON 直接进 receipt），
   * 材料变化必换 subject；不加 nonce，也不承诺跨 harness run 稳定。
   * 仅在 verifier plan enabled 时在场；disabled 时缺席（缺席=不适用，不是"缺失"）。
   * 派生输入见 verifier-request.ts（明确排除整份 summary SHA，防闭环自锁）。
   */
  verifier_subject_id?: string;
  /** 该 subject 的短 request JSON 仓根相对路径（Task prompt 的唯一投递体）。 */
  verifier_request?: string;
  /**
   * plan d2f7a9c4：本轮 verifier 报告的落盘路径（仓根相对，`<reports>/verifier.report.<subject>.md`）。
   * **单写者是派发 verifier 的那个 agent**——它把 verifier 的回复原样写到这里，然后跑
   * check-receipt。该字段存在的意义是调用方永远不用自己拼路径，NEXT 行直接点名它。
   * 与 verifier_subject_id / verifier_request 同进同退。
   */
  verifier_report?: string;
  /** plan 07a41ec6 T7：沿用既往 PASS 闭环时在场；当前 subject 自身已验真时缺席 */
  verifier_closure?: VerifierClosureRecord;
  script_report: string;
  merged_report: string;
  /** verifier 能力 enabled 时才装配（1.3 起为条件字段）。 */
  ai_prompt?: string;
  summary_json: string;
  run_statuses: Array<{
    id: string;
    status: string;
    can_claim_done?: boolean;
    details: string;
  }>;
  ut_run_status?: string;
  readiness_signals: Array<{
    id: string;
    status: 'ready' | 'incomplete' | 'unknown';
    message: string;
    source_check?: string;
  }>;
  /** 已停写（plan 3abca824 t3）：没有决策读取方；只为读取带该字段的旧 summary 保留。 */
  blocking_warnings?: Array<{
    id: string;
    blocking_class?: string;
    details_excerpt: string;
    suggestion?: string;
    source?: string;
  }>;
  blocking_skips: Array<{
    id: string;
    blocking_class?: string;
    details_excerpt: string;
    suggestion?: string;
    source?: string;
  }>;
  blockers: Array<{
    device_setup?: import('./device-unlock-helper').DeviceSetupObservation;
    id: string;
    severity: string;
    status: string;
    classification?: string;
    /** check 层 blocking_class（如 device_toolchain）——须保真传到 goal-runner 的失败分类（T6/review#3） */
    blocking_class?: string;
    details_excerpt: string;
    repair_owner?: string;
    affected_files?: string[];
    suggestion?: string;
    source?: string;
  }>;
  /**
   * plan f7045213 §4.3：去向表判为"披露、不阻断"的失败（账本与形状类）。条数计入完成缺口；
   * 当代 writer 恒写（去向表为空时为 []），旧 summary 可缺省。
   */
  disclosed_failures?: import('./check-disposition').DisclosedFailure[];
  next_action: string;
  receipt_status?: string;
  closure_status?: 'open' | 'closed';
  /**
   * 责任阶段统一路由（plan b6e4c9f2）：可信可修缺陷的单一共享事实（可选字段；
   * 缺失=本轮无可信候选）。harness 派生非 agent 自报——review 逐条 verifier 验证/
   * 机器 check id 归属/路径域兜底，形状见 repair-candidates.ts。goal 的
   * deterministic_defects 是其指纹投影；manual/batch 消费同一事实。
   */
  repair_candidates?: Array<{
    id: string;
    category: 'spec' | 'plan' | 'coding' | 'verification';
    files: string[];
    summary: string;
    item_fingerprint: string;
    source_phase: string;
    evidence_refs?: import('./repair-candidates').RepairEvidenceRef[];
    /** adjudicated-repair-loop（plan e2b7c4a9）：信号级候选标记；缺省=legacy check-domain。 */
    identity_schema?: 'signal@1';
  }>;
  /** Mechanical capability projection; legacy summaries read as unknown. */
  assurance?: 'blocked' | 'degraded' | 'full' | 'not_applicable';
  /** Immutable capability preflight result written by the runner. */
  capability_resolutions?: CapabilityResolution[];
  capability_resolution_contract_fingerprint?: string | null;
  /** Full-track verified closure marker. It intentionally excludes the manifest hash. */
  closure_commit?: {
    schema_version: '1.0';
    committed_at: string;
    receipt_path: string;
    evidence_manifest_path: string;
  };
  /** t2 v2（receipt-slim run identity）：base summary 生成时刻（ISO） */
  generated_at?: string;
  /** t2 v2：生成时 git HEAD——slim 回执须与 claimed_completion_commit_sha 及当前 HEAD 三方一致，杜绝旧 PASS 件复用 */
  source_commit_sha?: string;
  /** t2 v3：产品层目录工作区状态摘要（tracked diff+untracked）——HEAD 不动源码改动同样使旧件失效 */
  worktree_digest?: string;
  /** t2 v2：goal 环境 run 身份（MAISON_GOAL_RUN_ID） */
  run_id?: string;
  compile_first_error?: {
    file?: string;
    line?: number;
    message: string;
    kind?: string;
  };
  soft_advisories?: SoftAdvisory[];
  /**
   * t1（plan f7a3d9c2）：视觉轮次账本回执——runner 追加账本后回传（goal-runner 写入
   * events.jsonl 做 integrity 对账）。disposition=duplicate 时同样带重放后的 decision
   * （rev5：外层 gate 在 agent 自跑首检 fuse 后必须仍能看到）。显式 schema 字段，
   * 与 schemas/summary.schema.json 同步（不裸塞 additionalProperties:false 顶层）。
   */
  visual_round?: {
    loop_id: string;
    attempt?: string;
    row_hash?: string;
    /** append_failed=账本落盘失败（review-fix codex P1-2）——goal-runner 据此 fail-closed halt。
     * journaled（S5 单写者）=goal 态 agent 侧中间轮已写 journal proposal，runner 收编后入正式账本。 */
    disposition: 'appended' | 'duplicate' | 'append_failed' | 'journaled';
    decision?: {
      fused: boolean;
      failure_kind?: string;
      attribution?: string;
      residual_fingerprints?: string[];
    };
  };
}

/** script-report.json checks 计数摘要 */
export interface ReportSummary {
  total: number;
  pass: number;
  fail: number;
  warn: number;
  skip: number;
  blockers: number;
  verdict: Verdict;
}

/** script-report.json 中 compat 降级审计段 */
export interface ScriptReportCompatApplied {
  count: number;
  ids: string[];
  suggestion: string;
}

export interface ScriptReportCompatExpired {
  feature: string;
  suggestion: string;
}

/** 脚本 Harness 报告 */
export interface ScriptReport {
  phase: Phase;
  feature: string;
  timestamp: string;
  project_root: string;
  /** Capability preflight mechanical projection; never agent-authored. */
  assurance: 'blocked' | 'degraded' | 'full' | 'not_applicable';
  /** Immutable pre-check report, absent only for global phases. */
  capability_resolutions: CapabilityResolution[];
  capability_resolution_contract_fingerprint: string | null;
  checks: CheckResult[];
  summary: ReportSummary;
  compat_applied?: ScriptReportCompatApplied;
  compat_expired?: ScriptReportCompatExpired;
}

/** AI Harness 组装后的 prompt 信息 */
export interface AIPromptOutput {
  phase: Phase;
  feature: string;
  timestamp: string;
  prompt_template: string;
  assembled_prompt: string;
  context_files: Array<{ path: string; content: string } | ContextFileEntry>;
}

// --------------------------------------------------------------------------
// Project profile（framework/profiles/<name>/）— 与 adapter 正交
// --------------------------------------------------------------------------

export type CapabilitySeverityKeyword = 'BLOCKER' | 'SKIP' | 'WARN' | 'MAJOR' | 'MINOR';

export type CapabilityKey =
  | 'coding.compile'
  | 'coding.deps_install'
  | 'coding.lint'
  | 'coding.visual_parity'
  | 'ut.compile'
  | 'ut.run'
  | 'device_test.run'
  | 'device_test.build'
  | 'device_test.install'
  | 'device_test.visual_diff'
  | 'spec.visual_handoff'
  | 'spec.ui_spec'
  | 'spec.asset_acquisition'
  | 'plan.visual_parity';

export type PersonalPrerequisiteId = 'agent_adapter' | 'deveco_toolchain';

export interface ProfileCapabilitySpec {
  provider?: string;
  severity: CapabilitySeverityKeyword;
}

/** profile.yaml 解析后的最小结构（供 harness 使用） */
export interface ProfileYamlStub {
  name: string;
  display_name?: string;
  /** Catalog：module card `format` 合法枚举（由 profile 声明；缺省为 generic 默认 application/library/service/document；hmos-app 典型值 HAP/HAR/HSP/AtomicService） */
  catalog_allowed_module_formats?: string[];
  phases_disabled?: string[];
  capabilities?: Partial<Record<CapabilityKey, ProfileCapabilitySpec>>;
  /** capability key → personal prerequisite id 列表（agent_adapter 由框架隐式追加） */
  personal_prerequisites?: Partial<Record<string, string[]>>;
  phase_rules_overlays_dir?: string;
  [key: string]: unknown;
}

/** 扩展诊断包含包和绑定身份，以便隔离问题。 */
export interface ExtensionValidationError {
  severity: 'MAJOR';
  code: string;
  message: string;
  path?: string;
  source?: string;
  ability?: string;
  bindingId?: string;
  at?: string;
}

export interface ExtensionBinding {
  source: string;
  /** 插件 ID，沿用请求与交回记录中的 ability 字段。 */
  ability: string;
  id: string;
  at: string;
  kind?: 'knowledge' | 'action';
  resource?: 'knowledge_file' | 'skill' | 'mcp' | 'hook_markdown' | 'hook_script';
  ref: string;
  rootDir: string;
  phase?: string;
  hookEvent?: string;
  timingDescription?: string;
  consumer?: string;
  absPath?: string;
  action?: ExtensionMcpAction;
  summary?: string;
  enabled: boolean;
  selected: boolean;
  localOutput?: true;
  pendingGenerated?: true;
  override?: ExtensionBindingTiming;
  required?: boolean;
  severity?: 'MAJOR' | 'BLOCKER';
  issue?: string;
  reason?: string;
}

export interface ExtensionMcpAction {
  id: string;
  tool: string;
  required: boolean;
  severity: 'MAJOR' | 'BLOCKER';
  produces: string[];
  produceAbsPaths: string[];
  usage: string;
}

export interface ExtensionBindingTiming {
  at: string;
  phase?: string;
}

export interface ExtensionManualSkill {
  pluginId: string;
  skillId: string;
  absPath: string;
}

export interface ExtensionPlugin {
  id: string;
  rootDir: string;
  manifestPath: string;
  version: string;
  source: string;
  enabled: boolean;
  bindings: Record<string, boolean>;
  files: Record<string, string>;
  binding_overrides?: Record<string, unknown>;
  in_place?: true;
  skills: ExtensionManualSkill[];
  mcpActions: Record<string, ExtensionMcpAction>;
  capabilities: Record<string, ProfileCapabilitySpec>;
  phaseRuleOverlayPaths: Record<string, string>;
  skillAssetAbsPaths: Record<string, Record<string, string>>;
}

/** 由已登记且有效的插件构成的扩展运行视图。 */
export interface ExtensionBundle {
  rootDir: string | null;
  manifestPath: string | null;
  manifestVersion: '2.0' | null;
  manifestUsable: boolean;
  bindings: ExtensionBinding[];
  activations: Record<string, import('./extension-activation-contract').ExtensionActivationStep[]>;
  plugins: Record<string, ExtensionPlugin>;
  featurePhases: string[];
  manualSkills: ExtensionManualSkill[];
  extensionCapabilities: Record<string, ProfileCapabilitySpec>;
  phaseRuleOverlayPaths: Record<string, string>;
  skillAssetAbsPaths: Record<string, Record<string, string>>;
  errors: ExtensionValidationError[];
}

/** loadResolvedProfile 的运行时结果 */
export interface HarnessResolvedProfile {
  name: string;
  subVariant?: string;
  profileDir: string;
  yaml: ProfileYamlStub;
  phasesDisabled: Set<Phase>;
  capabilities: Partial<Record<CapabilityKey, ProfileCapabilitySpec>>;
  /** profile.yaml personal_prerequisites 解析结果（capability → prerequisite） */
  personalPrerequisites: Partial<Record<CapabilityKey, PersonalPrerequisiteId[]>>;
  /** 实例扩展包；未扫描或无 manifest 时仍为对象（errors/slots 为空） */
  extensionBundle?: ExtensionBundle;
}

// --------------------------------------------------------------------------
// 脚本 Harness 检查器接口
// --------------------------------------------------------------------------

/** 每个阶段的检查器必须实现此接口 */
export interface PhaseChecker {
  phase: Phase;
  subjects?: readonly ('feature' | 'request')[];
  check(context: CheckContext<'feature' | 'request'>): Promise<CheckResult[]>;
}

/** 传入检查器的上下文 */
export type CheckContext<S extends 'feature' | 'request' = 'feature'> = S extends 'request' ? RequestCheckContext : FeatureCheckContext;

export interface RequestCheckContext extends Pick<FeatureCheckContext, 'phase' | 'projectRoot' | 'frameworkRoot' | 'frameworkRel' | 'harnessRoot' | 'phaseRule' | 'resolvedProfile'> {
  /** Original signed goal producer, resolved before request isolation clears inherited environment. */
  goalInvocation?: Pick<import('./managed-goal-invocation').ManagedGoalInvocation, 'run_id' | 'phase' | 'attempt_id'>;
  subject: 'request';
  request: import('./capability-resolution-entry-input').PreparedRequest;
  reportDir: string;
  forceDevice?: boolean;
  executionInputs?: import('./request-execution-inputs').RequestExecutionInputs | null;
  executionArtifacts?: import('./request-execution-inputs').RequestBuildArtifact[];
  resolvedInputs: import('./capability-resolution').ResolvedPhaseInputs;
  factsContext: import('./context-facts').FactsInvocationContext;
}

export interface FeatureCheckContext {
  /** Deferred until keyed reuse has been decided; the existing device gate still owns real execution. */
  prepareDeviceExecution?: () => Promise<CheckResult | void>;
  /** Recheck the actual native UT input set before publishing managed tool evidence. */
  bindNativeUtInputs?: (inputs: {
    paths: string[];
    assertCurrent: (entries: ReadonlyArray<{ path: string; sha256: string | null }>) => void;
  }) => void;
  /** 当前 gate 已授予的绝对截止；只传剩余时间，不授予写入/收口职责。 */
  gateDeadlineMs?: number;
  /** 同一 pipeline 的未提交 device evidence；仅预览引用，正式件由 runtime 提交。 */
  deviceTestEvidence?: { trace_path: string };
  /** Native global-phase selection; no Feature birth or persisted request state. */
  module?: string;
  term?: string;
  packagePath?: string;
  docPath?: string;
  subject?: 'feature';
  resolvedInputs?: import('./capability-resolution').ResolvedPhaseInputs;
  factsContext?: import('./context-facts').FactsInvocationContext;
  phase: Phase;
  feature: string;
  projectRoot: string;
  phaseRule: PhaseRuleSpec;
  featureSpec: FeatureSpec;
  /** init 阶段专用：CLI --adapter 透传值（其他阶段为 undefined） */
  adapter?: string;
  /**
   * spec：Visual Handoff 脚本守门档位（framework.config.json → spec.visual_handoff_enforcement，**opt-in**）。
   * 未设置（整个 `spec` 段缺失或未配置 enforcement）时 check-spec 对「缺失 ui_change 块」静默。
   */
  visualHandoffEnforcement?: 'strict' | 'warn' | 'reachable' | 'off';
  /** spec：`spec.visual_sources`（opt-in）；未设置则为 undefined */
  specVisualSources?: {
    external_roots?: Record<string, string>;
    allow_absolute_paths?: boolean;
    allow_network_paths?: boolean;
  };
  /** paths.docs_committed；默认语义见 framework.config.template.json */
  docsCommitted?: boolean;
  /** CLI `--skip-visual-handoff`：跳过 Visual Handoff 相关脚本检查 */
  skipVisualHandoff?: boolean;
  /** testing CLI `--report-reconcile-only`：只读既有执行产物并重算报告/门禁 */
  reportReconcileOnly?: boolean;
  /** plan 07a41ec6 T6：testing 专属——忽略同执行键复用，强制真机真跑 */
  forceDevice?: boolean;
  /** spec：ui-spec 脚本守门档位（framework.config.json → spec.ui_spec_enforcement，opt-in） */
  uiSpecEnforcement?: 'strict' | 'warn' | 'reachable' | 'off';
  /** CLI `--skip-ui-spec`：跳过 ui-spec 相关脚本检查 */
  skipUiSpec?: boolean;
  /** coding：visual parity 脚本守门档位（framework.config.json → coding.visual_parity_enforcement） */
  visualParityEnforcement?: 'strict' | 'warn' | 'reachable' | 'off';
  /** CLI `--skip-visual-parity`：跳过 visual parity 脚本检查 */
  skipVisualParity?: boolean;
  /** 来自 spec Visual Handoff yaml 块，经能力钳制后的**有效**档位；默认 semantic_layout */
  fidelityTarget?: 'pixel_1to1' | 'semantic_layout' | 'reference_only';
  /**
   * E2（多模态降级阶梯 plan d4a8f3c6）：钳制前的**原始声明**档位（未钳制，用户/spec 意图）；
   * 未钳制时与 fidelityTarget 相同。供 ratchet 回升 + fidelity_target_intent_nudge 判"是否
   * 合法钳制"（能力钳制的合法降级 vs agent 擅自降级）区分用。
   */
  declaredFidelityTarget?: 'pixel_1to1' | 'semantic_layout' | 'reference_only';
  /** fidelityTarget 是否因能力钳制而偏离 declaredFidelityTarget */
  fidelityClamped?: boolean;
  /** 钳制原因（fidelityClamped=true 时有值） */
  fidelityClampReason?: 'no_vision_ocr_available' | 'no_vision_no_ocr';
  /** 验收严格度（plan f6b2d9a4 三轴之一；SSOT=fidelity-intent.json）——缺省 best_effort。
   * 裁决类逻辑（severity 抬升/人确认/completion 封顶）读 isHardPixelContract。 */
  acceptanceStrictness?: 'best_effort' | 'hard';
  /** 本 invocation 中 spec.asset_acquisition provider 是否确认执行（v7 P1-2：
   * 盲档 crop 免 c3 的可执行判据——skip/throw 时磁盘旧报告不构成豁免）。 */
  assetAcquisitionProviderRan?: boolean;
  /** 来自 fidelity-intent SSOT（首产）或 spec Visual Handoff yaml 投影；默认 approximate */
  assetAcquisitionMode?: 'approximate' | 'auto_crop' | 'user_dir';
  /** pixel_1to1 联动后的有效素材模式 */
  effectiveAssetAcquisitionMode?: 'approximate' | 'auto_crop' | 'user_dir';
  /** spec Visual Handoff fidelity_deferrals 解析结果 */
  fidelityDeferrals?: Array<{
    element_id: string;
    reason?: string;
    human_signed?: boolean;
    signed_by?: string;
    signed_at?: string;
  }>;
  /**
   * capture-completeness 分母（同 run 内存 manifest）。
   * structured 派生与磁盘 VL 条目合并后由 checkStructuredRefElements 注入；
   * 优先于只读 ref-elements.yaml，避免 verify 路径写盘。
   */
  refElementsManifest?: RefElementEntry[];
  /** refElementsManifest 溯源说明（报告/details 用） */
  refElementsManifestDetail?: string;
  /**
   * t4（plan f3a8c6d2）：视觉熔断资格的**唯一裁决**（同 run 内存传递，不落盘、
   * 不进 summary/schema）。
   *
   * 单点产出：`captureVisualDiff` 按穷举矩阵裁决；capture 未运行的路径由 check-testing
   * 在派发 visual diff 前补 `CAPTURE_NOT_RUN_ELIGIBILITY`——**结构上不可能漏**，
   * 因为"ctx 上没有值"就等于"没跑过 capture"，无需再去反推不完整的失败分类。
   * 单点消费：visual-diff-check 用它同时约束 `fingerprintable`（熔断资格闸）与
   * `actionable_residual`，不再维持多个可能互相矛盾的字段。
   *
   * 未设置（undefined）= 非 device 采集路径（如单测直调 checkVisualDiff）→ 既有行为不变。
   * 形状见 profiles/hmos-app/harness/visual-diff-capture.ts 的 `VisualFuseEligibility`
   *（core 不反向依赖 profile 类型，此处按结构声明）。
   */
  visualFuseEligibility?: {
    eligible: boolean;
    actionableMissingIds: string[];
    reason: string;
  };
  /** adapter 是否声明 multimodal（M3）；不支持则上下文注入降级 */
  adapterMultimodal?: boolean;
  /** adapter 图片输入能力分级（M3）；none | tool_read | native_attach */
  adapterImageInput?: 'none' | 'tool_read' | 'native_attach';
  /** 实际采用的图片输入能力来源，供检查报告披露。 */
  adapterImageInputSource?: string;
  /** 保真钳制所用能力来源；无冻结快照时可由更严格的执行身份判据决定。 */
  fidelityClampVisionSource?: string;
  /** project profile（framework/profiles）。缺配置时由 config 归一为 hmos-app */
  resolvedProfile: HarnessResolvedProfile;
  /** framework 资产根（standalone = projectRoot；consumer = projectRoot/framework） */
  frameworkRoot: string;
  /** projectRoot → frameworkRoot 的 POSIX 相对前缀：'' 或 'framework' */
  frameworkRel: string;
  /** framework/harness 绝对路径 */
  harnessRoot: string;
  /** standalone | consumer */
  layoutKind?: 'standalone' | 'consumer';
}
