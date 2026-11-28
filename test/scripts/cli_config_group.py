"""Validated Story test CLI configuration groups.

This module contains no credentials.  It only validates the ordered CLI/model
selectors that the unified ``tools.cli`` registry consumes.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

#: 测试域维护的 DSH 单项 interactive 配置层（仅禁用 tool-goal，不含旧 verifier preset）；
#: start 与 resume 引用同一 runner 侧绝对路径（开工裁定 Q2）。
DSH_INTERACTIVE_PATCH = (Path(__file__).resolve().parents[1] / "config" / "dsh-interactive.patch.yml").resolve()
#: suite 生成的调用配置快照；只收需要改调用参数的宿主，其余宿主照用中央注册表。
CLI_REGISTRY_ENV = "STORY_CLI_REGISTRY"
#: 中央 CLI 注册表（tools.cli 的默认配置）
CENTRAL_REGISTRY = Path(__file__).resolve().parents[2] / "tools" / "cli" / "config" / "clis.json"


def load_cli_group(config: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    cli = config.get("cli") or {}
    raw = cli.get("configurations")
    if not isinstance(raw, list) or not raw:
        raise SystemExit("[runner] cli.configurations 必须是非空有序列表")
    configurations: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise SystemExit(f"[runner] cli.configurations[{index}] 必须是映射")
        value = {key: str(item.get(key) or "").strip()
                 for key in ("id", "name", "model", "profile")}
        missing = [key for key, field in value.items() if not field]
        if missing:
            raise SystemExit(
                f"[runner] cli.configurations[{index}] 缺少: {', '.join(missing)}")
        if value["id"] in seen:
            raise SystemExit(f"[runner] CLI 配置 id 重复: {value['id']}")
        seen.add(value["id"])
        limit = item.get("limit")
        if limit is not None:
            # 启动时交给 opencode 的模型上限：它按层校验，context、input、output 三项都要给
            keys = ("context", "input", "output")
            if value["name"] != "opencode" or not isinstance(limit, dict) or set(limit) != set(keys) \
                    or not all(isinstance(limit[k], int) and limit[k] > 0 for k in keys) or limit["input"] > limit["context"]:
                raise SystemExit(f"[runner] cli.configurations[{index}].limit 只给 opencode，"
                                 "要有正整数 context、input、output 三项且 input 不大于 context")
            value["limit"] = {k: limit[k] for k in keys}
        configurations.append(value)

    policy = cli.get("retry_policy") or {}
    retries = int(policy.get("content_rejection_retries_per_config", 1))
    if retries < 0:
        raise SystemExit("[runner] content_rejection_retries_per_config 不能为负")
    scope = str(policy.get("auth_failure_scope") or "suite")
    if scope != "suite":
        raise SystemExit("[runner] auth_failure_scope 当前只支持 suite")
    return configurations, {
        "content_rejection_retries_per_config": retries,
        "auth_failure_scope": scope,
    }


def select_cli(configurations: list[dict[str, str]], config_id: str | None) -> dict[str, str]:
    selected = config_id or configurations[0]["id"]
    for item in configurations:
        if item["id"] == selected:
            return dict(item)
    raise SystemExit(f"[runner] 未知 CLI 配置: {selected}")


def registry_snapshot(configurations: list[dict[str, str]],
                      central: dict[str, Any],
                      *,
                      dsh_patch: Path | None = None) -> dict[str, Any] | None:
    """本组用到 dsh 时，给出只含 dsh 一项、启动与续跑都装载测试域单项 interactive 配置层的调用配置。"""
    if not any(item["name"] == "dsh" for item in configurations):
        return None
    entry = copy.deepcopy((central.get("clis") or {}).get("dsh") or {})
    if not entry.get("profiles"):
        raise SystemExit("[runner] 中央注册表没有 dsh 条目，无法生成 suite 调用配置")
    patch_arg = str((dsh_patch or DSH_INTERACTIVE_PATCH).resolve())
    for name, profile in entry["profiles"].items():
        for key in ("args", "resume_args"):
            argv = list(profile.get(key) or [])
            if "--profile" not in argv:
                raise SystemExit(f"[runner] dsh 档位 {name}.{key} 没有 --profile，找不到配置层插入位置")
            at = argv.index("--profile") + 2
            profile[key] = argv[:at] + ["--patch", patch_arg] + argv[at:]
    return {**{key: value for key, value in central.items() if key != "clis"},
            "clis": {"dsh": entry}}


def registry_for(cli_name: str, environ: dict[str, str] | None = None) -> Path | None:
    """suite 快照里有这个宿主就用快照，否则返回 None（照用中央注册表）。"""
    snapshot = (environ if environ is not None else os.environ).get(CLI_REGISTRY_ENV, "").strip()
    if not snapshot:
        return None
    path = Path(snapshot)
    clis = json.loads(path.read_text(encoding="utf-8")).get("clis") or {}
    return path if cli_name in clis else None


def cli_version(cli_name: str, environ: dict[str, str] | None = None, timeout: int = 30) -> dict[str, Any]:
    """起跑前记下这次用的 CLI 二进制版本：照注册表（suite 快照优先）找到可执行文件，跑它自己的 ``--version``。
    只读版本，不起会话；取不到时 ``value`` 为 None 并写明原因，不拿会话记录格式的版本号顶替。"""
    registry = registry_for(cli_name, environ) or CENTRAL_REGISTRY
    try:
        executable = str((json.loads(registry.read_text(encoding="utf-8")).get("clis") or {})[cli_name]["executable"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"cli": cli_name, "executable": None, "value": None, "source": None,
                "why": f"注册表 {registry} 里取不到 {cli_name} 的可执行文件：{exc}"}
    resolved = shutil.which(executable)
    source = f"{executable} --version"
    if not resolved:
        return {"cli": cli_name, "executable": None, "value": None, "source": source, "why": f"PATH 里找不到 {executable}"}
    try:
        proc = subprocess.run([resolved, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"cli": cli_name, "executable": resolved, "value": None, "source": source, "why": f"{source} 没有返回：{exc}"}
    line = next((l.strip() for l in (proc.stdout + "\n" + proc.stderr).splitlines() if l.strip()), None)
    if proc.returncode != 0 or not line:
        return {"cli": cli_name, "executable": resolved, "value": None, "source": source,
                "why": f"{source} 退出 {proc.returncode}，没有版本输出" if not line else f"{source} 退出 {proc.returncode}：{line}"}
    return {"cli": cli_name, "executable": resolved, "value": line, "source": source, "why": None}
