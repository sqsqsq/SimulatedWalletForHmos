# 发现与设计

取本页签发路径中 `/devops/base/` 前的目录替换 `<ext>`（默认 `doc/extensions`）。从工程根运行 `node "<ext>/devops/base/hooks/shared/knowledge-task.mjs"`，非零也读 enabled 和 issues。禁脚本时打开 `<ext>/devops/knowledge/manifest.yaml`，按清单目录找启用原件。选型前按 applies_when 读完整适用段和末尾例外，核事实中的真实接口、规约条件和模式角色。缺件说清哪个选择受影响。

有会议材料时按[会议原件读法](../../skills/story/phases/meeting-read.md#受管设计读原件)核本次原话、发言权限与本端影响。直接使用已签来源，不补造导入记录。

在本单原文里找会让结果不同的条件。谁作决定、什么时候生效、哪个对象受影响？同一句里若有各自独立的结果，分开判断，再看它们同时成立时会发生什么。把结论和原件位置写进实际负责的设计对象，验收要能识别只做对一半的情况。

一次解决相互依赖的动作与例外。例如动作已生效但回执丢失，先查实得，避免重复执行。确认尚未执行且允许重试时，验重试可完成。按本单实际条件写出两边的接收者、状态和次数。外方负责建设时仍核本端触发、回传和失败责任。

完整设计用 discovery.inputs.current_scope_items 和 discovery.requirement_traceability 关联来源、范围和目标。将接口和状态归属交给 design_views 节点或 runtime_data_flows 的 contracts，验法落到 acceptance。业务对端要拿到有效值，分别约定日志、提示、埋点可见内容和换账号后留存。多单元用 design_refs、target_predicates、verification_refs 分配责任，保留共同验收。

同版条件可见就复用。概括不清、前置缺失或材料矛盾时，先查工程调用和原件邻文，核表格限定和原型。把仍需裁定的分歧及影响合并问有权方，其余继续。

退修先核原答条件和反例，沿同一前提同步本单相关节点与验收，保留前提不成立时的合法路径。原件推翻意见时带位置和实得回原决定方。
