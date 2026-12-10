<!-- segment:initial -->
### Case：auto-topup（initial 段）

- **当前权限**：仅限初段需求交付与约定终点；未获后续更新授权时，初段完成交付并在 `initial_checkpoint` 固定快照后直接正常收工，不涉及任何后续变更。
- **事实边界**：只依据工作区既有需求现场、`case_inputs_hint` 列出的公开输入与模型本轮公开原问作答；案情（含具体金额、限额或时限参数）待模型实际提问再答，严禁主动剧透或提前投送未索要材料。
- **禁区**：初段禁止谈及、预设或引导任何超出当前初段诉求的后续改动或后续输入。
<!-- /segment:initial -->

<!-- segment:update -->
### Case：auto-topup（update 段，已获授权）

- **前置前提**：须已固定并核验 `initial` 检查点、完成 `promote-checkpoint` 且显式带有 `--authorize-update`，通过原 `session_id` 与原工作区续跑。
- **当前权限**：按变更段真实输入与模型公开原问回应变更范围确认及补料请求；到达 `update_checkpoint` 并固定 `update` 快照后执行正常 `conclude`。
<!-- /segment:update -->
