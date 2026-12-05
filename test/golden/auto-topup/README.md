# 交通卡自动充值 · 全套金样

[初段 Story](AR/story.md)以单日 200 元送审。转到[续更 Story](update/AR/story.md)查看 300 元、停用后重签位置和人工补充如何同时保留。[CU 规格](cu-auto-topup/spec/spec.md)和[实现计划](cu-auto-topup/plan/plan.md)给出以后继续施工时所需的设计、六个钱包统计点的逐结果结算、验收和联调边界。

| 给谁 | 从哪里开始 |
|---|---|
| 产品与评审 | 先看初段的背景、范围、签约交接，再在续更稿核对协议、策略、验收和附录如何随新版一致变化 |
| 钱包研发与测试 | 从 CU 规格看验收边界，从计划看已有导航、账号、主题、清理及结算的具体落点 |
| 卡云和支付方 | [初段组件蓝图](blueprint/component-blueprint.yaml)及[评审投影](blueprint/component-blueprint.review.md)、[续更组件蓝图](update/blueprint/component-blueprint.yaml)及[评审投影](update/blueprint/component-blueprint.review.md)包含五个端云接口及接入缺口 |

## 事实和画面来自哪里

- [归档产品规则 RR90006](RR/prd.md)、[系统边界 SR90006](SR/design.md)及[预填 AR90006](AR/design.md)是初段业务输入。蓝图里的 `doc/features/AR90006/` 是规划的消费工程路径，在本目录可去掉此前缀定位材料。工程现状以本仓 [demo](../../../demo) 为准。
- [9 月 3 日澄清会](AR/story-src/meetings/交通卡澄清会记录-0903/23fdc64d/raw.md)确定改门限保留原签约。调高面额的验证和授权后建约失败的凭据复用仍待相应对端。RC1 [需求方设计问答](AR/story-src/answers/人工答复-v2.md)确认未实名的入口与续办、存量管理不随开关隐藏和初段单日上限。
- [产品 DOCX](.backups/local/inbox/交通卡自动充值.97b1ea3707be41a3.docx)内嵌十张 Case 界面参考。十张图的字节均可与 [Case 制图源码及 PNG](../../cases/auto-topup/visual-sources)中的同名 PNG 对应，属于随 Case 制作的原型。仓内 Demo 可证实导航、卡包、组件及账号等已有能力，新签和管理页面仍是本单新增。两期 Story 在对应流程和功能小节嵌入五张高保真交互设计稿，业务图承担变化、职责和结果。设计稿保留原稿身份，金额、入口位置与异常反馈采用当期 Story 正文及已定规则。
- 普通 Markdown 直接显示初段七张增强业务图。续更额外给出策略变更影响图。每张以同 ID 的正式 Mermaid 保存图义，原生 `canonicalStoryBytes` 可恢复正式字节。入口状态流程保留为 Mermaid。

## 续更裁定和观察终点

- [新版需求](update/inputs/交通卡自动充值-v2.docx)以 300 元替代初段单日上限。其余开关、实名和续办口径继续有效。
- [评审回稿](update/inputs/review-feedback.md)认可服务端判定和达限不计连续失败，要求补停用横幅的重新签约入口。发票入口暂缓，由运营接口人下个迭代给结论。
- [人工编辑样例](update/human-edit.md)是维护者用来核对更新期间保留人改的输入，其人工段落在更新稿中原样保留。
- [Case](../../cases/auto-topup/case.yaml)初段终点是送审及读回，后段配置为同会话续更。RC1 有初段发送并读回的记录，续更因检查点采集缺口未启动。此处 CU 是基于续更业务口径的理想施工参照，施工评审、生产联调、真实 UI 和埋点采集均待实际验证。
- [CU 绑定](cu-auto-topup/change-unit.yaml)指向 revision 2 和新版 300 元需求原件，并引用本单仍有效的早期业务决定。原生验收有 17 项常规标准与 7 项边界，宿主阶段检查可读取这些依据。Maison 的施工检查仍要求卡云提供改档正式契约、明确面额重验，补齐生产账号标识、支付接入、单条失败原因及系统设计同步。该结果允许阅读、评审和准备联调，正式施工准入仍以实际到件为条件。
