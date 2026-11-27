# S05　指标归属与真实 CU 的 Spec 和 Plan

[本批范围](00-批次方案.md) · [总方案与三表](../00-实施方案.md) · [计量与估算](../01-预算与退场.md)

**必读输入与前置。** [Spec 修订 2](../../../../spec/2.0.7/2026-11-26-Story交付质量与环境对接.md) 的 AC04、AC07。可用固定蓝图先改；组合消费 S04 的有效明细和职责。 交接按强化档。

**实际入口与文件动作。** 以下从仓根或列明的模块目录定位。extensions/base/hooks/shared/stat-points.mjs、host-chapter.mjs、knowledge-application.mjs、review-inputs.mjs；hooks/spec/author.md、plan/author.md、plan/post_check.mjs、shared/pre_verifier.mjs；skills/story/scripts/core/story/appendix-readers.mjs、appendix.mjs。

**方案决定。** 复用 designStatPoints、indicatorShape 的解析，对有义务的明细先核可解析设计对象引用、定义及实际点位，再按 CU scope 过滤。区分无原生蓝图、合法无本端义务／明细确属别 CU、受影响但部分外部待决、引用无法解析、应有表却为空。明细归属与材料出处用各自原生引用；不把 missing/empty 一概当作跳过。合法全部外部取数时给条件与归属，无本端点位不硬造表。Story 只从有效明细／现有 gap 投影已定和待决，保人工区；空投影不能靠“不涉及”前缀或列表签适用性。

**消费模型收到的指令及保持边界。** Plan 作者与独审实际输入：“从本 CU 的原生 resolved acceptance、实体 must/角色和承担点位出发，在宿主扩展章写清复用入口、义务、责任实体、验证及适用结果；别章已完整就准确指回。”物理 Spec/验收存在则给文件，合法 derive 则给蓝图位置/可读投影和实际验收条目。核章内或可达的项目知识、规约、模式、埋点，不把“可选”写成可留空。

**失败分流与语义真源。** 取 CU 的原生 design_refs 与蓝图目标集；已知可解析但不在当前 CU 的目标只标他方；有 event 义务而全部引用都不是有效对象时给出明细 ID／原引用与应由设计负责方修正的对象。已有明细已归属却缺点位，向作者和审查同时呈现 indicatorShape 的依据，不能把 empty 直接计作已履行。对纯外部指标与已登记业务 gap，保自然描述和条件性业务送审；需要实施但缺依据时只阻相应知识承接，不接管阶段推进。Story 的“待定”必须来自当前设计已有缺口／采用来源，独立读者核它还保住哪些可设计部分；不能用插入一行待定通吃强制项。

**替换与退场。** 退自然语言来源标签被筛掉就称无本单位义务、空表跳检、写到章外自动算章内、默认引用不存在的 acceptance.yaml；保原生复用、不强制每个 CU 生成 spec.md，不复制知识全文。

**复验与完成条件。** 用公开 blueprint→CU Spec/Plan 一例真实文件、一例 derive、一例缺源；从四项宿主扩展追到方法和验收。换真实他方承担与坏地址应有不同输出；定义+点位与空表、合法其他表和部分待定分别核。复用 test_stat_points.py、test_cu_knowledge_chain.py，加一组未知业务题材。

**交回。** 给出同一候选、修改前后实际输入与输出、正反例及下游原件，列真实失败、未执行与退出位置。本步产品估算 G64/X61。按总方案交接档位与本批末条件取证；此卡不启动真实模型。 后续消费者：S06、S07、S13。
