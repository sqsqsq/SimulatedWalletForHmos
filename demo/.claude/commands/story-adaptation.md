---
# agent-maison:instance-extension-bridge {"kind":"command","bridgeId":"story-adaptation","pluginId":"devops","skillId":"story-adaptation","sourceRel":"doc/extensions/devops/base/skills/story-adaptation/SKILL.md"}
description: 实例扩展 Skill：story-adaptation
argument-hint: optional-args
---

# /story-adaptation 实例扩展

**用户输入**：$ARGUMENTS

从项目根执行准备命令。

~~~shell
npm --prefix "framework/harness" run extension -- prepare-skill --plugin devops --skill story-adaptation
~~~

仅在命令成功后，完整读取 [doc/extensions/devops/base/skills/story-adaptation/SKILL.md](<../../doc/extensions/devops/base/skills/story-adaptation/SKILL.md>) 并按其步骤执行。准备失败时报告命令输出并停止调用此 Skill。
