# 发现与设计

选型前从工程根运行 `node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。无脚本权限就打开 `doc/extensions/devops/knowledge/manifest.yaml`。按启用项回原件，读完适用段和末尾例外，核对真实接口、模式角色与协作次序。

在本单原文里找会让结果不同的条件。谁作决定、什么时候生效、哪个对象受影响？同一句里若有各自独立的结果，分开判断，再看它们同时成立时会发生什么。把结论和原件位置写进实际负责的设计对象，验收要能识别只做对一半的情况。

一次处理相互依赖的动作和例外。外方负责建设时仍核本端触发、回传和失败恢复。完整设计用 discovery.inputs.current_scope_items 和 discovery.requirement_traceability 关联范围、来源与目标。将接口、使用条件和状态归属写进 design_views 节点或 runtime_data_flows 的 contracts，验法落到 acceptance。多单元按 design_refs、target_predicates 和 verification_refs 分配责任，保留共同验收。

按接收者分别约定和验收。有权业务对端须得到有效值。日志、埋点和提示限制可见内容，本地留存核清会话结束或换账号后的清理。

同版条件完整可见就复用。只剩概括、指代不清或截断时，按位置回读原件和相邻例外，核会议更正、表格限定、原型邻文与实际调用。缺图、工程缺前置或材料冲突时，指出影响，把仍改变结果的决定合并交给有权方，先做有据部分。

先认这条意见改变了哪个判断。沿同一个对象及条件，找出本单中还会让人做错或验错的位置，一起修订。保留已有事实支持的其他情形。有冲突回原决定方。附原件位置，同步受影响节点和验收。
