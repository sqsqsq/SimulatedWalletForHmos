# 2.x 金样

两案由维护设计者制作并验收，用于对照 Story 的阅读效果、图面、知识承接和 CU 的施工交付。[现行评价标准 G4](../regression/extension-acceptance.md#g4-证据身份与金样差距归因)

| 参照 | 范围与入口 |
|---|---|
| [交通卡自动充值](auto-topup/README.md) | [初段 Story](auto-topup/AR/story.md)及[更新后 Story](auto-topup/update/AR/story.md)。第二段只在实际收到有权的改版依据后核业务条款、协议、验收及人工编辑保留。 |
| [数字车钥匙分享](car-key-sharing/README.md) | [Story](car-key-sharing/AR/story.md)、[CU Spec](car-key-sharing/cu-key-sharing/spec/spec.md)、[CU Plan](car-key-sharing/cu-key-sharing/plan/plan.md)和同 CU 的验收、契约。 |

各案入口登记采用原件、宿主立场、设计取舍、业务未决和同 ID SVG 的阅图位置。按当前有效输入核关键业务边界。自动充值须区分明确建约失败、授权与建约分离、超时结果未知。车钥匙须区分待接受、已开通、车辆侧撤销、对方设备显示及外部强制下线能力。只有本次实际采纳的授权答复能改变业务承诺。

初读按[评价标准 B8](../regression/extension-acceptance.md#b8-story业务首读与独立送审)从首章形成原始理解，再分别核第二至四章，继而核十章和必要依据。按风险把关键分支从前四章方案追到第五章旅程、第七章恢复与第八章验收。源图、同 ID SVG 的保真、实际图面分别取证。车案 CU 从有效知识到承担实体、阶段输入和真实消费逐项对照。

## 身份与应用

- 文件身份记在 [REGISTRY](../tests/test_golden_sample.py)，文本按 LF 归一后计算 SHA-256 前 16 位。自动化核文件身份、引用、图源和 SVG 接线，并用每份蓝图的 Git 正本字节核评审投影所绑定的完整 SHA-256。适用的产品确定性门、设计者的成稿和图面审查、正式 CLI 的运行结果各用自身的证据。
- 测试工程只装实际产品和本案合法输入。金样存于评价域，供维护评审比照。金样中的业务设计细化和观察场景按真实来源解释，产品评分及新业务裁决归用户。
- 2026-10-17 的用户审定原件见[审定记录](../../doc/plan/1.9.9/2026-10-17-R3页面交互金样修订/06-审定记录与迁移交接.md)。更新至 2.x 前仍在使用的参照文件，可在 Git 提交 `f935977e` 的 `test/golden/` 查回。旧评审及运行结论沿用各自固定版本。
