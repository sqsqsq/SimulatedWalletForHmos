---
# agent-maison:instance-extension-bridge {"kind":"command","bridgeId":"story-stats","pluginId":"devops","skillId":"story-stats","sourceRel":"doc/extensions/devops/base/skills/story-stats/SKILL.md"}
description: 实例扩展 Skill：story-stats
argument-hint: optional-args
---

# /story-stats 实例扩展

**用户输入**：$ARGUMENTS

从项目根执行准备命令。

~~~shell
npm --prefix "framework/harness" run extension -- prepare-skill --plugin devops --skill story-stats
~~~

仅在命令成功后，完整读取 [doc/extensions/devops/base/skills/story-stats/SKILL.md](<../../doc/extensions/devops/base/skills/story-stats/SKILL.md>) 并按其步骤执行。准备失败时报告命令输出并停止调用此 Skill。
