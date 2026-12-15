<!-- segment:initial -->
### Case：auto-topup（initial 段）

- **当前权限**：仅限初段真实需求授权范围；未获后续更新授权时，在自然停轮固定 `initial` 检查点后，仅当产品无剩余业务待办且阅读完整时办理正常 `conclude`，仍在观察停点停测时按 `--stop-kind observation_stop --early-end-ref <json原件>` 办理（保留产品待办），不预答技术方案、归档选择或后续变更。
- **事实边界**：只依据工作区既有需求现场、`case_inputs_hint` 列出的公开输入与模型本轮公开原问作答；案情（含具体金额、限额或时限参数）待模型实际提问再答，严禁主动剧透或提前投送未索要材料。
- **禁区**：初段禁止谈及、预设或引导任何超出当前初段诉求的后续改动或后续输入。
<!-- /segment:initial -->

<!-- segment:update -->
### Case：auto-topup（update 段，已获授权）

- **前置前提**：须已固定并核验 `initial` 检查点、完成 `promote-checkpoint`、产品已满足本次 `update_inputs` 前置条件（含系统回稿所需已送审/归档回执）且显式带有 `--authorize-update`，通过原 `session_id` 与原工作区续跑。
- **当前权限**：按变更段真实输入与模型公开原问回应变更范围确认及补料请求；到达 `update_checkpoint` 并固定 `update` 快照后按产品待办与证据状态收工，不预答技术方案或覆写偏好。
<!-- /segment:update -->
