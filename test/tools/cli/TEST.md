<a id="cli-runtime-验证与同步"></a>

# CLI 运行库验证与同步

[通用运行库](../../../tools/cli/README.md)及本目录的 `tests/`、`fixtures/` 从中心仓同步。用 `tools/cli/.sync-stamp.json` 核对版本与提交。通用契约问题回中心仓修订。本页只维护本仓怎样验证和使用它。

## 只检查运行库

在仓根检查入口和契约，不需要真实模型账户。

```powershell
python -m pytest test/tools/cli -n auto --dist loadscope
python -m tools.cli.scripts.validate_clis
python -m tools.cli.worker --help
python -m compileall -q -j 0 tools/cli test/scripts
```

要核同步差异，在有中心源码的环境运行 `python C:/Users/kangz/.agents/tools/cli-runtime/sync.py --check .`。这里的路径是本机示例。

契约测试包含 fake CLI 的启动、事件读取、会话续行、终止与进程所有权验证；`worker --help` 另核子进程模块入口可解析。Story 消费方相关回归按 `test/TEST.md` §5 执行。

`tests/test_story_runtime_regression.py` 保留本仓同步前已有的日志流式读取、OpenCode 参数顺序和故障分类回归；这些回归已回到中心仓维护并随运行时同步。同步与验证结果见 `test/EVOLUTION.md` 的对应记录。

## 检查 Story 的实际调用

只看案例计划时，在仓根运行 `python test/scripts/run_multi_case.py plan --all --jobs 2`。预览不启动真实 Case。

运行真实案例前核[测试许可与起跑条件](../../TEST.md#2-起跑)。DSH 的请求模型名只作元数据，实际模型由 profile 决定。对照所选环境与[运行库说明](../../../tools/cli/README.md#permission-profiles)核实。
