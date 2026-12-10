"""测试侧的设计来源夹具：做法在 `test/scripts/design_fixture.py`（与失效形态运行器共用），这里给定开发版扩展的
framework-access 作 ACCESS。"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from design_fixture import *  # noqa: F401,F403
from ext_workspace import DEV_BASE, DEV_EXT

#: 装在临时消费工程里的开发版 framework-access：夹具用它调原生
ACCESS = DEV_BASE / "hooks" / "shared" / "framework-access.mjs"

CORE = DEV_BASE / "skills" / "story" / "scripts" / "core"
CLI = CORE / "story-cli.mjs"


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hand_over_state(root: Path, feature: str, contract: dict, *, with_blueprint: bool = True) -> dict:
    """把一份手写的范围已定契约补成真实的设计状态并返回：需求至少有一份已导入的正文材料（没有就导入一份最小的，
    本轮材料基准随之更新），`with_blueprint` 时放好与需求同根、需求条目采用本需求材料版本的准入蓝图。
    用于只测范围定了之后某一件事、不重演整条关卡链的用例。"""
    feature_root = root / features_dir(root) / feature
    manifest_file = root / "doc" / "extensions" / "manifest.yaml"
    biz_manifest = root / "doc" / "extensions" / "devops" / "knowledge" / "manifest.yaml"
    if not manifest_file.is_file():
        # 成文依据要算激活知识的摘要：没装扩展的测试工程放一份空的 2.0 宿主与业务知识清单
        manifest_file.parent.mkdir(parents=True, exist_ok=True)
        manifest_file.write_text('schema_version: "2.0"\nkind: host\nplugins: {}\n', encoding="utf-8")
    if not biz_manifest.is_file():
        biz_manifest.parent.mkdir(parents=True, exist_ok=True)
        biz_manifest.write_text("entries: []\n", encoding="utf-8")
    mat_file = feature_root / "AR" / "story-src" / "materials.json"
    mat = json.loads(mat_file.read_text(encoding="utf-8")) if mat_file.is_file() else {"schema": 1, "items": []}
    has_doc = any(it.get("kind") != "answer" and (it.get("reading") or {}).get("path") for it in mat.get("items", []))
    if not has_doc:
        inbox = feature_root / "inbox"
        (inbox / "RR").mkdir(parents=True, exist_ok=True)
        (inbox / "RR" / "prd.md").write_text("# 产品需求\n\n夹具。\n", encoding="utf-8")
        (inbox / ".classify.json").write_text('{"RR/prd.md": "RR"}', encoding="utf-8")
        proc = subprocess.run(["node", str(CLI), "import", "--feature", feature, "--project-root", str(root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"import 失败：{proc.stdout}\n{proc.stderr}")
        mat = json.loads(mat_file.read_text(encoding="utf-8"))
        if "rounds" in contract and contract["rounds"]:
            contract = {**contract, "rounds": [*contract["rounds"][:-1],
                                               {**contract["rounds"][-1], "materials": {"digest": mat["digest"]}}]}
    if with_blueprint and not (feature_root / "blueprint" / "component-blueprint.yaml").is_file():
        install_blueprint(root, feature, ACCESS)
    return contract


def registered_basis(root: Path, feature: str) -> dict:
    """这一刻真实的成文依据（与 `state.json.story` 同形）：同根蓝图与材料索引要先在盘上。"""
    import yaml  # noqa: PLC0415
    feature_root = root / features_dir(root) / feature
    src = feature_root / "AR" / "story-src"
    mat = json.loads((src / "materials.json").read_text(encoding="utf-8")) if (src / "materials.json").is_file() else {}
    bp_file = feature_root / "blueprint" / "component-blueprint.yaml"
    proj_file = feature_root / "blueprint" / "component-blueprint.review.md"
    story_file = feature_root / "AR" / "story.md"
    bp_doc = yaml.safe_load(bp_file.read_text(encoding="utf-8")) if bp_file.is_file() else {}
    bp_sha = f"sha256:{_file_sha256(bp_file)}" if bp_file.is_file() else None
    story_sha = _file_sha256(story_file) if story_file.is_file() else None
    proj_sha = _file_sha256(proj_file) if proj_file.is_file() else None
    return {
        "story_sha256": story_sha,
        "blueprint_revision": bp_doc.get("revision", 1),
        "blueprint_sha256": bp_sha,
        "projection_sha256": proj_sha,
        "materials_digest": mat.get("digest"),
        "registered_at": "2026-01-01T00:00:00Z",
        "files": {"AR/story.md": story_sha} if story_sha else {},
    }
