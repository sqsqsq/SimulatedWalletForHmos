# 在决定前找项目依据

本页路径中 `/devops/base/` 之前的目录就是 `<ext>`。也可从工程根的 `framework.config.json` 读 `paths.extension_dir`，未配置时用 `doc/extensions`。选型、跨模块协作或直接改代码前，替换目录后在工程根运行 `node "<ext>/devops/base/hooks/shared/knowledge-task.mjs"`。默认安装可直接运行 `node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。

即使退出码非零也读输出。按 enabled 中的 applies_when 找会改变眼前决定的原件，path 相对工程根。对照 issues 的路径说明哪项选择缺依据，有据部分继续。无脚本权限就读 `<ext>/devops/knowledge/manifest.yaml`，仅打开 enabled 为 true 的文件，这里的 path 相对清单目录。读文件头的 kind 和 applies_when，再读完适用段及末尾例外。遇截断按标题或行号续读。

- facts 给接口、能力边界和实际用法。沿工程调用核参数、返回和副作用。
- constraints 给条件、限制和例外。把触发条件与相邻合法输入分别代入。
- patterns 给协作角色和交接。核前提是否成立，再定谁发起、谁持有结果、谁负责恢复。

将改变选择的条件和原件位置交给实际负责的设计对象及验收。无蓝图直改时在实现和验证中兑现。
