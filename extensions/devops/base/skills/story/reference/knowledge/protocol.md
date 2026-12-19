# 在决定前找项目依据

本页路径中 `/devops/base/` 之前的目录就是 `<ext>`。也可从工程根的 `framework.config.json` 读 `paths.extension_dir`，未配置时用 `doc/extensions`。选型、跨模块协作或直接改代码前，替换目录后在工程根运行 `node "<ext>/devops/base/hooks/shared/knowledge-task.mjs"`。默认安装可直接运行 `node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。

即使退出码非零也读输出。按 enabled 中的 applies_when 找会改变眼前决定的原件，path 相对工程根。对照 issues 的路径说明哪项选择缺依据，有据部分继续。无脚本权限就读 `<ext>/devops/knowledge/manifest.yaml`，仅打开 enabled 为 true 的文件，这里的 path 相对清单目录。读文件头的 kind 和 applies_when，再读完适用段及末尾例外。遇截断按标题或行号续读。

- facts 给接口、能力边界和实际用法。沿工程调用核参数、返回和副作用。
- constraints 给条件、限制和例外。把触发条件与相邻合法输入分别代入。
- patterns 给协作角色和交接。核前提是否成立，再定谁发起、谁持有结果、谁负责恢复。

遇到上下篇，先对照上篇的适用和排除条件，再按同一条件读下篇的做法、责任和验证。把改变选择的原件位置、适用结果和例外交给正式设计对象及验收。直改在实现与验证中兑现。知识提到的旧阶段或表格说明要交什么内容，只在原委托点名时另交独立规格或方案。
