"""原生身份读取与动作前知识任务（步骤 1）：在接入 demo Framework 的临时工程里，用真实蓝图与施工单位跑。

锁五件：蓝图与施工单位按 Framework 原生身份读，坏身份、缺对象、过期引用各自报出；阶段输入走原生当前阶段的
只读解析，选哪份输入、过期与 invalid 都照原生，范围未冻结时不代为冻结；知识任务六块齐全、知识原文按激活顺序
完整给出，空清单与坏登记分开；必需输入缺失或损坏时 stdout 不给半份、stderr 写对象、缺口与责任；审查者经
pre_verifier 拿到的是同一个加载器出的任务。
"""
from __future__ import annotations

import atexit
import base64
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import yaml
from ext_workspace import REPO_ROOT, installed_package, link_framework

sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
import design_fixture  # noqa: E402
import publish_to_demo  # noqa: E402

FIXTURE = REPO_ROOT / "test" / "fixtures" / "blueprint" / "wallet-balance-refresh"
BLUEPRINT = "wallet-balance-refresh"


def cu_id(blueprint: str, unit: str) -> str:
    """Framework 的施工单位 Feature id：`cu-` + base64url（蓝图 id NUL 单位 id），不带填充。"""
    return "cu-" + base64.urlsafe_b64encode(f"{blueprint}\0{unit}".encode()).decode().rstrip("=")


CU = cu_id(BLUEPRINT, "balance-refresh")


def make_project(features_dir: str = "doc/features", root: Path | None = None) -> Path:
    """接入 demo Framework、复用已装开发版扩展、放进夹具蓝图与施工单位的临时工程；不给 `root` 就新建一个临时目录。"""
    root = root or Path(tempfile.mkdtemp(prefix="story-kt-")) / "p"
    pkg = installed_package()
    shutil.copytree(pkg, root, ignore=lambda d, names: ["framework"] if Path(d) == pkg else [], dirs_exist_ok=True)
    config = json.loads((REPO_ROOT / "demo" / "framework.config.json").read_text(encoding="utf-8"))
    config.setdefault("paths", {})["features_dir"] = features_dir
    (root / "framework.config.json").write_text(json.dumps(config), encoding="utf-8")
    link_framework(root)
    demo_k = REPO_ROOT / "demo" / "doc" / "extensions" / "devops" / "knowledge"
    if demo_k.is_dir():
        shutil.copytree(demo_k, root / "doc" / "extensions" / "devops" / "knowledge", dirs_exist_ok=True)
    shutil.copytree(FIXTURE / "doc" / "features", root / features_dir, dirs_exist_ok=True)
    if features_dir != "doc/features":
        # 夹具施工单位的来源路径按默认需求目录写；换目录时来源路径随之换，身份与引用不变
        unit = root / features_dir / BLUEPRINT / "balance-refresh" / "change-unit.yaml"
        unit.write_text(unit.read_text(encoding="utf-8").replace("source_ref: doc/features/", f"source_ref: {features_dir}/"),
                        encoding="utf-8")
    shutil.copytree(FIXTURE / "doc" / "requirements", root / "doc" / "requirements", dirs_exist_ok=True)
    # 蓝图的开发视图按工程的模块目录解析模块：用 demo 的那份，夹具蓝图写的是 demo 的模块
    shutil.copy2(REPO_ROOT / "demo" / "doc" / "module-catalog.yaml", root / "doc" / "module-catalog.yaml")
    # 夹具蓝图设计对象的 provenance 引的工程源码：消费工程里本来就有
    (root / IMPACT_BASIS).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "demo" / IMPACT_BASIS, root / IMPACT_BASIS)
    return root


#: 夹具范围候选的影响依据：CU 契约写集里的一份 demo 业务源码
IMPACT_BASIS = "02-Feature/WalletMain/src/main/ets/data/repository/HomeRepository.ets"

PREPARE = """
import * as fs from 'node:fs';
import * as path from 'node:path';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
const [root, feature, action, basis, REQUIREMENT, resultsJson] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const native = loadNative(root);
if (action === 'materialize') {
  native.module('scripts/utils/blueprint-skill-projection.ts').materializeBlueprintSkillInputs(root, feature, native.frameworkRoot);
} else if (action === 'edit') {
  const file = native.module('config.ts').resolveFeatureArtifact(root, feature, 'contracts.yaml').actualPath;
  const YAML = native.require('yaml');
  const value = YAML.parse(fs.readFileSync(file, 'utf8'));
  (value.components ??= []).push({ name: 'LocalOwner', file: value.files[0], kind: 'page',
    must: [{ text: '本地加的义务', source_ref: 'doc/extensions/knowledge/constraints/local.md#LOCAL-1', verify: 'ut' }] });
  fs.writeFileSync(file, YAML.stringify(value));
} else {
  // 需求按来源文件给（候选记下来源），或 inline 给正文（候选只记正文指纹）
  const requirement = action.endsWith('-inline')
    ? ['--requirement', fs.readFileSync(path.join(root, REQUIREMENT), 'utf8').trim()] : ['--requirement-file', REQUIREMENT];
  const results = JSON.parse(resultsJson || '["返回首页余额刷新"]');
  const resultArgs = results.flatMap(r => ['--requested-results', r]);
  const prep = spawnSync(process.execPath, ['-r', 'ts-node/register/transpile-only',
    path.join(native.harness, 'scripts/goal-mode-entry.ts'), '--project-root', root, '--feature', feature, '--prepare-scope',
    '--completion-target', 'feature', ...resultArgs, '--requested-phases', 'spec,plan,coding,review,ut',
    ...requirement, '--impact-behavior-change', 'true',
    '--impact-reason', '用户可见余额展示变化', '--impact-basis', basis], { cwd: native.harness, encoding: 'utf8' });
  if (prep.status !== 0) { process.stderr.write(prep.stdout + prep.stderr); process.exit(1); }
  if (action.startsWith('candidate')) process.exit(0);
  const frozen = native.module('scripts/utils/feature-execution-scope.ts')
    .ensureFeatureExecutionScopeFrozen({ projectRoot: root, frameworkRoot: native.frameworkRoot, feature });
  if (!['frozen', 'reused'].includes(frozen.status)) { process.stderr.write(JSON.stringify(frozen.checks)); process.exit(1); }
}
"""


#: 夹具蓝图的来源需求；范围候选默认也用它作需求来源
REQUIREMENT = "doc/requirements/wallet-balance-refresh.md"


def prepare(root: Path, action: str, feature: str = CU, requirement: str = REQUIREMENT,
            requested_results: tuple[str, ...] | None = None) -> None:
    """测试准备，只用原生入口：materialize 物化施工输入、edit 改本地契约字节、candidate 只生成范围候选、
    freeze 生成候选并冻结；带 -inline 的两种把需求正文直接交给 prepare-scope，候选里不记来源文件。"""
    if requested_results is None:
        requested_results = ("返回首页余额刷新", "plan.md") if action == "prepare_plan" else ("返回首页余额刷新",)
    if action.startswith(("freeze", "candidate", "prepare_")):
        (root / IMPACT_BASIS).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "demo" / IMPACT_BASIS, root / IMPACT_BASIS)
    proc = subprocess.run(["node", "--input-type=module", "-e", PREPARE, str(root), feature, action, IMPACT_BASIS, requirement,
                           json.dumps(list(requested_results))],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"准备 {action} 失败：{proc.stderr[-800:]}")


#: 本进程准备工程用的固定位置。冻结记录与需求绑定写的是绝对路径：状态在这里造、复制回这里用，路径原样有效，
#: 不靠原生的换根重定位（需求来源不在需求目录下时它推不出旧根，会读回原处的文件）。同一进程的用例是串行的。
_WORK = Path(tempfile.mkdtemp(prefix="story-kt-work-")) / "p"
atexit.register(shutil.rmtree, _WORK.parent, True)
_PREPARED: dict[tuple, Path] = {}


def _without_framework(src: Path):
    return lambda d, names: ["framework"] if Path(d) == src else []


def prepared_project(steps: tuple[str, ...], requirement: str = REQUIREMENT) -> Path:
    """按原生入口准备好的工程：每种准备每个进程只造一次并存档，每次调用把存档复制回 `_WORK`，
    用例在上面随便改。`requirement` 不是夹具需求时，先把夹具需求拷成这份只给请求用的来源文件。"""
    key = (steps, requirement)
    if key not in _PREPARED:
        shutil.rmtree(_WORK, ignore_errors=True)
        make_project(root=_WORK)
        if requirement != REQUIREMENT:
            shutil.copy2(_WORK / REQUIREMENT, _WORK / requirement)
        for step in steps:
            prepare(_WORK, step, requirement=requirement)
        archive = Path(tempfile.mkdtemp(prefix="story-kt-prepared-")) / "p"
        atexit.register(shutil.rmtree, archive.parent, True)
        shutil.copytree(_WORK, archive, ignore=_without_framework(_WORK))
        _PREPARED[key] = archive
    shutil.rmtree(_WORK, ignore_errors=True)
    shutil.copytree(_PREPARED[key], _WORK, ignore=_without_framework(_PREPARED[key]))
    link_framework(_WORK)
    return _WORK


def files_under(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class NativeCase(unittest.TestCase):
    root: Path

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("node") is None:
            raise unittest.SkipTest("环境里没有 node")
        cls.root = make_project()

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.root.parent, ignore_errors=True)

    @property
    def ext(self) -> Path:
        return self.root / "doc" / "extensions" / "devops"

    def node(self, script: str, *args: str, root: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(self.ext / script), "--project-root", str(root or self.root), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def access(self, *args: str, root: Path | None = None) -> tuple[int, dict]:
        proc = self.node("base/hooks/shared/framework-access.mjs", *args, root=root)
        return proc.returncode, (json.loads(proc.stdout) if proc.stdout.strip() else {})

    def task(self, *args: str) -> subprocess.CompletedProcess:
        return self.node("base/hooks/shared/knowledge-task.mjs", *args)


class BlueprintAndUnitIdentity(NativeCase):
    def test_an_admitted_blueprint_reads_with_its_full_reference(self) -> None:
        code, out = self.access("--action", "blueprint", "--blueprint", BLUEPRINT, "--purpose", "delivery")
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        self.assertTrue(out["admitted"])
        ref = out["blueprint_ref"]
        self.assertEqual({"kind": "blueprint", "id": BLUEPRINT}, ref["target"])
        for key in ("component_id", "revision", "source_fingerprint", "artifact_sha256"):
            self.assertTrue(ref[key], key)


    def test_a_unit_before_its_scope_is_frozen_has_identity_but_no_phase_inputs(self) -> None:
        """范围未冻结：身份、蓝图引用与承担的设计对象都在；本阶段输入不由 Extension 自己派生顶上。"""
        code, out = self.access("--action", "feature", "--feature", CU, "--phase", "plan")
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        self.assertEqual({"kind": "cu", "blueprintId": BLUEPRINT, "changeUnitId": "balance-refresh"},
                         {k: out["identity"][k] for k in ("kind", "blueprintId", "changeUnitId")})
        self.assertEqual("doc/features/wallet-balance-refresh/balance-refresh", out["feature_path"])
        self.assertTrue(out["design_refs"])
        self.assertEqual(("not_frozen", {}), (out["scope"], out["inputs"]))
        self.assertFalse((self.root / out["feature_path"] / "execution-scope.json").exists(), "读取代为冻结了范围")

    def test_two_blueprints_with_a_same_named_unit_each_resolve_to_their_own(self) -> None:
        """双蓝图下同名施工单位各自按身份解析；异蓝图、坏身份、缺对象、蓝图修订失效与不可用根各自报原生原因。"""
        second = "wallet-balance-refresh-b"
        src = self.root / "doc/features" / BLUEPRINT
        dst = self.root / "doc/features" / second
        shutil.copytree(src, dst)
        self.addCleanup(shutil.rmtree, dst, True)
        canonical = dst / "blueprint" / "component-blueprint.yaml"
        canonical.write_bytes(canonical.read_bytes().replace(
            f"blueprint_id: {BLUEPRINT}\n".encode(), f"blueprint_id: {second}\n".encode(), 1))
        old_sha = "sha256:" + hashlib.sha256((src / "blueprint" / "component-blueprint.yaml").read_bytes()).hexdigest()
        new_sha = "sha256:" + hashlib.sha256(canonical.read_bytes()).hexdigest()
        unit = dst / "balance-refresh" / "change-unit.yaml"
        text = unit.read_text(encoding="utf-8").replace(f"blueprint_id: {BLUEPRINT}\n", f"blueprint_id: {second}\n")
        text = text.replace(f"id: {BLUEPRINT}\n", f"id: {second}\n").replace(
            f"features/{BLUEPRINT}/blueprint/component-blueprint.yaml#blueprint:{BLUEPRINT}",
            f"features/{second}/blueprint/component-blueprint.yaml#blueprint:{second}").replace(old_sha, new_sha)
        unit.write_text(text, encoding="utf-8")
        for blueprint in (BLUEPRINT, second):
            with self.subTest(blueprint=blueprint):
                code, out = self.access("--action", "feature", "--feature", cu_id(blueprint, "balance-refresh"), "--phase", "plan")
                self.assertEqual((0, "ok"), (code, out.get("status")), out)
                self.assertEqual((blueprint, blueprint), (out["identity"]["blueprintId"], out["blueprint_ref"]["blueprint_id"]))
                self.assertEqual(f"doc/features/{blueprint}/balance-refresh", out["feature_path"])

        # 另一个蓝图没有这个单位，失败不落回本蓝图
        other = cu_id("other-blueprint", "balance-refresh")
        self.assertNotEqual(CU, other)
        self.assertEqual(1, self.access("--action", "feature", "--feature", other, "--phase", "plan")[0])

        # 蓝图修订后，其下施工单位判 stale
        canonical.write_bytes(canonical.read_bytes() + b"\n# changed after the unit was prepared\n")
        code, out = self.access("--action", "feature", "--feature", cu_id(second, "balance-refresh"), "--phase", "plan")
        self.assertEqual((1, "stale"), (code, out.get("status")), out)

        # 坏身份与缺对象按原生错误码失败
        cases = {
            ("--action", "blueprint", "--blueprint", "../evil"): ("invalid", "blueprint_id_invalid"),
            ("--action", "blueprint", "--blueprint", "not-there"): ("missing", "component_blueprint_missing"),
            ("--action", "feature", "--feature", "cu-!!!", "--phase", "plan"): ("invalid", "change_unit_feature_id_invalid"),
            ("--action", "feature", "--feature", "no-such-flat", "--phase", "coding"): ("missing", "feature_missing"),
        }
        for args, (status, err_code) in cases.items():
            with self.subTest(args=args):
                exit_code, out = self.access(*args)
                self.assertEqual((1, status), (exit_code, out.get("status")), out)
                self.assertEqual(err_code, out["issues"][0]["code"])

    def test_an_unusable_framework_is_named_with_its_path_and_cause(self) -> None:
        """S43 #23：没接入或坏 Framework 的自定义根单独成例，命名路径与原因、退出 2、不写文件。"""
        with tempfile.TemporaryDirectory() as tmp:
            bare = Path(tmp) / "bare"
            bare.mkdir()
            proc = self.node("base/hooks/shared/framework-access.mjs", "--action", "blueprint", "--blueprint", BLUEPRINT,
                             "--purpose", "draft", root=bare)
            self.assertEqual(2, proc.returncode, proc.stdout)
            self.assertIn(str(bare), proc.stderr)
            self.assertIn("framework/harness/package.json", proc.stderr)
            broken = Path(tmp) / "broken"
            (broken / "framework/harness").mkdir(parents=True)
            (broken / "framework/harness/package.json").write_text("{}", encoding="utf-8")
            proc = self.node("base/hooks/shared/framework-access.mjs", "--action", "blueprint", "--blueprint", BLUEPRINT,
                             "--purpose", "draft", root=broken)
            self.assertEqual(2, proc.returncode, proc.stdout)
            self.assertIn("MODULE_NOT_FOUND", proc.stderr)
            self.assertIn(str(broken / "framework" / "harness"), proc.stderr)
            self.assertEqual([], list(bare.iterdir()), "读取失败却写了文件")
            self.assertEqual(["framework"], [p.name for p in broken.iterdir()], "读取失败却写了文件")

    def test_arguments_are_checked_before_anything_is_read(self) -> None:
        for args in (("--action", "feature"), ("--action", "feature", "--feature", CU),
                     ("--action", "blueprint", "--blueprint", BLUEPRINT, "--purpose", "x"),
                     ("--action", "other")):
            with self.subTest(args=args):
                self.assertEqual(2, self.access(*args)[0])


class ACustomFeaturesDirIsFollowed(unittest.TestCase):
    def test_blueprint_and_unit_resolve_under_the_configured_dir(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        root = make_project("work/features")
        self.addCleanup(shutil.rmtree, root.parent, True)
        self.assertFalse((root / "doc" / "features").exists())
        script = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
        run = lambda *a: subprocess.run(["node", str(script), "--project-root", str(root), *a],
                                        capture_output=True, text=True, encoding="utf-8")
        blueprint = json.loads(run("--action", "blueprint", "--blueprint", BLUEPRINT).stdout)
        self.assertEqual("work/features/wallet-balance-refresh/blueprint/component-blueprint.yaml", blueprint["canonical_path"])
        prepare(root, "freeze")
        unit = json.loads(run("--action", "feature", "--feature", CU, "--phase", "plan").stdout)
        self.assertEqual(("ok", "work/features/wallet-balance-refresh/balance-refresh"), (unit["status"], unit["feature_path"]))
        self.assertEqual(("frozen", "resolved"), (unit["scope"], unit["inputs"]["contracts"]["state"]))
        self.assertFalse((root / "doc" / "features").exists(), "读取造出了默认需求目录")


class FreshProject(unittest.TestCase):
    """每条用例一份自己的工程：范围冻结只能做一次，各用例要自己的候选与冻结记录。"""

    def setUp(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")

    def use(self, *steps: str, requirement: str = REQUIREMENT) -> None:
        self.root = prepared_project(steps, requirement)

    def run_script(self, script: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(self.root / "doc/extensions/devops/base/hooks/shared" / script), "--project-root", str(self.root), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def feature(self, phase: str) -> tuple[int, dict]:
        proc = self.run_script("framework-access.mjs", "--action", "feature", "--feature", CU, "--phase", phase)
        return proc.returncode, json.loads(proc.stdout)


class UsageStarts:
    """使用记录里各阶段的开始，与作者取正式任务的命令入口。"""

    def starts(self) -> dict:
        path = self.root / "doc" / "features" / ".usage-state.json"
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return {k: v for node in state.values() for k, v in (node.get("starts") or {}).items()}

    def task(self, action: str, audience: str = "author") -> subprocess.CompletedProcess:
        return self.run_script("knowledge-task.mjs", "--feature", CU, "--action", action, "--audience", audience)


class StagePreparation:
    """作者任务的「缺口与责任」块，与原生 `prepare-blueprint-design --phase` 的实际写入。"""

    HINT = "scripts/prepare-blueprint-design.ts --feature"

    def gaps(self, action: str) -> str:
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", action, "--audience", "author")
        self.assertEqual(0, task.returncode, task.stderr)
        return task.stdout.split("## 6. 缺口与责任", 1)[1]

    def prepare_phase(self, phase: str) -> list[str]:
        harness = self.root / "framework" / "harness"
        proc = subprocess.run(["node", str(harness / "node_modules/ts-node/dist/bin.js"), "--transpile-only",
                               "scripts/prepare-blueprint-design.ts", "--feature", CU, "--phase", phase, "--project-root", str(self.root)],
                              cwd=str(harness), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return [Path(p).name for p in json.loads(proc.stdout.strip().splitlines()[-1])["written"]]


class PhaseInputsFromMaterializedContracts(FreshProject):
    """先物化本地契约再冻结：原生选本地契约；冻结后改了它，原生判过期，读取不写任何东西、不拿蓝图顶上。"""

    def test_a_materialized_local_contract_is_what_the_resolver_selects(self) -> None:
        self.use("materialize", "freeze")
        code, out = self.feature("plan")
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        binding = out["inputs"]["contracts"]["binding"]
        self.assertEqual(("contracts", {"kind": "artifact", "artifact": "contracts@1"}), (binding["input_id"], binding["source"]))
        self.assertRegex(binding["content_fingerprint"], r"^[0-9a-f]{64}$", "原生绑定的内容指纹没有原样交出")
        self.assertTrue(binding["dependencies"] and binding["source_refs"], "原生绑定的依赖与 source_refs 被截掉了")

    def test_a_local_contract_changed_after_freezing_follows_the_native_owner(self) -> None:
        """冻结后改了本地契约：契约归 plan 产出，plan 读到的就是改后的本地契约；下游 review 原生判过期，
        不能借蓝图派生变绿，知识任务失败、不给半份。读取不写任何东西。"""
        self.use("materialize", "freeze")
        prepare(self.root, "edit")
        features = self.root / "doc" / "features"
        state = self.root / "framework" / "harness" / "state"
        listed = lambda: sorted(p.name for p in state.iterdir()) if state.is_dir() else []  # noqa: E731
        before, state_before = files_under(features), listed()
        code, out = self.feature("plan")
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        self.assertEqual({"kind": "artifact", "artifact": "contracts@1"}, out["inputs"]["contracts"]["binding"]["source"])
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, task.returncode, task.stderr)
        self.assertIn("LOCAL-1", task.stdout, "plan 没读到它自己改过的本地契约")
        code, out = self.feature("review")
        self.assertEqual((1, "invalid"), (code, out["status"]), out)
        self.assertIn("stale", json.dumps(out["issues"], ensure_ascii=False))
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "review", "--audience", "author")
        self.assertEqual((1, ""), (task.returncode, task.stdout))
        self.assertIn("缺口：", task.stderr)
        # 作者取正式任务唯一的副作用是使用记录的开始（运行态与身份件），其余一个字节不写
        business = lambda files: {k: v for k, v in files.items()  # noqa: E731
                                  if not k.endswith((".usage-state.json", ".usage-id"))}
        self.assertEqual(business(before), business(files_under(features)), "读取写了需求目录")
        self.assertEqual(state_before, listed(), "读取写了 harness 状态")

    def test_the_reviewer_is_told_when_its_task_cannot_be_read(self) -> None:
        self.use("materialize", "freeze")
        prepare(self.root, "edit")
        probe = ("const m = (await import(process.argv[1])).default;"
                 "const out = await m({ phase: 'review', feature: process.argv[2], projectRoot: process.argv[3] });"
                 "process.stdout.write(out.promptFragments.join('\\n\\n'));")
        module = (self.root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()
        proc = subprocess.run(["node", "--input-type=module", "-e", probe, module, CU, str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn("# 知识任务：review（审查者）", proc.stdout)
        self.assertIn("blocked", proc.stdout + proc.stderr)


#: 原生 harness 无 run 的 spec 在阶段解析前恢复需求的那一段（harness-runner.ts 的 runlessRequirement），照原样调用：
#: 候选的需求绑定 → 显式需求或唯一来源文件 → 按绑定核对 → 带需求组装入口 → 阶段解析。
NATIVE_SPEC = """
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, feature, explicit] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const n = loadNative(root);
const binding = n.module('scripts/utils/feature-track.ts').featureRequirementBinding(root, feature);
const rel = n.module('scripts/utils/project-relative-path.ts');
const legacyRoot = rel.inferLegacyProjectRoot(root, binding);
const { resolveRequirementInput } = n.module('scripts/utils/goal-manifest.ts');
const sources = binding.dependencies.filter(d => d.exists).map(d => rel.resolveDependencyPath(root, d.path, legacyRoot));
const req = explicit ? resolveRequirementInput({ requirement: explicit, projectRoot: root })
  : resolveRequirementInput({ requirementFile: sources[0], projectRoot: root });
const cr = n.module('scripts/utils/capability-resolution.ts');
cr.readBoundInput({ frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase: 'spec', track: 'full', requirement: req.text,
  requirementSourceFiles: binding.dependencies.length ? req.sources : [],
  inputContext: { schema_version: '1.1', subject: { feature }, obligations: {}, required_outputs: [] } }, binding, legacyRoot);
const args = { frameworkRoot: n.frameworkRoot, projectRoot: root, feature, phase: 'spec', featuresDir: 'doc/features',
  requirement: req.text, requirementSourceFiles: req.sources };
const entry = n.module('scripts/utils/capability-resolution-entry-input.ts').resolveCapabilityResolutionEntryInput(args);
const track = n.module('scripts/utils/runtime-policy.ts').resolveFeatureTrack(n.module('scripts/utils/feature-track.ts').loadFeatureTrackDecl(root, feature));
const r = cr.resolveCapabilityInputs({ ...args, track, ...entry });
process.stdout.write(JSON.stringify({ assurance: r.report.assurance, requirement: r.inputs?.values?.requirement?.state,
  blocked: r.report.capabilities.filter(c => c.state === 'blocked').map(c => c.id) }));
"""


class SpecCase(FreshProject):
    """无 run 的 spec：需求正文按冻结候选的来源恢复并核对后再交给阶段解析，与原生 harness 同结果；恢复不出时要调用方给原文。"""

    def native_spec(self, explicit: str = "") -> dict:
        proc = subprocess.run(["node", "--input-type=module", "-e", NATIVE_SPEC, str(self.root), CU, explicit],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def spec(self, *extra: str) -> tuple[int, dict]:
        proc = self.run_script("framework-access.mjs", "--action", "feature", "--feature", CU, "--phase", "spec", *extra)
        return proc.returncode, json.loads(proc.stdout)

    def requirement_text(self) -> str:
        return (self.root / "doc/requirements/wallet-balance-refresh.md").read_text(encoding="utf-8").strip()


class SpecRequirementSourceChanged(SpecCase):
    """冻结后需求来源变了：照原生报过期。"""

    def test_a_requirement_source_changed_after_freezing_is_stale(self) -> None:
        """需求来源是一份只给这次请求用的文件（夹具需求同时是蓝图来源，改它先让蓝图失效）。"""
        request = "doc/requirements/balance-refresh-request.md"
        self.use("freeze", requirement=request)
        code, out = self.spec()
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        source = self.root / request
        source.write_bytes(source.read_bytes() + "\n补一句冻结后才加的需求。\n".encode("utf-8"))
        code, out = self.spec()
        self.assertEqual((1, "invalid", "requirement_stale"), (code, out["status"], out["issues"][0]["code"]), out)
        self.assertIn("stale", out["issues"][0]["message"])
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author")
        self.assertEqual((1, ""), (task.returncode, task.stdout))
        self.assertIn("requirement_stale", task.stderr)


class SpecWithAnInlineRequirement(SpecCase):
    """候选只记了需求正文的指纹：要调用方给原文，并按绑定核对。"""

    def test_an_inline_requirement_is_asked_for_and_checked_against_the_binding(self) -> None:
        self.use("freeze-inline")
        code, out = self.spec()
        self.assertEqual((1, "requirement_text_needed"), (code, out["issues"][0]["code"]), out)
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author")
        self.assertEqual((1, ""), (task.returncode, task.stdout))
        self.assertIn("--requirement-file", task.stderr)
        code, out = self.spec("--requirement", "另一句不是冻结时的需求")
        self.assertEqual((1, "requirement_stale"), (code, out["issues"][0]["code"]), out)
        native = self.native_spec(self.requirement_text())
        for extra in (("--requirement", self.requirement_text()),
                      ("--requirement-file", "doc/requirements/wallet-balance-refresh.md")):
            with self.subTest(given=extra[0]):
                code, out = self.spec(*extra)
                self.assertEqual((0, "ok", native["assurance"]), (code, out["status"], out["assurance"]), out)
                task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author", *extra)
                self.assertEqual(0, task.returncode, task.stderr)


class OnAFrozenScope(UsageStarts, StagePreparation, SpecCase):
    """范围候选已生成并冻结（`use("freeze")`）：同一种准备归成一组，每个进程只冻结一次，每条用例拿一份复制回来的工程。"""

    # 作者取 Feature 阶段的正式任务就是开始这一阶段：命令入口记使用记录的 begin，重取保留最早的起点；
    # 预览、审查者与被导入的渲染函数都不记。

    def test_the_formal_author_task_begins_once_and_the_rest_do_not(self) -> None:
        self.use("freeze")
        module = (self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs").resolve().as_uri()
        imported = subprocess.run(["node", "--input-type=module", "-e",
                                   "await import(process.argv[1]); process.stdout.write('imported');", module],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual("imported", imported.stdout, imported.stderr)
        self.assertEqual(0, self.task("plan", "reviewer").returncode)
        self.assertEqual({}, self.starts(), "导入模块或取审查者任务就写了使用记录")
        self.assertEqual(0, self.task("plan").returncode)
        first = self.starts()["plan"]
        self.assertEqual(0, self.task("plan").returncode)
        self.assertEqual(first, self.starts()["plan"], "重取任务换了起点")

    def test_a_unit_phase_is_counted_on_the_units_own_node(self) -> None:
        """需求的共同工作记在需求节点；施工单位的阶段按它的原生身份记在自己的节点（身份件在它的原生目录），
        不用完整 run：取正式任务即开始，原生闭环后收尾即结算。需求节点不出这一阶段的行。"""
        self.use("freeze")
        core = self.root / "doc/extensions/devops/base/skills/story/scripts/core"
        usage = lambda *a: subprocess.run([sys.executable, str(core / "usage.py"), "--project-root", str(self.root), *a],  # noqa: E731
                                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        begun = usage("--feature", BLUEPRINT, "--begin", "--step", "story")
        self.assertEqual(0, begun.returncode, begun.stdout + begun.stderr)
        self.assertEqual(0, self.task("spec").returncode)
        locate = ("import sys; sys.path.insert(0, sys.argv[1]); from flow import native, phase_facts; "
                  "p = native.feature_paths(sys.argv[2], sys.argv[3], phase_facts.PHASES); "
                  "print(p['dir']); print(p['reports']['spec'])")
        where = subprocess.run([sys.executable, "-c", locate, str(core), str(self.root), CU],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, where.returncode, where.stderr)
        unit_dir, reports = (Path(line) for line in where.stdout.splitlines()[-2:])
        self.assertEqual((self.root / "doc/features" / BLUEPRINT / "balance-refresh").resolve(), unit_dir.resolve())
        self.assertTrue((unit_dir / ".usage-id").is_file(), "施工单位的身份件不在它的原生目录")
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "summary.json").write_text(json.dumps({
            "verdict": "PASS", "closure_status": "closed", "gate_fingerprint": "3.1.0:e88e81fec381",
            "closure_commit": {"schema_version": "1.0", "committed_at": datetime.now(timezone.utc).isoformat()}}),
            encoding="utf-8")
        design_fixture.write_native_evidence(self.root, CU, ["spec"], self.root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs")
        done = usage("--feature", CU, "--finalize", "--phase", "spec")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        nodes = json.loads((self.root / "doc/usage.json").read_text(encoding="utf-8"))["requirements"]
        unit_key = f"{CU}-{(unit_dir / '.usage-id').read_text(encoding='utf-8').strip()}"
        main_key = f"{BLUEPRINT}-{(self.root / 'doc/features' / BLUEPRINT / '.usage-id').read_text(encoding='utf-8').strip()}"
        self.assertEqual({unit_key, main_key}, set(nodes))
        self.assertEqual(["spec"], list(nodes[unit_key]["steps"]))
        self.assertIn("spent", nodes[unit_key]["steps"]["spec"])
        self.assertEqual({}, nodes[main_key]["steps"], "施工单位的阶段记到了需求节点")

    # 范围冻结、还没有本地施工输入：本阶段输入照原生阶段解析——蓝图派生，或原生判缺必需能力。


class OnAFrozenScopeReadTests(UsageStarts, StagePreparation, SpecCase):
    """范围候选已生成并冻结（只读共享组）：4 条只读检查共享 setUpClass 一次复制好的冻结树，避免每条重复全树复制。"""

    @classmethod
    def setUpClass(cls) -> None:
        if shutil.which("node") is None:
            raise unittest.SkipTest("环境里没有 node")
        cls._ro_tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._ro_tmp.name) / "p"
        src = prepared_project(("freeze",))
        shutil.copytree(src, cls.root, ignore=_without_framework(src))
        link_framework(cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._ro_tmp.cleanup()

    def setUp(self) -> None:
        pass

    def test_the_blueprint_derivation_is_what_the_resolver_selects_before_local_inputs_exist(self) -> None:
        """冻结后直接消费原生解析的输入：spec 不再提示冻结前准备；plan 在尚未物化契约时给出同冻物化指引且不重冻。"""
        code, out = self.feature("plan")
        self.assertEqual((0, "ok", "frozen", "derive"),
                         (code, out["status"], out["scope"], out["inputs"]["contracts"]["binding"]["source"]["kind"]), out)
        for action in ("spec", "plan"):
            task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", action, "--audience", "author")
            self.assertEqual(0, task.returncode, task.stderr)
            self.assertNotIn("冻结之前先物化", task.stdout)
            if action == "spec":
                self.assertNotIn(self.HINT, task.stdout)
            else:
                self.assertIn("derive.blueprint-contracts", task.stdout)
                self.assertIn(f"{self.HINT} {CU} --phase plan", task.stdout)
                self.assertIn("不改冻结输入、不重冻", task.stdout)
                self.assertIn("施工单位 `balance-refresh`", task.stdout)
                self.assertIn("wallet-main-module", task.stdout)
                self.assertIn("hooks/plan/author.md", task.stdout)

    def test_a_phase_the_native_resolver_blocks_fails_the_task(self) -> None:
        """原生判本阶段缺必需能力（无 run 的 coding 缺需求正文）：照原生结论失败，不当作空义务。"""
        code, out = self.feature("coding")
        self.assertEqual((1, "invalid", "blocked"), (code, out["status"], out["assurance"]), out)
        self.assertEqual("capability_blocked", out["issues"][0]["code"])
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "coding", "--audience", "author")
        self.assertEqual((1, ""), (task.returncode, task.stdout))

    # 候选记下了需求来源文件：按它恢复，与原生同结果，审查者拿到同一份任务。

    def test_a_file_bound_spec_resolves_as_the_native_harness_does(self) -> None:
        native = self.native_spec()
        self.assertEqual(("full", "resolved", []), (native["assurance"], native["requirement"], native["blocked"]))
        code, out = self.spec()
        self.assertEqual((0, "ok", native["assurance"]), (code, out["status"], out["assurance"]), out)
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author")
        self.assertEqual(0, task.returncode, task.stderr)
        self.assertTrue(task.stdout.splitlines()[0].endswith("（作者）"), task.stdout.splitlines()[0])

    def test_the_reviewer_gets_the_spec_task_on_the_same_object(self) -> None:
        probe = ("const m = (await import(process.argv[1])).default;"
                 "const out = await m({ phase: 'spec', feature: process.argv[2], projectRoot: process.argv[3] });"
                 "process.stdout.write(out.promptFragments.join('\\n\\n'));")
        module = (self.root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()
        proc = subprocess.run(["node", "--input-type=module", "-e", probe, module, CU, str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("施工单位 `balance-refresh`", proc.stdout)
        self.assertIn("wallet-main-module", proc.stdout)
        self.assertIn(BLUEPRINT, proc.stdout)


class BeforeTheScopeIsFrozen(UsageStarts, StagePreparation, FreshProject):
    """范围候选已生成、还没冻结（`use("candidate")`）：同一种准备归成一组。"""

    # 作者取 Feature 阶段的正式任务就是开始这一阶段：命令入口记使用记录的 begin，重取保留最早的起点；
    # 预览、审查者与被导入的渲染函数都不记。


    # 独立 spec / plan 入口、范围还没冻结、本阶段投影还没物化：作者任务的缺口指向冻结之前先跑原生
    # `prepare-blueprint-design --phase`。照它跑，spec 只物化验收、plan 只物化契约且不重写已有验收，再跑一次不写，
    # 物化之后不再提示；冻结之后直接消费原生解析的输入，不再提示准备（冻结后再物化会让冻结的输入身份过期）。

    def test_each_stage_prepares_only_its_own_output_before_freezing(self) -> None:
        self.use("candidate")
        unit = self.root / "doc" / "features" / BLUEPRINT / "balance-refresh"
        self.assertIn(f"{self.HINT} {CU} --phase spec", self.gaps("spec"))
        self.assertEqual(["acceptance.yaml"], self.prepare_phase("spec"))
        self.assertFalse((unit / "contracts.yaml").exists(), "spec 阶段物化了 plan 的契约")
        self.assertNotIn(self.HINT, self.gaps("spec"), "物化之后还在提示")
        # spec 作者在本阶段写完验收（这里补一行作者说明），再进独立 plan
        authored = (unit / "acceptance.yaml").read_bytes() + "# spec 作者：刷新失败的验收按日志核\n".encode("utf-8")
        (unit / "acceptance.yaml").write_bytes(authored)
        accepted = (unit / "acceptance.yaml").read_bytes()
        self.assertIn(f"{self.HINT} {CU} --phase plan", self.gaps("plan"))
        self.assertIn("contracts.yaml", self.prepare_phase("plan"))
        self.assertEqual(accepted, (unit / "acceptance.yaml").read_bytes(), "plan 重写了已有的验收")
        self.assertEqual([], self.prepare_phase("plan"), "再跑一次又写了")
        self.assertNotIn(self.HINT, self.gaps("plan"))

    # 首阶段：先原生准备范围，再重取任务动笔。

    def test_the_first_phase_is_prepared_natively_before_the_task_is_used(self) -> None:
        """首阶段（S41 R4）：范围未冻结时作者先读知识预览（送达事实/规约/模式与归属、零 usage 零写盘）；再经 --freeze-scope 绑定后重取正式任务。"""
        self.use("candidate")
        unit_dir = self.root / "doc" / "features" / BLUEPRINT / "balance-refresh"
        before_unit = sorted(p.relative_to(unit_dir).as_posix() for p in unit_dir.rglob("*") if p.is_file())
        usage_file = self.root / "doc" / "usage.json"
        before_usage = usage_file.read_bytes() if usage_file.is_file() else None
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author")
        self.assertEqual(0, task.returncode, task.stderr)
        self.assertNotIn("spec", self.starts(), "预览任务开始了阶段计时")
        self.assertIn("未冻结", task.stdout.splitlines()[0])
        self.assertIn("doc/extensions/devops/knowledge/facts/component-profile.md", task.stdout)
        self.assertEqual(before_unit, sorted(p.relative_to(unit_dir).as_posix() for p in unit_dir.rglob("*") if p.is_file()),
                         "未冻结预览不得向 CU 目录写入任何文件")
        self.assertEqual(before_usage, usage_file.read_bytes() if usage_file.is_file() else None,
                         "未冻结预览不得启动或写入 usage.json")
        # 核主作者入口 design.md / story-knowledge / spec & plan author.md 均按「先读知识 → 写入前冻结」排序，并交代 Facts 1.1 约束
        design_md = (self.root / "doc/extensions/devops/base/skills/story/phases/design.md").read_text(encoding="utf-8")
        step3 = design_md.split("3. **按 `phase_chain`", 1)[1].split("4. **最后交接**", 1)[0]
        self.assertIn("story-knowledge/SKILL.md", step3)
        self.assertLess(step3.index("先读本 CU 知识"), step3.index("--freeze-scope"), "design.md 必须先读本 CU 知识再冻结")
        skill = (self.root / "doc/extensions/devops/base/skills/story-knowledge/SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("node -e ", skill)
        self.assertIn("--freeze-scope", skill)
        self.assertIn(".usage-input.json", skill)
        unfrozen_sec = skill.split("## 范围未冻结时", 1)[1]
        self.assertLess(unfrozen_sec.index("先读知识，写入前再绑定"), unfrozen_sec.index("--freeze-scope"))
        for phase in ("spec", "plan"):
            author_top = (self.root / f"doc/extensions/devops/base/hooks/{phase}/author.md").read_text(encoding="utf-8").split("## ", 1)[0]
            for token in ("story-knowledge", 'schema_version: "1.1"', "established_by", "frozen_scope_fingerprint", "run_id", ".usage-input.json", f"`{phase}`"):
                self.assertIn(token, author_top, (phase, token))
        for phase in ("spec", "plan"):
            ov = yaml.safe_load((self.root / f"doc/extensions/devops/base/rules/{phase}-rules.overlay.yaml").read_text(encoding="utf-8"))
            for cid, cdef in ov["semantic_checks"].items():
                self.assertEqual("MAJOR", cdef["severity"], f"S41 R5：{phase} overlay {cid} 不应再配 BLOCKER")
        frozen = self.run_script("knowledge-task.mjs", "--feature", CU, "--freeze-scope")
        self.assertEqual(0, frozen.returncode, frozen.stdout + frozen.stderr)
        self.assertEqual("frozen", json.loads(frozen.stdout)["status"])
        for phase in ("spec", "plan"):
            with self.subTest(phase=phase):
                code, out = self.feature(phase)
                self.assertEqual((0, "ok", "frozen"), (code, out["status"], out["scope"]), out)
                task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", phase, "--audience", "author")
                self.assertEqual(0, task.returncode, task.stderr)
                self.assertTrue(task.stdout.splitlines()[0].endswith("（作者）"), task.stdout.splitlines()[0])
        self.assertIn("derive.blueprint-contracts", task.stdout)
        out_rel = ".tmp/plan-task.md"
        saved = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author", "--out", out_rel)
        self.assertEqual(0, saved.returncode, saved.stderr)
        self.assertIn(out_rel, saved.stdout)
        self.assertEqual(task.stdout, (self.root / out_rel).read_text(encoding="utf-8"))
        for bad in ("../outside.md", str(self.root.parent / "abs-outside.md")):
            with self.subTest(bad_out=bad):
                rej = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author", "--out", bad)
                self.assertNotEqual(0, rej.returncode)
                self.assertFalse((self.root.parent / "outside.md").exists())
                self.assertFalse((self.root.parent / "abs-outside.md").exists())


class TheKnowledgeTaskHasSixBlocks(NativeCase):
    BLOCKS = ("## 1. 当前动作与对象", "## 2. 有效事实与决定", "## 3. 当前契约与义务",
              "## 4. 激活知识：索引与本动作的原文", "## 5. 本次完成条件", "## 6. 缺口与责任")

    def registered(self) -> list[str]:
        raw = yaml.safe_load((self.ext / "knowledge" / "manifest.yaml").read_text(encoding="utf-8"))["entries"]
        return [f"devops/knowledge/{item['path']}" for item in raw if item.get("enabled")]

    def test_the_task_says_there_is_no_story_and_goes_on(self) -> None:
        proc = self.task("--action", "spec", "--audience", "author", "--feature", CU)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        self.assertNotIn("AR/story.md", proc.stdout)
        self.assertNotIn("关联 Story", proc.stdout.split("## 6. 缺口与责任", 1)[1], "没有 Story 被当成了缺口")

    def test_discovery_before_the_blueprint_exists(self) -> None:
        proc = self.task("--blueprint", "new-thing", "--action", "discovery", "--audience", "author")
        self.assertEqual(0, proc.returncode, proc.stderr)
        for block in self.BLOCKS:
            self.assertIn(block, proc.stdout)
        self.assertIn("new-thing", proc.stdout.split("## 6. 缺口与责任", 1)[1])
        self.assertIn("hooks/blueprint/author.md", proc.stdout)

    def test_every_registered_file_arrives_in_order_with_its_text(self) -> None:
        proc = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author")
        self.assertEqual(0, proc.returncode, proc.stderr)
        at = [proc.stdout.index(f"`doc/extensions/{rel}`") for rel in self.registered()]
        self.assertEqual(sorted(at), at, "知识没有按激活顺序给")
        for rel in self.registered():
            body = (self.root / "doc" / "extensions" / rel).read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()
            self.assertIn(body.splitlines()[0], proc.stdout, f"{rel} 的原文没到")

    def test_the_design_author_gets_the_knowledge_context_to_record(self) -> None:
        """设计作者拿到这一轮的知识输入身份（产品生成，原样写进蓝图）；夹具蓝图还没记它，作者与质询者的缺口里都点名。"""
        author = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author").stdout
        duties = author.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertIn("discovery.inputs.knowledge_context", duties)
        context = json.loads(duties.split("```json\n", 1)[1].split("```", 1)[0])
        self.assertEqual(sorted(f"doc/extensions/{rel}" for rel in self.registered()), [f["source_ref"] for f in context["entries"]])
        self.assertTrue(context["digest"].startswith("sha256:"))
        for action, audience in (("design", "author"), ("questioning", "reviewer")):
            with self.subTest(action=action):
                gaps = self.task("--blueprint", BLUEPRINT, "--action", action, "--audience", audience).stdout.split("## 6. 缺口与责任", 1)[1]
                self.assertIn("没有记知识输入身份（discovery.inputs.knowledge_context）", gaps)

    def test_the_questioning_task_carries_the_handoff(self) -> None:
        """S45：质询任务把首读与修订复核次序交回原生 `/component-design` 与 P1 §4（不再复制首读载体或按中文标题切正文/抽八问），
        保留候选完整 SHA、原生质询范围、唯一 reply.md/task.md/candidate.yaml 与人读稿缺失缺口。"""
        import design_kit  # noqa: PLC0415
        canonical = self.root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
        key = hashlib.sha256(canonical.read_bytes()).hexdigest()[:16]
        base = f"doc/features/{BLUEPRINT}/blueprint/questioning/{key}"
        draft = canonical.with_name("component-blueprint.review.md")
        draft.unlink(missing_ok=True)
        proc = self.task("--blueprint", BLUEPRINT, "--action", "questioning", "--audience", "reviewer")
        self.assertEqual(0, proc.returncode, proc.stderr)
        gaps_q = proc.stdout.split("## 6. 缺口与责任", 1)[1]
        self.assertIn("component-blueprint.review.md", gaps_q)
        self.assertIn("check:component-blueprint --write-review", gaps_q)
        self.assertIn(f"`{base}/candidate.yaml`", proc.stdout)
        self.assertIn(f"`{base}/task.md`", proc.stdout)
        self.assertIn(f"`{base}/reply.md`", proc.stdout)
        blueprint = yaml.safe_load(canonical.read_text(encoding="utf-8"))
        for view in blueprint["design_views"]:
            if view.get("applicability") == "applicable":
                self.assertIn(f"`view:{view['view_id']}`（view）", proc.stdout)
        for relation in blueprint.get("relations") or []:
            self.assertIn(f"`relation:{relation['relation_id']}`（relation）", proc.stdout)
        full_sha = hashlib.sha256(canonical.read_bytes()).hexdigest()
        dispatch = proc.stdout.split("## 7. 派审与留存（主执行者）", 1)[1]
        self.assertIn(f"`{base}/reply.md`", dispatch, "派审与留存没单列给主执行者")
        self.assertIn(f"`{full_sha}`", dispatch, "派审与留存应绑定候选完整 SHA-256")
        self.assertIn(f"`{base}/candidate.yaml`", proc.stdout)

        # 原生渲染同版投影后：不再生成复制的「首读载体」或八问，直接指向 /component-design 与 P1 §4
        design_kit.render_projection(self.root, BLUEPRINT, self.root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs")
        self.addCleanup(draft.unlink, True)
        rendered = self.task("--blueprint", BLUEPRINT, "--action", "questioning", "--audience", "reviewer")
        self.assertEqual(0, rendered.returncode, rendered.stderr)
        dispatch2 = rendered.stdout.split("## 7. 派审与留存（主执行者）", 1)[1]
        self.assertIn("/component-design", dispatch2)
        self.assertIn("app-component-blueprint-workflow.md", dispatch2)
        page = "doc/extensions/devops/base/skills/story/phases/design.md"
        self.assertIn(f"`{page}`", dispatch2)
        # 确认 questioning.mjs 已退场旧中文标题解析导出，仅保留 questioningRound
        q_mod = (self.root / "doc/extensions/devops/base/hooks/shared/questioning.mjs").resolve().as_uri()
        chk = subprocess.run(
            ["node", "--input-type=module", "-e", "const m = await import(process.argv[1]); process.stdout.write(JSON.stringify(Object.keys(m).sort()));", q_mod],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(0, chk.returncode, chk.stderr)
        self.assertEqual(["questioningRound"], json.loads(chk.stdout))

    def test_questioning_without_a_draft_fails_without_half_a_task(self) -> None:
        proc = self.task("--blueprint", "new-thing", "--action", "questioning", "--audience", "reviewer")
        self.assertEqual(1, proc.returncode)
        self.assertEqual("", proc.stdout)
        for word in ("对象：", "缺口：", "责任："):
            self.assertIn(word, proc.stderr)

    def test_a_missing_or_broken_maintenance_feature_fails(self) -> None:
        """平铺维护 Feature 不存在、本地契约形状坏了、或合法形态但无对应 CU 的 ID：失败、不给半份。"""
        broken = self.root / "doc" / "features" / "flat-bad"
        broken.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, broken, True)
        (broken / "contracts.yaml").write_text("feature: flat-bad\nfiles: wrong-shape\n", encoding="utf-8")
        for feature, action, reason in (
            ("flat-bad", "coding", "feature_spec_shape"),
            ("no-such-flat", "coding", "feature_missing"),
            ("cu-bad", "plan", "change_unit_feature_id_invalid"),
        ):
            with self.subTest(feature=feature):
                proc = self.task("--feature", feature, "--action", action, "--audience", "author")
                self.assertEqual((1, ""), (proc.returncode, proc.stdout))
                self.assertIn(reason, proc.stderr)

    def test_a_flat_feature_without_judgements_gets_the_text_to_start_from(self) -> None:
        """平铺维护 Feature 还一条知识判断都没有：受众可达的正文都送，说明由作者起步判断；
        已判清、本单位确实不涉及知识的施工单位只给索引。"""
        flat = self.root / "doc" / "features" / "flat-start"
        flat.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, flat, True)
        out = self.task("--feature", "flat-start", "--action", "plan", "--audience", "reviewer")
        self.assertEqual(0, out.returncode, out.stderr)
        part = out.stdout.split("## 4. 激活知识：索引与本动作的原文", 1)[1]
        self.assertEqual(len(self.registered()), part.count("- 位置：`doc/extensions/devops/knowledge/"), "起步判断拿不到正文")
        unit = self.task("--feature", CU, "--action", "plan", "--audience", "reviewer").stdout
        unit_part = unit.split("## 4. 激活知识：索引与本动作的原文", 1)[1]
        # S31 + S04：有蓝图与 CU 身份即先送项目事实可打开定位（facets），不重贴整篇正文，不送无关规约或模式
        self.assertEqual(2, unit_part.count("- 位置：`doc/extensions/devops/knowledge/facts/"), unit_part)
        self.assertEqual(0, unit_part.count("- 位置：`doc/extensions/devops/knowledge/constraints/"), unit_part)
        self.assertEqual(0, unit_part.count("- 位置：`doc/extensions/devops/knowledge/patterns/"), unit_part)
        self.assertNotIn("````markdown", unit_part)
        self.assertIn("--freeze-scope", unit.split("## 6. 缺口与责任", 1)[1])

    def test_the_maintenance_plan_author_gets_the_knowledge_context_to_record(self) -> None:
        """平铺维护 Feature 的 plan 作者拿到这一轮的知识输入身份，写在契约顶层；spec 作者不拿（还没有承载判断的契约）。"""
        flat = self.root / "doc" / "features" / "flat-ok"
        flat.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, flat, True)
        plan = self.task("--feature", "flat-ok", "--action", "plan", "--audience", "author")
        self.assertEqual(0, plan.returncode, plan.stderr)
        duties = plan.stdout.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
        self.assertIn("knowledge_context", duties)
        context = json.loads(duties.split("```json\n", 1)[1].split("```", 1)[0])
        self.assertEqual(sorted(f"doc/extensions/{rel}" for rel in self.registered()), [f["source_ref"] for f in context["entries"]])
        spec = self.task("--feature", "flat-ok", "--action", "spec", "--audience", "author")
        self.assertEqual(0, spec.returncode, spec.stderr)
        self.assertNotIn("knowledge_context", spec.stdout)


    def test_an_empty_list_is_zero_and_a_broken_one_names_the_file(self) -> None:
        manifest = self.ext / "knowledge" / "manifest.yaml"
        original = manifest.read_bytes()
        self.addCleanup(manifest.write_bytes, original)
        manifest.write_text("entries: []\n", encoding="utf-8")
        proc = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(0, proc.stdout.count("- 位置：`doc/extensions/devops/knowledge/"))
        manifest.write_text("entries:\n  - path: facts/gone.md\n    enabled: true\n", encoding="utf-8")
        proc = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author")
        self.assertEqual((1, ""), (proc.returncode, proc.stdout))
        self.assertIn("facts/gone.md", proc.stderr)

    def test_object_registrations_keep_their_audience(self) -> None:
        """2.0 业务知识清单的启停与顺序：蓝图设计只看启用项且按清单序送达，停用项不送达；施工单位精简索引带回查入口。"""
        manifest = self.ext / "knowledge" / "manifest.yaml"
        original = manifest.read_bytes()
        self.addCleanup(manifest.write_bytes, original)
        doc = yaml.safe_load(original.decode("utf-8"))
        first_path = doc["entries"][0]["path"]
        second_path = doc["entries"][1]["path"]
        manifest.write_text(
            f"entries:\n  - path: {first_path}\n    enabled: true\n  - path: {second_path}\n    enabled: false\n",
            encoding="utf-8",
        )
        plan = self.task("--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, plan.returncode, plan.stderr)
        self.assertIn("--freeze-scope", plan.stdout)
        index = plan.stdout.split("## 4. 激活知识：索引与本动作的原文", 1)[1].split("\n### ", 1)[0]
        self.assertIn("doc/extensions/devops/knowledge/manifest.yaml", index, "施工单位精简索引缺少按需回查业务清单入口")
        self.assertNotIn(f"`doc/extensions/devops/knowledge/{second_path}`", plan.stdout, "已停用的知识不应送进 plan")
        design = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author").stdout
        design_index = design.split("## 4. 激活知识：索引与本动作的原文", 1)[1].split("\n### ", 1)[0]
        self.assertIn(f"`doc/extensions/devops/knowledge/{first_path}`", design_index)
        self.assertNotIn(f"`doc/extensions/devops/knowledge/{second_path}`", design_index)
        self.assertEqual(1, sum(1 for l in design_index.splitlines() if l.startswith("- `doc/extensions/")))


class TheBlueprintAuthorGetsTheCommonAcceptanceGap(unittest.TestCase):
    """零 CU 的蓝图任务：适用条目在蓝图里没有共同验收就等于缺项；删掉唯一一条，任务缺口点名对象、条目与设计职责，
    补回承担对象上的真实验收后恢复。零 CU 不经过 Spec/Plan，共同验收只能在蓝图里成立。"""

    FEATURE = "REQ-DEMO"
    FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        from designed_fixture import designed_copy  # noqa: PLC0415
        designed_copy(self.FIXTURE, self.FEATURE, self.root)
        self.canonical = (self.root / "doc" / "features" / self.FEATURE / "blueprint" / "component-blueprint.yaml")
        self.original = self.canonical.read_bytes()

    def task(self) -> str:
        proc = self.task_proc()
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return proc.stdout

    def task_proc(self) -> subprocess.CompletedProcess:
        from ext_workspace import DEV_EXT  # noqa: PLC0415
        return subprocess.run(["node", str(DEV_EXT / "base" / "hooks/shared/knowledge-task.mjs"), "--project-root", str(self.root),
                               "--blueprint", self.FEATURE, "--action", "design", "--audience", "author"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def gaps(self, text: str) -> str:
        return text.split("## 6. 缺口与责任", 1)[1]

    def drop_criterion(self) -> None:
        import design_kit  # noqa: PLC0415
        lines = self.canonical.read_text(encoding="utf-8").splitlines(keepends=True)
        start = next(i for i, line in enumerate(lines) if line.strip() == "- id: AC-G01")
        indent = len(lines[start]) - len(lines[start].lstrip())
        end = start + 1
        while end < len(lines) and len(lines[end]) - len(lines[end].lstrip()) > indent:
            end += 1
        removed = "".join(lines[start:end])
        design_kit.change_blueprint(self.root, self.FEATURE, design_kit.ACCESS, removed, "")


    def test_a_missing_common_acceptance_is_a_gap_naming_the_object_and_restores(self) -> None:
        self.assertNotIn("没有共同验收承接它", self.gaps(self.task()))
        self.drop_criterion()
        gaps = self.gaps(self.task())
        self.assertIn("适用条目 SMP-01", gaps)
        self.assertIn("view:logical/node:wallet-balance", gaps)
        self.assertIn("蓝图里没有共同验收承接它", gaps)
        self.assertIn("knowledge_refs 列 doc/extensions/devops/knowledge/constraints/sample-domain.md#SMP-01", gaps)
        self.canonical.write_bytes(self.original)
        import design_kit  # noqa: PLC0415
        design_kit.render_projection(self.root, self.FEATURE, design_kit.ACCESS)
        self.assertNotIn("没有共同验收承接它", self.gaps(self.task()))







def place_unit(root: Path, blueprint: str, ref: dict) -> tuple[Path, str]:
    """在 `blueprint` 下放夹具施工单位 balance-refresh，引用改指这一版蓝图（`ref` 是原生读到的 blueprint_ref）。

    夹具自身的 revision 与蓝图摘要随 CU 合同迁移而变，按夹具当前那一版取，不写死历史值。"""
    unit = (FIXTURE / "doc" / "features" / BLUEPRINT / "balance-refresh" / "change-unit.yaml").read_text(encoding="utf-8")
    current_revision = re.search(r"^revision: (\d+)$", unit, re.M).group(1)
    current_artifact = re.search(r"^  artifact_sha256: (sha256:[0-9a-f]{64})$", unit, re.M).group(1)
    for old, new in ((f"revision: {current_revision}", f"revision: {ref['revision']}"),
                     ("sha256:80b296f54d8978722ba6390fa5aadcb4c0deb1b93a1f0760ae6bb57d86259b72", ref["source_fingerprint"]),
                     (current_artifact, ref["artifact_sha256"]),
                     (BLUEPRINT, blueprint)):
        unit = unit.replace(old, new)
    unit_dir = root / "doc" / "features" / blueprint / "balance-refresh"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / "change-unit.yaml").write_text(unit, encoding="utf-8")
    # 评审投影随施工单位集合变化：放进单位后按原生物化重出，与设计职责的产物一致
    import design_kit  # noqa: PLC0415
    from ext_workspace import DEV_EXT  # noqa: PLC0415
    design_kit.render_projection(root, blueprint, DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs")
    return unit_dir, cu_id(blueprint, "balance-refresh")


class RelatedStoryExpressionReachesTheUnit(unittest.TestCase):
    """施工单位按蓝图实际消费的冻结来源找到关联需求，Story 仍是成文登记的那一份时，照录依据落在本单位设计责任内的小节。

    需求 REQ-DEMO 范围已定，同根蓝图 REQ-DEMO 的需求条目采用了它的材料版本；这里在同一蓝图下放一个施工单位，
    它的设计引用是开发视图的模块节点、逻辑视图的余额节点与两者之间的关系。成文登记用真实的成文依据（`registered_basis`）。
    """

    FEATURE = "REQ-DEMO"
    BLUEPRINT = "REQ-DEMO"
    STORY_FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"
    DIAGRAM = "flowchart TD\n  提交 --> 等待\n  等待 -->|回执到达| 完成\n"

    @classmethod
    def setUpClass(cls) -> None:
        from designed_fixture import designed_copy  # noqa: PLC0415
        from ext_workspace import DEV_EXT  # noqa: PLC0415  —— 开发源在消费工程里才跑得起来
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "work"
        designed_copy(cls.STORY_FIXTURE, cls.FEATURE, cls.root)
        cls.ext = DEV_EXT
        cls.access = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
        ref = cls.node("const r = fa.readBlueprint(root, process.argv[3], 'draft'); out(r.blueprint_ref);", cls.BLUEPRINT)
        cls.unit_dir, cls.unit = place_unit(cls.root, cls.BLUEPRINT, ref)
        # 夹具工程只装了知识与清单：阶段判据 overlay 从本次扩展补进来，审查侧的片段才按真实判据装配
        shutil.copytree(DEV_EXT / "base" / "rules", cls.root / "doc" / "extensions" / "devops" / "base" / "rules", dirs_exist_ok=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def node(cls, body: str, *args: str):
        proc = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const fa = await import(process.argv[1]); const root = process.argv[2];"
             "const out = v => process.stdout.write(JSON.stringify(v));" + body,
             cls.access.resolve().as_uri(), str(cls.root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr[-800:])
        return json.loads(proc.stdout)

    def setUp(self) -> None:
        req = self.root / "doc" / "features" / self.FEATURE / "AR"
        self.flow_file = req / "story-src" / "story-flow.json"
        self.plan_file = req / "story-src" / "story-template.md"
        self.story_file = req / "story.md"
        self.saved = {p: p.read_bytes() for p in (self.flow_file, self.plan_file, self.story_file)}
        self.addCleanup(self.restore)
        plan = self.plan_file.read_bytes().decode("utf-8")
        plan = plan.replace("### 05-flow\n", "### 05-flow\n- 依据：蓝图 `view:runtime`\n", 1)
        plan = plan.replace("### 06-features\n", "### 06-features\n#### 提交与回执\n"
                            "- 依据：蓝图 `view:development/node:wallet-main-module`、`contract:nope`\n", 1)
        self.plan_file.write_bytes(plan.encode("utf-8"))
        story = self.story_file.read_bytes().decode("utf-8")
        self.story_file.write_bytes(story.replace("### 6.1 提交与回执\n", f"### 6.1 提交与回执\n\n```mermaid\n{self.DIAGRAM}```\n", 1)
                                    .encode("utf-8"))
        # 每例起点相同（上面的改动之后、登记一次）：登记只真算一次，之后各例写回同一份登记结果
        cls = self.__class__
        if "_registered" not in cls.__dict__:
            self.register()
            cls._registered = self.flow_file.read_bytes()
        else:
            self.flow_file.write_bytes(cls._registered)

    def restore(self) -> None:
        for p, data in self.saved.items():
            p.write_bytes(data)
        for name in ("spec", "plan"):
            shutil.rmtree(self.unit_dir / name, ignore_errors=True)

    def register(self) -> None:
        """与 `story_flow.py story` 登记同形：当前的成文依据与登记文件指纹。"""
        import design_kit  # noqa: PLC0415
        flow = json.loads(self.flow_file.read_text(encoding="utf-8"))
        flow["status"] = "story_written"
        flow["story_basis"] = design_kit.registered_basis(self.root, self.FEATURE)
        self.flow_file.write_text(json.dumps(flow, ensure_ascii=False), encoding="utf-8")

    def edit_flow(self, change) -> None:
        flow = json.loads(self.flow_file.read_text(encoding="utf-8"))
        change(flow)
        self.flow_file.write_text(json.dumps(flow, ensure_ascii=False), encoding="utf-8")

    def task(self) -> str:
        proc = subprocess.run(
            ["node", str(self.ext / "base" / "hooks" / "shared" / "knowledge-task.mjs"), "--project-root", str(self.root),
             "--action", "spec", "--audience", "author", "--feature", self.unit],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return proc.stdout

    def section(self, text: str | None = None) -> str:
        return (text or self.task()).split("### 关联 Story 的已定表达", 1)[1].split("\n## ", 1)[0]

    def selected_body(self) -> str:
        story = self.story_file.read_bytes().decode("utf-8")
        return story.split("### 6.1 提交与回执\n", 1)[1].split("\n## ", 1)[0].strip()

    # ---- 原件有效性链：照录、范围、不相关插入/相关图对比、一致契约、旧表达与缺口 ----

    def material_sha(self) -> str:
        """审查侧的材料身份：pre_verifier 交给原生的片段，经原生 `buildVerifierMaterialView` 算出的 material_sha256。"""
        return self.node(
            "const pre = (await import(process.argv[4])).default;"
            "const r = await pre({ phase: 'spec', feature: process.argv[3], projectRoot: root });"
            "const vm = fa.loadNative(root).module('scripts/utils/verifier-material.ts');"
            "out(vm.buildVerifierMaterialView({ projectRoot: root, feature: process.argv[3], phase: 'spec', gateFingerprint: 'g',"
            " phaseRuleText: '', templateText: '', checks: [], contextFiles: [], lifecycleFragments: r.promptFragments }).material_sha256);",
            self.unit, (self.ext / "base" / "hooks" / "shared" / "pre_verifier.mjs").resolve().as_uri())

    def test_the_native_material_identity_follows_only_the_selected_fragment(self) -> None:
        """本 CU 范围照录与身份、多单位拆分、不相关插入 vs 选中图改动、双阶段一致契约、空/实四级小节与旧表达/坏地址/旧注册。"""
        import design_kit  # noqa: PLC0415
        import yaml  # noqa: PLC0415

        body = self.selected_body()
        body_sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        out0 = self.task()
        section0 = self.section(out0)
        self.assertIn(f"原件 `doc/features/{self.FEATURE}/AR/story.md`", section0)
        self.assertIn("功能说明 / 提交与回执", section0)
        self.assertIn(f"sha256:{body_sha}", section0, "身份摘要不是选定小节的摘要")
        self.assertNotIn(body, section0, "S04：CU spec/plan 不应再在任务里重贴整节 Story 正文")
        self.assertNotIn("````markdown", out0.split("## 5. 本次完成条件", 1)[0])
        self.assertNotRegex(section0, r"第 \d+–\d+ 行", "身份里带了随无关插入漂移的行号")
        self.assertIn("contract:nope 在蓝图里解析不了", out0)

        story0 = self.story_file.read_bytes().decode("utf-8")
        flow_body = re.split(r"(?m)^## (?:\d+\.\s*)?业务流程\s*$", story0, maxsplit=1)[1].split("\n## ", 1)[0].strip()
        flow_sha = hashlib.sha256(flow_body.encode("utf-8")).hexdigest()
        self.assertNotIn(f"sha256:{flow_sha}", section0)

        # 同一蓝图再划运行视图单位：各拿各的片段定位
        unit_yaml = (self.unit_dir / "change-unit.yaml").read_text(encoding="utf-8")
        head, tail = unit_yaml.replace("change_unit_id: balance-refresh", "change_unit_id: balance-runtime").split("design_refs:\n", 1)
        refs, after = tail[:tail.index("touches:")], tail[tail.index("touches:"):]
        first = refs[:refs.index("  - artifact: component-blueprint@1", 4)]
        runtime = first.replace("  - &a1\n    artifact", "  - artifact").replace(
            "kind: node\n      id: wallet-main-module\n      view_id: development", "kind: view\n      id: runtime")
        self.assertNotEqual(first, runtime, "夹具变了，用例要跟着改")
        rt_dir = self.unit_dir.parent / "balance-runtime"
        (rt_dir / "change-unit.yaml").parent.mkdir(parents=True, exist_ok=True)
        (rt_dir / "change-unit.yaml").write_text(head + "design_refs:\n" + refs + runtime + after, encoding="utf-8")
        design_kit.render_projection(self.root, self.BLUEPRINT, self.access)
        try:
            rt_proc = subprocess.run(
                ["node", str(self.ext / "base" / "hooks" / "shared" / "knowledge-task.mjs"), "--project-root", str(self.root),
                 "--action", "spec", "--audience", "author", "--feature", cu_id(self.BLUEPRINT, "balance-runtime")],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            self.assertEqual(0, rt_proc.returncode, rt_proc.stderr[-800:])
            rt_sec = self.section(rt_proc.stdout)
            self.assertIn(f"sha256:{flow_sha}", rt_sec, "承担运行视图的单位没拿到依据运行视图那一节的定位与摘要")
            self.assertIn("业务流程", rt_sec)
            self.assertNotIn(f"sha256:{flow_sha}", self.section(), "运行视图那一节交给了不承担它的单位")
            self.assertIn(f"sha256:{body_sha}", self.section(), "原来的单位仍取得到它承担那一节的定位与摘要")
        finally:
            shutil.rmtree(rt_dir, ignore_errors=True)
            design_kit.render_projection(self.root, self.BLUEPRINT, self.access)

        # spec 与 plan 审查任务都收到设计一致性契约
        for phase in ("spec", "plan"):
            with self.subTest(phase=phase):
                fragments = self.node(
                    "const pre = (await import(process.argv[4])).default;"
                    "out((await pre({ phase: process.argv[5], feature: process.argv[3], projectRoot: root })).promptFragments);",
                    self.unit, (self.ext / "base" / "hooks" / "shared" / "pre_verifier.mjs").resolve().as_uri(), phase)
                self.assertIn("`design_content_consistency`（MAJOR）", "\n".join(fragments))
                self.assertNotIn("## 实例扩展知识判据（BLOCKER）", "\n".join(fragments))
                self.assertNotIn("先走业务，再核交接", "\n".join(fragments))
                rule = yaml.safe_load((self.root / "doc" / "extensions" / "devops" / "base" / "rules" / f"{phase}-rules.overlay.yaml")
                                      .read_text(encoding="utf-8"))["semantic_checks"]["design_content_consistency"]["description"]
                for words in ("共同设计错了或缺了", "FAIL，回设计负责方", "「错在上游」不降级", "只有 Story 的表达与有效设计矛盾", "人读交付还没同步"):
                    self.assertIn(words, rule)

        # 不相关段落/自由文字依据 vs 选中节图改动：实际绑定与审查身份只随选中范围变化
        base_sha = self.material_sha()
        self.story_file.write_bytes(story0.replace("## 范围\n", "## 范围\n\n补一句与本单位无关的范围说明。\n", 1).encode("utf-8"))
        plan_text = self.plan_file.read_bytes().decode("utf-8")
        self.plan_file.write_bytes(plan_text.replace("### 07-exceptions\n", "### 07-exceptions\n#### 回执迟到\n- 依据：评审会上对迟到回执的说法\n", 1).encode("utf-8"))
        self.register()
        after_unrel = self.task()
        self.assertEqual(section0, self.section(after_unrel))
        self.assertEqual(base_sha, self.material_sha(), "无关表达变化换了审查对象")
        self.assertNotIn("回执迟到", after_unrel)

        story_unrel = self.story_file.read_bytes().decode("utf-8")
        self.story_file.write_bytes(story_unrel.replace("回执到达", "回执超时", 1).encode("utf-8"))
        self.register()
        new_body_sha = hashlib.sha256(self.selected_body().encode("utf-8")).hexdigest()
        after_diag = self.section()
        self.assertNotEqual(section0, after_diag)
        self.assertIn(f"sha256:{new_body_sha}", after_diag)
        self.assertNotEqual(base_sha, self.material_sha(), "相关片段变了，审查对象没换")

        # 旧表达与坏登记检查（基于当前已登记状态）
        current_sha = new_body_sha
        for target in (self.story_file, self.plan_file):
            with self.subTest(changed=target.name):
                data = target.read_bytes()
                target.write_bytes(data + "\n补一行。\n".encode("utf-8"))
                sec = self.section()
                self.assertIn("旧表达", sec)
                self.assertNotIn(f"sha256:{current_sha}", sec)
                target.write_bytes(data)
        self.edit_flow(lambda f: f["story_basis"].update(sources_sha256="0" * 64))
        sec_src = self.section()
        self.assertIn("旧表达", sec_src)
        self.assertNotIn(f"sha256:{current_sha}", sec_src)
        # S43 #7：还原有效来源摘要后再删 files，确保缺 files 独立导致拒绝而非被前步坏摘要掩盖
        self.register()
        self.edit_flow(lambda f: f["story_basis"].pop("files"))
        out_missing = self.task()
        self.assertIn("登记数据不完整", out_missing)
        self.assertNotIn(f"sha256:{current_sha}", self.section(out_missing))

        # S16 R1：映射卡登记空四级小节产生缺口，补齐正文后送出非空定位与摘要
        orig_plan_bytes = self.plan_file.read_bytes()
        ev_dir = REPO_ROOT / "output" / "evidence" / "2.0.9-s16"
        ev_dir.mkdir(parents=True, exist_ok=True)
        h4_plan = self.plan_file.read_bytes().decode("utf-8").replace(
            "### 06-features\n#### 提交与回执\n- 依据：蓝图 `view:development/node:wallet-main-module`、`contract:nope`\n",
            "### 06-features\n#### 提交与回执\n##### 受理单编号归属\n- 依据：蓝图 `view:development/node:wallet-main-module`\n",
            1,
        )
        self.assertIn("##### 受理单编号归属", h4_plan)
        self.plan_file.write_bytes(h4_plan.encode("utf-8"))
        empty_story = self.story_file.read_bytes().decode("utf-8").replace(
            "### 6.1 提交与回执\n",
            "### 6.1 提交与回执\n\n#### 受理单编号归属\n\n#### 额外补充说明\n\n未登记补充内容。\n",
            1,
        )
        self.story_file.write_bytes(empty_story.encode("utf-8"))
        self.register()
        out_empty = self.task()
        (ev_dir / "cu-empty-mapping.txt").write_text(out_empty, encoding="utf-8")
        self.assertNotIn("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", out_empty)
        self.assertIn("受理单编号归属", out_empty)
        self.assertIn("没有正文", out_empty)
        self.assertIn("受理单编号归属", out_empty.split("## 6. 缺口与责任", 1)[1])
        self.assertNotIn("sha256:", self.section(out_empty))

        filled_body = "钱包主模块在提交入口生成唯一受理单编号并透传至回执查询。"
        filled_sha = hashlib.sha256(filled_body.encode("utf-8")).hexdigest()
        filled_story = empty_story.replace(
            "#### 受理单编号归属\n\n",
            f"#### 受理单编号归属\n\n{filled_body}\n\n",
            1,
        )
        self.story_file.write_bytes(filled_story.encode("utf-8"))
        self.register()
        out_valid = self.task()
        (ev_dir / "cu-valid-mapping.txt").write_text(out_valid, encoding="utf-8")
        sec_valid = self.section(out_valid)
        self.assertNotIn("没有正文", out_valid)
        self.assertIn("功能说明 / 提交与回执 / 受理单编号归属", sec_valid)
        self.assertIn(f"sha256:{filled_sha}", sec_valid)
        self.assertNotIn(filled_body, sec_valid)
        self.assertNotIn("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", sec_valid)

        # 坏骨架与重复章节均报缺口（S43 #6：恢复普通小节原始 plan 后再测重复「功能说明」章，避免 h4_plan 遮蔽）
        plan_saved = self.plan_file.read_bytes()
        self.plan_file.write_bytes(plan_saved.replace(b"### 10-appendix\n", "### 99-unknown\n- 本章主线：不在合同里\n\n### 10-appendix\n".encode("utf-8"), 1))
        self.register()
        out_bad_plan = self.task()
        self.assertIn("99-unknown", out_bad_plan.split("## 6. 缺口与责任", 1)[1])
        self.assertNotIn(f"sha256:{body_sha}", self.section(out_bad_plan))
        self.plan_file.write_bytes(orig_plan_bytes)
        self.story_file.write_bytes((story0 + "\n## 功能说明\n\n重复的一章。\n").encode("utf-8"))
        self.register()
        out_dup = self.task()
        self.assertIn("认不开", out_dup)
        self.assertNotIn(f"sha256:{body_sha}", self.section(out_dup))


class AdoptedSourcesAreReadThroughOneReader(unittest.TestCase):
    """候选声明的来源与它们所在的材料版本按同一底层读取（原生 resolveCurrentScopeSource 核原字节、片段与声明摘要）：
    蓝图设计/质询任务交真实来源索引，CU 来源（unitSources）对同一文件得到同样的结论；
    任一份坏了蓝图任务不给半份，失败不写盘。
    """

    FEATURE = "REQ-DEMO"
    BLUEPRINT = "REQ-DEMO"
    STORY_FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"
    PROBE = """
const ds = await import(process.argv[1]);
const [root, feature] = process.argv.slice(2);
const unit = ds.unitSources(root, feature);
process.stdout.write(JSON.stringify({
  unit: { documents: Object.fromEntries(unit.documents), excluded: Object.fromEntries(unit.excluded), problems: unit.problems } }));
"""

    def setUp(self) -> None:
        from designed_fixture import designed_copy  # noqa: PLC0415
        from ext_workspace import DEV_EXT  # noqa: PLC0415
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        designed_copy(self.STORY_FIXTURE, self.FEATURE, self.root)
        self.ext = DEV_EXT
        self.access = DEV_EXT / "base" / "hooks" / "shared" / "framework-access.mjs"
        self.feature_root = self.root / "doc" / "features" / self.FEATURE
        # 夹具的产品需求是直接给的原文 RR/prd.md：设计引的是它这一版的留存
        self.prd = f"doc/features/{self.FEATURE}/.backups/local/RR/prd-直接-v1.md"
        self.canonical = self.feature_root / "blueprint" / "component-blueprint.yaml"
        _, self.unit = place_unit(self.root, self.BLUEPRINT, self.blueprint_ref())

    def blueprint_ref(self) -> dict:
        return json.loads(subprocess.run(
            ["node", "--input-type=module", "-e",
             "const fa = await import(process.argv[1]); process.stdout.write(JSON.stringify("
             "fa.readBlueprint(process.argv[2], process.argv[3], 'draft').blueprint_ref));",
             self.access.resolve().as_uri(), str(self.root), self.BLUEPRINT],
            capture_output=True, text=True, encoding="utf-8", timeout=120).stdout)

    def task(self, action: str = "design", audience: str = "author") -> subprocess.CompletedProcess:
        return subprocess.run(["node", str(self.ext / "base" / "hooks" / "shared" / "knowledge-task.mjs"), "--project-root", str(self.root),
                               "--blueprint", self.BLUEPRINT, "--action", action, "--audience", audience],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)

    def readers(self) -> dict:
        module = (self.ext / "base" / "skills" / "story" / "scripts" / "core" / "story" / "design-source.mjs").resolve().as_uri()
        proc = subprocess.run(["node", "--input-type=module", "-e", self.PROBE, module, str(self.root), self.unit],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        self.assertEqual(0, proc.returncode, proc.stderr[-800:])
        return json.loads(proc.stdout)

    def index(self) -> dict:
        return json.loads((self.feature_root / "AR" / "story-src" / "materials.json").read_text(encoding="utf-8"))

    def assert_task_fails(self, *words: str) -> None:
        before = files_under(self.root / "doc")
        for action, audience in (("design", "author"), ("questioning", "reviewer")):
            with self.subTest(action=action):
                proc = self.task(action, audience)
                self.assertEqual((1, ""), (proc.returncode, proc.stdout), "来源坏了还交了任务")
                for word in ("候选采用的来源", *words):
                    self.assertIn(word, proc.stderr)
        self.assertEqual(before, files_under(self.root / "doc"), "失败时写了盘")

    def access_status(self) -> int:
        proc = subprocess.run(["node", str(self.access), "--project-root", str(self.root),
                               "--action", "blueprint", "--blueprint", self.BLUEPRINT, "--purpose", "draft", "--summary"],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        return proc.returncode

    def test_a_version_the_index_does_not_register_is_never_an_empty_success(self) -> None:
        """声明落在需求目录下、但不是材料索引登记的文件：不当成原生直接输入放过。"""
        stray = self.feature_root / ".backups" / "local" / "RR" / "prd-直接-v9.md"
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_bytes((self.root / self.prd).read_bytes())
        text = self.canonical.read_text(encoding="utf-8")
        self.canonical.write_bytes(text.replace(self.prd, f"doc/features/{self.FEATURE}/.backups/local/RR/prd-直接-v9.md").encode("utf-8"))
        self.assert_task_fails("材料索引登记的文件")

    def test_an_older_adopted_version_is_listed_not_the_newest(self) -> None:
        """采用版本下正文、附件、图与 BOM 按原字节在三消费端一致识别，错声明/删改均失败，且仍采用 v1 时不配上 v2。"""
        import design_kit  # noqa: PLC0415

        # 1) 三个读取者（design/author、questioning/reviewer、unitSources）都看到同一份好文件与必读人答
        versions = {v["dir"]: v for s in self.index()["sources"] for v in s["versions"]}
        answers = next(s for s in self.index()["sources"] if s["kind"] == "answer")["versions"][-1]
        for action, audience in (("design", "author"), ("questioning", "reviewer")):
            with self.subTest(action=action):
                proc = self.task(action, audience)
                self.assertEqual(0, proc.returncode, proc.stderr[-800:])
                index = proc.stdout.split("### 候选采用的来源", 1)[1].split("## 2.", 1)[0]
                self.assertIn(f"`{self.prd}`", index)
                self.assertIn("采用的材料版本 design-直接-v1、prd-直接-v1", index)
                for v in (versions["prd-直接-v1"], versions["design-直接-v1"]):
                    self.assertIn(f"`doc/features/{self.FEATURE}/{v['original']['path']}`（text），sha256:{v['original']['sha256']}", index)
                self.assertIn("人答原件（必读", index)
                self.assertIn(f"`doc/features/{self.FEATURE}/{answers['readable']['path']}`（answer）", index)
        got = self.readers()
        self.assertEqual([], got["unit"]["problems"])
        self.assertEqual((self.root / self.prd).read_text(encoding="utf-8"), got["unit"]["documents"][self.prd])

        # 2) 材料版本完整但候选声明（片段或摘要）错：草稿 ok 时任务仍失败且零写盘
        orig_canonical = self.canonical.read_bytes()
        declared = "sha256:" + hashlib.sha256((self.root / self.prd).read_bytes()).hexdigest()
        c_text = orig_canonical.decode("utf-8")
        self.assertIn(declared, c_text, "夹具变了，用例要跟着改")
        for label, changed, word in (
                ("片段解析不了", c_text.replace(self.prd, f"{self.prd}#不存在的片段"), "fragment"),
                ("摘要不符", c_text.replace(declared, "sha256:" + "0" * 64), "不符")):
            with self.subTest(case=label):
                self.canonical.write_bytes(changed.encode("utf-8"))
                self.assertEqual(0, self.access_status(), "草稿读取本身应仍为 ok")
                self.assert_task_fails(word)
                self.canonical.write_bytes(orig_canonical)

        # 3) 被改字节或被删文件在三个消费者均明确失败
        target = self.root / self.prd
        orig_prd = target.read_bytes()
        for label, change, word in (("字节变了", lambda: target.write_bytes(orig_prd + b"\n"), "不符"),
                                    ("读不到", target.unlink, "不存在")):
            with self.subTest(case=label):
                change()
                self.assert_task_fails(self.prd, word)
                self.assertIn(word, self.readers()["unit"]["excluded"][self.prd])
                target.write_bytes(orig_prd)

        # 4) 采用的图与带 BOM 正文按原始字节校验并进入索引
        inbox = self.feature_root / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        (inbox / "flow.png").write_bytes(b"\x89PNG\r\n\x1a\nnot-really")
        (inbox / "notes.md").write_bytes("﻿# 备注\n人签过的边界。\n".encode("utf-8"))
        (inbox / ".classify.json").write_text('{"flow.png": "UX", "notes.md": "AR"}', encoding="utf-8")
        proc = subprocess.run([sys.executable, str(self.ext / "base/skills/story/scripts/core/import_sources.py"), "--feature",
                               self.FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        items = design_kit.handed_items(self.root, self.FEATURE, self.access)
        latest = {s["source_id"]: s["versions"][-1] for s in self.index()["sources"]}
        flow, notes = latest["local:flow.png"]["original"]["path"], latest["local:notes.md"]["original"]["path"]
        sys.path.insert(0, str(self.ext / "base/skills/story/scripts/core"))
        from materials import scope  # noqa: PLC0415
        [(picture, _)] = scope.fill(self.feature_root, self.root, [{"item_id": "flow-picture", "kind": "invariant",
                                                                     "source": flow,
                                                                     "authority": {"owner": "需求负责人", "formality": "unspecified"}}])
        design_kit.install_blueprint(self.root, self.FEATURE, self.access, items=[*items, {k: v for k, v in picture.items() if k != "authority"}])
        _, self.unit = place_unit(self.root, self.BLUEPRINT, self.blueprint_ref())
        self.assertEqual([], self.readers()["unit"]["problems"])
        index_with_raw = self.task().stdout
        for rel in (flow, notes):
            self.assertIn(f"`doc/features/{self.FEATURE}/{rel}`", index_with_raw, f"{rel} 没进来源索引")

        # 5) 取得 v2 后候选仍采用 v1：任务仍交 v1，不配上新版本
        current = self.feature_root / "RR" / "prd.md"
        current.write_bytes(current.read_bytes() + "新版本补的一句。\n".encode("utf-8"))
        proc2 = subprocess.run([sys.executable, str(self.ext / "base/skills/story/scripts/core/import_sources.py"), "--feature",
                                self.FEATURE, "--project-root", str(self.root)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc2.returncode, proc2.stdout + proc2.stderr)
        self.assertTrue((self.feature_root / ".backups" / "local" / "RR" / "prd-直接-v2.md").is_file())
        index_v1 = self.task().stdout.split("## 2.", 1)[0]
        self.assertIn(f"`{self.prd}`", index_v1)
        self.assertNotIn("prd-直接-v2", index_v1, "候选配上了没采用的新版本")

    def test_backslash_references_reach_the_same_project_path(self) -> None:
        """候选声明用反斜杠写（原生判合法）：施工单位来源的键仍是正斜杠工程路径。"""
        slash = self.readers()
        text = self.canonical.read_bytes().decode("utf-8")
        self.assertIn(self.prd, text, "夹具变了，用例要跟着改")
        self.canonical.write_bytes(text.replace(self.prd, self.prd.replace("/", "\\\\")).encode("utf-8"))
        back = self.readers()
        self.assertEqual([], back["unit"]["problems"])
        self.assertEqual(sorted(slash["unit"]["documents"]), sorted(back["unit"]["documents"]))


class ANativeSourceKeepsItsFragment(NativeCase):
    """原生直接入口：声明带片段的需求文件按原引用交给原生定位；片段找不到时任务不给，不先去掉片段再读。"""

    def test_the_fragment_is_indexed_and_a_missing_one_stops_the_task(self) -> None:
        index = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author").stdout.split("## 2.", 1)[0]
        self.assertIn(f"`{REQUIREMENT}#REQ-WALLET-BALANCE-REFRESH`", index)
        canonical = self.root / "doc" / "features" / BLUEPRINT / "blueprint" / "component-blueprint.yaml"
        original = canonical.read_bytes()
        self.addCleanup(canonical.write_bytes, original)
        canonical.write_bytes(original.replace(b"#REQ-WALLET-BALANCE-REFRESH", b"#NO-SUCH-PART"))
        proc = self.task("--blueprint", BLUEPRINT, "--action", "design", "--audience", "author")
        self.assertEqual((1, ""), (proc.returncode, proc.stdout))
        self.assertIn("NO-SUCH-PART", proc.stderr)


class S06AndS08ScopedKnowledgeAndContinuation(unittest.TestCase):
    """S06/S08：design 承接有效 discovery 判断仅展开新增/变化/争议/适用原文，首次 questioning 保全量（Q3 选 A）；
    阶段作者收到 S06/S08 关键句，非规划阶段不重复铺陈无关排除清单。"""

    FEATURE = "REQ-DEMO"
    FIXTURE = REPO_ROOT / "test" / "fixtures" / "failure-modes" / "R01-verdict-echo" / "good"

    def setUp(self) -> None:
        from designed_fixture import designed_copy  # noqa: PLC0415
        from ext_workspace import DEV_EXT  # noqa: PLC0415
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "work"
        designed_copy(self.FIXTURE, self.FEATURE, self.root)
        self.ext = DEV_EXT

    def run_task(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["node", str(self.ext / "base" / "hooks" / "shared" / "knowledge-task.mjs"), "--project-root", str(self.root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        )

    def test_design_narrows_to_needed_and_changed_while_questioning_keeps_full(self) -> None:
        # 夹具蓝图已登记 knowledge_context 与 sample-domain.md 的判断（SMP-01 applied, SMP-02 not_applicable），
        # 未涉及 sample-pattern.md（未选中）与未引用 facts（已引用 sample-facts? 仅 sample-domain）
        disc = self.run_task("--blueprint", self.FEATURE, "--action", "discovery", "--audience", "author")
        des = self.run_task("--blueprint", self.FEATURE, "--action", "design", "--audience", "author")
        ques = self.run_task("--blueprint", self.FEATURE, "--action", "questioning", "--audience", "reviewer")
        for p in (disc, des, ques):
            self.assertEqual(0, p.returncode, p.stderr)

        # discovery 与首次 questioning（Q3 选 A）都全量展开 3 份知识正文
        self.assertEqual(3, disc.stdout.count("- 位置：`doc/extensions/devops/knowledge/"))
        self.assertEqual(3, ques.stdout.count("- 位置：`doc/extensions/devops/knowledge/"))
        # questioning 任务带入 S07 真实恢复合同核验句
        self.assertIn("无查询能力时不强加查询", ques.stdout)

        # design 承接有效 discovery 判断：索引仍在，但只展开适用/引用的 sample-domain.md（未选中的 sample-pattern.md 与未引用的 sample-facts.md 不重复展正文）
        self.assertIn("`doc/extensions/devops/knowledge/design-patterns/sample-pattern.md`", des.stdout)
        self.assertIn("- 位置：`doc/extensions/devops/knowledge/constraints/sample-domain.md`", des.stdout)
        self.assertNotIn("- 位置：`doc/extensions/devops/knowledge/design-patterns/sample-pattern.md`", des.stdout)
        self.assertNotIn("- 位置：`doc/extensions/devops/knowledge/facts/sample-facts.md`", des.stdout)

        # 知识原文发生变更后，design 自动重新展开变更那份知识的正文
        facts_file = self.root / "doc/extensions/devops/knowledge/facts/sample-facts.md"
        facts_file.write_text(facts_file.read_text(encoding="utf-8") + "\n补充变更事实。\n", encoding="utf-8")
        des_changed = self.run_task("--blueprint", self.FEATURE, "--action", "design", "--audience", "author")
        self.assertEqual(0, des_changed.returncode, des_changed.stderr)
        self.assertIn("- 位置：`doc/extensions/devops/knowledge/facts/sample-facts.md`", des_changed.stdout)



_REFRESH_BP_FP = """
import * as fs from 'node:fs';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';
const [root, bpPath] = process.argv.slice(1);
const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);
const n = loadNative(root);
const YAML = n.require('yaml');
const bp = YAML.parse(fs.readFileSync(bpPath, 'utf8'));
n.module('scripts/utils/design-repair-unattended').refreshBlueprintFingerprints(bp);
fs.writeFileSync(bpPath, YAML.stringify(bp), 'utf8');
"""


class S16R1AndR2AuthorVerifierAndQuestioningReplayTests(unittest.TestCase):
    """2.0.8 S16 R1 & R2：
    - R1：纯外部 gap 与本责+外部并存时，实际 Plan 作者（knowledge-task.mjs）与 Plan 独审（pre_verifier.mjs）
      均真实收到结算负责方、解锁条件与不派生端侧义务边界；
    - R2：质询缺件、截短保存件、v3 人答替代旧 v2、候选变更使旧同名 PASS 失效的真实入口分流。
    """

    def test_r1_real_plan_author_and_pre_verifier_receive_pure_external_gap_and_coexistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(root=Path(tmp) / "p")
            bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            sample_prov = dict(bp["decisions_and_gaps"]["decisions"][0]["provenance"])
            bp.setdefault("decisions_and_gaps", {}).setdefault("gaps", []).append({
                "gap_id": "cloud-settle",
                "description": "云端终态关系结算口径",
                "status": "open_decision",
                "owner": "数据组",
                "needed_by": "release",
                "unlock_condition": "补齐云端终态回执与跨日归属规则",
                "impact": "端侧不上报终态转化率，仅保留触发事实",
                "provenance": sample_prov,
            })
            # 1) 纯外部 gap：原事件明细替换为仅挂 gap:cloud-settle
            bp["story_details"] = [{
                "id": "detail-cloud-settle",
                "kind": "event",
                "title": "云端终态转化",
                "body": "分子：云端终态成功关系数；分母：发起关系数；两次尝试按同一关系去重、跨日按终态日期归属；由数据组结算。",
                "evidence_refs": ["gap:cloud-settle"],
            }]
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu_yaml = root / "doc/features" / BLUEPRINT / "balance-refresh/change-unit.yaml"
            def sync_bp_and_cu() -> None:
                # 用原生 refreshBlueprintFingerprints 重算 source_fingerprint 并同步到蓝图与 CU 全量引用
                old_fp = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))["component_blueprint_ref"]["source_fingerprint"]
                old_sha = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))["component_blueprint_ref"]["artifact_sha256"]
                fp_cmd = subprocess.run(
                    ["node", "--input-type=module", "-e", _REFRESH_BP_FP, str(root), str(bp_path)],
                    capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(0, fp_cmd.returncode, fp_cmd.stdout + fp_cmd.stderr)
                new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
                new_sha = "sha256:" + hashlib.sha256(bp_path.read_bytes()).hexdigest()
                cu_txt = cu_yaml.read_text(encoding="utf-8").replace(old_fp, new_fp).replace(old_sha, new_sha)
                cu_yaml.write_text(cu_txt, encoding="utf-8")
            sync_bp_and_cu()
            # 冻结原生 Plan 执行范围（与真实消费链完全一致）
            req_file = f"doc/requirements/{BLUEPRINT}.md"
            for cmd in (
                ["node", "node_modules/ts-node/dist/bin.js", "--transpile-only",
                 "scripts/goal-mode-entry.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                 "--feature", CU, "--prepare-scope", "--completion-target", "request",
                 "--requested-phases", "spec,plan", "--requested-results", "spec.md", "--requested-results", "plan.md", "--requirement-file", req_file],
                ["node", "node_modules/ts-node/dist/bin.js", "--transpile-only",
                 "scripts/prepare-blueprint-design.ts", "--project-root", str(root), "--framework-root", str(root / "framework"),
                 "--feature", CU, "--phase", "plan"],
            ):
                p = subprocess.run(cmd, cwd=str(root / "framework/harness"), capture_output=True, text=True, encoding="utf-8", timeout=120)
                self.assertEqual(0, p.returncode, p.stdout + p.stderr)
            freeze_js = ("import * as path from 'node:path'; import { pathToFileURL } from 'node:url';"
                         "const [root, feat] = process.argv.slice(1);"
                         "const { loadNative } = await import(pathToFileURL(path.join(root, 'doc/extensions/devops/base/hooks/shared/framework-access.mjs')).href);"
                         "const n = loadNative(root);"
                         "n.module('scripts/utils/feature-execution-scope.ts').ensureFeatureExecutionScopeFrozen({ projectRoot: root, frameworkRoot: n.frameworkRoot, feature: feat });")
            fr = subprocess.run(["node", "--input-type=module", "-e", freeze_js, str(root), CU],
                                capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual(0, fr.returncode, fr.stderr)

            author_proc = subprocess.run(
                ["node", str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
                 "--project-root", str(root), "--feature", CU, "--action", "plan", "--audience", "author"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, author_proc.returncode, author_proc.stderr)
            for needle in ("gap:cloud-settle", "数据组", "补齐云端终态回执"):
                self.assertIn(needle, author_proc.stdout)
            self.assertNotIn("contracts.yaml 的 interfaces", author_proc.stdout)

            pv_uri = (root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri()
            def run_pre_verifier() -> str:
                p = subprocess.run(
                    ["node", "--input-type=module", "-e",
                     f"import pv from {json.dumps(pv_uri)};"
                     "const res = await pv({ projectRoot: process.argv[1], feature: process.argv[2], phase: 'plan', "
                     "requiredChecks: [{ id: 'knowledge_applied' }] });"
                     "process.stdout.write((res.promptFragments || []).join('\\n'));",
                     str(root), CU],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, p.returncode, p.stderr)
                return p.stdout

            pv_out = run_pre_verifier()
            for needle in ("gap:cloud-settle", "数据组", "补齐云端终态回执"):
                self.assertIn(needle, pv_out)

            # 2) 本责点位 + 纯外部 gap 并存：Plan 独审同时给出逐点表与外部结算缺口
            first_view = f"view:{bp['design_views'][0]['view_id']}"
            bp["story_details"].append({
                "id": "detail-client-trigger",
                "kind": "event",
                "title": "端侧发起记录",
                "body": "记录端侧发起动作（两次重试按同一请求去重）。\n\n| 统计点 | 时机 | 口径 |\n|---|---|---|\n| 发起动作 | 点击提交 | 仅脱敏摘要 |",
                "evidence_refs": [first_view],
            })
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            sync_bp_and_cu()
            pv_mix = run_pre_verifier()
            for needle in ("发起动作", "gap:cloud-settle", "数据组", "补齐云端终态回执"):
                self.assertIn(needle, pv_mix)


class S16R2QuestioningReplayTests(unittest.TestCase):
    def test_r2_questioning_missing_truncated_v3_answer_and_candidate_drift_replay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(root=Path(tmp) / "p")
            flow_py = root / "doc/extensions/devops/base/skills/story/scripts/core/story_flow.py"
            def run_flow(*args: str) -> dict:
                p = subprocess.run([sys.executable, str(flow_py), *args, "--feature", BLUEPRINT, "--project-root", str(root)],
                                   capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(0, p.returncode, p.stdout + p.stderr)
                return json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
            feat_dir = root / "doc/features" / BLUEPRINT
            (feat_dir / "SR").mkdir(parents=True, exist_ok=True)
            (feat_dir / "SR/design.md").write_text("# SR\n车钥匙分享接口说明。\n", encoding="utf-8")
            run_flow("init")
            run_flow("round")
            src_dir = feat_dir / "AR/story-src"
            design_fixture.write_gaps(src_dir)
            design_fixture.answer(run_flow, "material_scope", "2")
            # 更新两轮人答（v2 → v3 替代旧版），核 questioning 只绑最新 v3 人答且能区分 v3 截短
            run_flow("update", "--action", "inputs")
            design_fixture.write_gaps(src_dir, why="夹具：第二轮更新材料齐了")
            design_fixture.answer(run_flow, "material_scope", "2")
            run_flow("update", "--action", "inputs")
            design_fixture.write_gaps(src_dir, why="夹具：第三轮正式人答确认范围")
            design_fixture.answer(run_flow, "material_scope", "2")
            mats = json.loads((src_dir / "materials.json").read_text(encoding="utf-8"))
            ans_src = next(s for s in mats.get("sources") or [] if s.get("kind") == "answer")
            latest_ver = ans_src["versions"][-1]["version"]
            self.assertGreaterEqual(int(latest_ver), 3, f"应已生成 v3 正式人答：{ans_src}")
            latest_file = next(f for f in mats.get("files") or [] if f.get("source_id") == ans_src["source_id"] and f.get("version") == latest_ver)
            latest_sha = str(latest_file["sha256"]).removeprefix("sha256:")
            v3_disk = feat_dir / latest_file["path"]
            v3_intact = v3_disk.read_bytes()
            fa_script = root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"
            # S48：截短 v3 人答文件期间直接调用真实 knowledge-task，必须退出 1、stdout 为空并报登记字节不一致
            v3_disk.write_bytes(v3_intact[:40])
            bad_v3_proc = subprocess.run(
                ["node", str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
                 "--project-root", str(root), "--blueprint", BLUEPRINT, "--action", "questioning", "--audience", "reviewer"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual((1, ""), (bad_v3_proc.returncode, bad_v3_proc.stdout), bad_v3_proc.stderr)
            self.assertIn("人工答复-v3", bad_v3_proc.stderr)
            self.assertIn("与版本登记不一致", bad_v3_proc.stderr)
            v3_disk.write_bytes(v3_intact)
            self.assertEqual(latest_sha, hashlib.sha256(v3_disk.read_bytes()).hexdigest())

            # 首版 rev 4：先用原生入口渲染同版投影，再生成有效质询任务
            import design_kit  # noqa: PLC0415
            design_kit.render_projection(root, BLUEPRINT, fa_script)
            task_proc = subprocess.run(
                ["node", str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
                 "--project-root", str(root), "--blueprint", BLUEPRINT, "--action", "questioning", "--audience", "reviewer"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, task_proc.returncode, task_proc.stderr)
            self.assertIn(latest_file["path"], task_proc.stdout)
            self.assertIn(latest_sha[:12], task_proc.stdout)
            dispatch_block = task_proc.stdout.split("## 7. 派审与留存（主执行者）", 1)[1]
            self.assertIn("（valid）", dispatch_block)
            self.assertIn("/component-design", dispatch_block)
            self.assertIn(latest_file["path"], dispatch_block)
            self.assertNotIn("v1.md", dispatch_block)
            self.assertNotIn("v2.md", dispatch_block)

            canonical = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
            cand_sha_1 = hashlib.sha256(canonical.read_bytes()).hexdigest()
            q_dir = root / "doc/features" / BLUEPRINT / "blueprint/questioning" / cand_sha_1[:16]
            q_dir.mkdir(parents=True, exist_ok=True)
            cand_rel = f"doc/features/{BLUEPRINT}/blueprint/questioning/{cand_sha_1[:16]}/candidate.yaml"
            (q_dir / "candidate.yaml").write_bytes(canonical.read_bytes())
            (q_dir / "task.md").write_text(task_proc.stdout, encoding="utf-8")
            reply_file = q_dir / "reply.md"
            reply_file.unlink(missing_ok=True)

            def check_feedback(c_rel: str, source_revision: int = 4) -> dict:
                fb_doc = json.dumps({
                    "artifact": "blueprint-review-feedback@1",
                    "blueprint_id": BLUEPRINT,
                    "component_id": "wallet-main",
                    "source_revision": source_revision,
                    "items": [{
                        "feedback_id": f"f-rev{source_revision}",
                        "kind": "opinion",
                        "source_revision": source_revision,
                        "target_ref": "view:logical/node:wallet-balance",
                        "body": "余额刷新要在回到首页时发生，材料没写切账号之后怎样。",
                    }],
                }, ensure_ascii=False)
                p = subprocess.run(
                    ["node", str(fa_script), "--project-root", str(root), "--action", "feedback",
                     "--blueprint", BLUEPRINT, "--questioning-candidate", c_rel],
                    input=fb_doc, capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                return json.loads(p.stdout)

            # 1) 缺回件：feedback 校验直接报 questioning_candidate_invalid（不放行缺件）
            missing = check_feedback(cand_rel, source_revision=4)
            self.assertEqual("invalid", missing["status"], missing)
            self.assertTrue(any(i.get("code") == "questioning_candidate_invalid" for i in missing.get("issues") or []), missing)

            # 2) 非空短回复 vs 完整回复：反馈资格入口返回 ok 与各自 reply_sha256（摘要可区分；核实与隔离完整 final 一致归实际调用方）
            full_final = "## 独立质询结论\nVERDICT: PASS\n" + ("逐项核验明细。\n" * 60)
            truncated_saved = full_final[:180]
            reply_file.write_bytes(truncated_saved.encode("utf-8"))
            got_short = check_feedback(cand_rel, source_revision=4)
            self.assertEqual(("ok", []), (got_short["status"], got_short.get("issues") or []), got_short)
            q_short = got_short.get("questioning") or {}
            self.assertEqual(cand_sha_1, q_short.get("candidate_sha256"))
            self.assertEqual(hashlib.sha256(truncated_saved.encode("utf-8")).hexdigest(), q_short.get("reply_sha256"))
            self.assertNotEqual(hashlib.sha256(full_final.encode("utf-8")).hexdigest(), q_short.get("reply_sha256"))

            reply_file.write_bytes(full_final.encode("utf-8"))
            got_full = check_feedback(cand_rel, source_revision=4)
            self.assertEqual(("ok", []), (got_full["status"], got_full.get("issues") or []), got_full)
            q_full = got_full.get("questioning") or {}
            self.assertEqual(hashlib.sha256(full_final.encode("utf-8")).hexdigest(), q_full.get("reply_sha256"))

            # 3) 两候选（首版 rev 4 → 修订版 rev 5）：同步重绑 CU 并重渲 rev 5 原生投影（valid）；旧 rev 4 反馈被拒，新 rev 5 任务与合法反馈均通过
            canonical.write_text(canonical.read_text(encoding="utf-8").replace("revision: 4", "revision: 5", 1) + "\n# rev5\n", encoding="utf-8")
            fp_cmd = subprocess.run(
                ["node", "--input-type=module", "-e", _REFRESH_BP_FP, str(root), str(canonical)],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(0, fp_cmd.returncode, fp_cmd.stdout + fp_cmd.stderr)
            bp_read = subprocess.run(
                ["node", str(fa_script), "--project-root", str(root), "--action", "blueprint", "--blueprint", BLUEPRINT, "--purpose", "draft"],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(0, bp_read.returncode, bp_read.stderr)
            rev5_ref = json.loads(bp_read.stdout)["blueprint_ref"]
            place_unit(root, BLUEPRINT, rev5_ref)
            cand_sha_2 = hashlib.sha256(canonical.read_bytes()).hexdigest()
            self.assertNotEqual(cand_sha_1, cand_sha_2)
            stale_pass = check_feedback(cand_rel, source_revision=4)
            self.assertEqual("invalid", stale_pass["status"], stale_pass)
            self.assertNotEqual(cand_sha_2, (stale_pass.get("questioning") or {}).get("candidate_sha256"))
            self.assertTrue(any(i.get("id") == "review_feedback_stale_source_revision" for i in stale_pass.get("issues") or []), stale_pass)
            self.assertFalse((root / "doc/features" / BLUEPRINT / "blueprint/questioning" / cand_sha_2[:16] / "reply.md").exists())

            task_proc_2 = subprocess.run(
                ["node", str(root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"),
                 "--project-root", str(root), "--blueprint", BLUEPRINT, "--action", "questioning", "--audience", "reviewer"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, task_proc_2.returncode, task_proc_2.stderr)
            dispatch_2 = task_proc_2.stdout.split("## 7. 派审与留存（主执行者）", 1)[1]
            self.assertIn("（valid）", dispatch_2)
            self.assertIn("/component-design", dispatch_2)
            self.assertIn(cand_sha_2, dispatch_2)
            self.assertIn(f"questioning/{cand_sha_2[:16]}/task.md", dispatch_2)
            self.assertIn(f"questioning/{cand_sha_2[:16]}/reply.md", dispatch_2)
            q_dir_2 = root / "doc/features" / BLUEPRINT / "blueprint/questioning" / cand_sha_2[:16]
            q_dir_2.mkdir(parents=True, exist_ok=True)
            cand_rel_2 = f"doc/features/{BLUEPRINT}/blueprint/questioning/{cand_sha_2[:16]}/candidate.yaml"
            (q_dir_2 / "candidate.yaml").write_bytes(canonical.read_bytes())
            (q_dir_2 / "task.md").write_text(task_proc_2.stdout, encoding="utf-8")
            full_final_2 = "## 修订复核结论（rev 5）\nVERDICT: PASS\n" + ("修订受影响项逐项核验。\n" * 40)
            (q_dir_2 / "reply.md").write_bytes(full_final_2.encode("utf-8"))
            got_rev2 = check_feedback(cand_rel_2, source_revision=5)
            self.assertEqual(("ok", []), (got_rev2["status"], got_rev2.get("issues") or []), got_rev2)
            q_rev2 = got_rev2.get("questioning") or {}
            self.assertEqual(cand_sha_2, q_rev2.get("candidate_sha256"))
            self.assertEqual(hashlib.sha256(full_final_2.encode("utf-8")).hexdigest(), q_rev2.get("reply_sha256"))


class CuFormalKnowledgeDeliveryAndR2Contrasts(UsageStarts, StagePreparation, FreshProject):
    """2.0.9 S03（修订 3 R2）：正式 CU 任务双端送达分面事实与本 CU 归属的上下篇下篇，并验证路由对照边界。"""

    FACET_RENAMED = (
        "---\nname: custom-eng-facts\nkind: facts\nform: facets\napplies_when: 设计与编码核对本项目共享能力\n---\n\n"
        "# 自定义工程事实\n\n## 1. 共享能力\n\n- 公共存储入口：CustomStorageHub\n"
    )
    HALVES_EVENT = (
        "---\nname: custom-telemetry\nkind: facts\nform: halves\napplies_when: 埋点设计与代码落实\n---\n\n"
        "# 统计上报\n\n# 上篇 · 指标设计\n\n## 1. 指标口径\n\n上篇内容标记 UPPER_HALF_MARKER。\n\n"
        "# 下篇 · 端侧落地\n\n## 1. 结算协议\n\n下篇内容标记 LOWER_HALF_MARKER。\n"
    )
    DISABLED_FACET = (
        "---\nname: disabled-facts\nkind: facts\nform: facets\napplies_when: 已禁用\n---\n\n"
        "# 禁用事实\n\n## 1. 不可见\n\nDISABLED_FACT_MARKER。\n"
    )

    def _seed_knowledge(self) -> None:
        kdir = self.root / "doc/extensions/devops/knowledge"
        (kdir / "facts").mkdir(parents=True, exist_ok=True)
        (kdir / "facts/custom-eng-facts.md").write_text(self.FACET_RENAMED, encoding="utf-8")
        (kdir / "facts/custom-telemetry.md").write_text(self.HALVES_EVENT, encoding="utf-8")
        (kdir / "facts/disabled-facts.md").write_text(self.DISABLED_FACET, encoding="utf-8")
        (kdir / "manifest.yaml").write_text(
            "entries:\n"
            "  - {path: facts/custom-eng-facts.md, enabled: true}\n"
            "  - {path: facts/custom-telemetry.md, enabled: true}\n"
            "  - {path: facts/disabled-facts.md, enabled: false}\n",
            encoding="utf-8",
        )

    def _set_blueprint(self, mutate) -> None:
        import yaml  # noqa: PLC0415
        bp_path = self.root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
        cu_path = self.root / "doc/features" / BLUEPRINT / "balance-refresh/change-unit.yaml"
        old_cu = yaml.safe_load(cu_path.read_text(encoding="utf-8"))["component_blueprint_ref"]
        doc = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
        mutate(doc)
        bp_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        fp_cmd = subprocess.run(
            ["node", "--input-type=module", "-e", _REFRESH_BP_FP, str(self.root), str(bp_path)],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(0, fp_cmd.returncode, fp_cmd.stdout + fp_cmd.stderr)
        new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
        new_sha = f"sha256:{hashlib.sha256(bp_path.read_bytes()).hexdigest()}"
        for p in (self.root / "doc/features" / BLUEPRINT / "balance-refresh").rglob("*"):
            if p.is_file() and p.suffix in (".yaml", ".json"):
                txt = p.read_text(encoding="utf-8")
                updated = txt.replace(old_cu["source_fingerprint"], new_fp).replace(old_cu["artifact_sha256"], new_sha)
                if updated != txt:
                    p.write_text(updated, encoding="utf-8")

    def _review_inputs(self) -> dict:
        probe = (
            "const [mod, root, feat] = process.argv.slice(1);"
            "const { reviewInputs } = await import(mod);"
            "const r = reviewInputs(root, feat, 'plan');"
            "process.stdout.write(JSON.stringify({ inputs: r.inputs, docs: r.knowledgeTask?.documents ?? [], text: r.knowledgeTask?.text ?? '' }));"
        )
        p = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             (self.root / "doc/extensions/devops/base/hooks/shared/review-inputs.mjs").resolve().as_uri(),
             str(self.root), CU],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, p.returncode, p.stderr)
        return json.loads(p.stdout)

    def test_dual_delivery_renamed_facets_and_cu_owned_halves_lower_half(self) -> None:
        self.use("candidate")
        self._seed_knowledge()
        self._set_blueprint(lambda d: d.__setitem__("story_details", [{
            "id": "detail-stat-own", "kind": "event", "title": "余额刷新成功率",
            "evidence_refs": ["view:logical/node:wallet-balance"],
            "body": "定义：刷新成功率。\n\n| 统计点 | 触发 |\n|---|---|\n| 首页余额刷新 | 返回首页 |\n",
        }]))
        facets_loc = "doc/extensions/devops/knowledge/facts/custom-eng-facts.md"
        halves_loc = "doc/extensions/devops/knowledge/facts/custom-telemetry.md"
        # S31 + S04：已有蓝图与 CU 身份时，未冻结预览即先送达分面事实与本 CU 归属下篇的可打开定位与摘要（且不含禁用事实、不记阶段开始），
        # 同时保持「执行范围未冻结」边界提示，写入真实接口/契约前再冻结绑定原生选中输入
        preview = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, preview.returncode, preview.stderr)
        self.assertIn("预览", preview.stdout.splitlines()[0])
        for text in (preview.stdout,):
            self.assertIn(f"- 位置：`{facets_loc}`", text)
            self.assertIn("有效内容摘要 sha256:d92c9f65ff96", text)
            self.assertIn(f"- 位置：`{halves_loc}`", text)
            self.assertIn("- 下面是：前言与下篇（另一篇按位置读原文）", text)
            self.assertIn("有效内容摘要 sha256:7adfb9e21158", text)
            self.assertNotIn("前言与上篇", text)
            self.assertNotIn("DISABLED_FACT_MARKER", text)
            self.assertNotIn("disabled-facts.md", text)
            self.assertNotIn("````markdown", text)
        self.assertEqual({}, self.starts(), "未冻结预览不得提前记阶段开始")
        # 冻结后作者与 Verifier 双端均含改名分面事实与下篇（plan 送定位与摘要、coding 仍送整篇正文），且禁用事实不出现
        fr = self.run_script("knowledge-task.mjs", "--feature", CU, "--freeze-scope")
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
        author = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, author.returncode, author.stderr)
        ri = self._review_inputs()
        for text in (author.stdout, ri["text"]):
            self.assertIn(f"- 位置：`{facets_loc}`", text)
            self.assertIn("有效内容摘要 sha256:d92c9f65ff96", text)
            self.assertIn(f"- 位置：`{halves_loc}`", text)
            self.assertIn("- 下面是：前言与下篇（另一篇按位置读原文）", text)
            self.assertIn("有效内容摘要 sha256:7adfb9e21158", text)
            self.assertNotIn("DISABLED_FACT_MARKER", text)
            self.assertNotIn("disabled-facts.md", text)
            self.assertNotIn("````markdown", text)
        by_path = {d["path"]: d["part"] for d in ri["docs"]}
        self.assertEqual("全文", by_path.get(facets_loc))
        self.assertEqual("下篇", by_path.get(halves_loc))
        purpose_by_key = {i["key"]: i["purpose"] for i in ri["inputs"]}
        self.assertIn("下篇", purpose_by_key.get(halves_loc, ""))
        # spec 动作仍不自动补送下篇
        spec_author = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "spec", "--audience", "author")
        self.assertEqual(0, spec_author.returncode, spec_author.stderr)
        self.assertIn(f"- 位置：`{facets_loc}`", spec_author.stdout)
        self.assertNotIn(halves_loc, spec_author.stdout)
        self.assertNotIn("前言与下篇", spec_author.stdout)

    def test_external_gap_only_event_does_not_inject_halves_lower_half(self) -> None:
        self.use("freeze")
        self._seed_knowledge()
        def set_ext(doc: dict) -> None:
            doc["decisions_and_gaps"]["gaps"] = [{
                "gap_id": "gap-ext-stat", "title": "云侧外部结算", "status": "open_decision",
                "knowledge_state": "unknown", "owner": "bi-team", "needed_by": "future",
                "unlock_condition": "数仓提供口径", "provenance": doc["provenance"],
                "verification_refs": ["verify:gap-ext-stat"],
            }]
            doc["story_details"] = [{
                "id": "detail-stat-ext", "kind": "event", "title": "月活转化率",
                "evidence_refs": ["gap:gap-ext-stat"],
                "body": "纯外部结算指标，本端无上报动作。",
            }]
        self._set_blueprint(set_ext)
        author = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, author.returncode, author.stderr)
        self.assertIn("- 位置：`doc/extensions/devops/knowledge/facts/custom-eng-facts.md`", author.stdout)
        self.assertNotIn("custom-telemetry.md", author.stdout)
        ri = self._review_inputs()
        self.assertNotIn("custom-telemetry.md", ri["text"])


class CuFormalKnowledgeS14Contracts(CuFormalKnowledgeDeliveryAndR2Contrasts):
    """拆类均衡 loadscope：S14 R4–R6 canonical CU 父需求更新路由与物化命令逃逸防护。"""

    # 仅保留下文定义的 R4 / R5-R6 两条用例，不重跑父类 R2 用例
    test_dual_delivery_renamed_facets_and_cu_owned_halves_lower_half = None
    test_external_gap_only_event_does_not_inject_halves_lower_half = None

    def test_s14_r4_canonical_cu_reads_parent_requirement_open_update_and_preserves_story_e5(self) -> None:
        """S14 R4：canonical CU 派审时从父需求目录读开放 update 与 before/notes；父需求收口后卸下，Story 历史语义不变。"""
        self.use("freeze")
        parent_root = self.root / "doc/features" / BLUEPRINT
        rid = "20260101-000000"
        before_rel = f"AR/story-src/updates/{rid}/before"
        notes_rel = f"AR/story-src/updates/{rid}/update-notes.md"
        review_file = parent_root / before_rel / "inbox/review/fetch-1/review.md"
        review_file.parent.mkdir(parents=True, exist_ok=True)
        review_file.write_text("# 评审意见\n补齐恢复路径。\n", encoding="utf-8")
        notes_file = parent_root / notes_rel
        notes_file.parent.mkdir(parents=True, exist_ok=True)
        notes_file.write_text("# update notes\n本轮按评审意见补齐。\n", encoding="utf-8")
        rev_sha = f"sha256:{hashlib.sha256(review_file.read_bytes()).hexdigest()}"
        rec_path = parent_root / f"AR/story-src/updates/{rid}/record.json"
        rec_doc = {
            "id": rid, "status": "open", "mirror": {"path": before_rel}, "owned_before": {},
            "review_inputs": [{"path": "inbox/review/fetch-1/review.md", "sha256": rev_sha}],
        }
        rec_path.write_text(json.dumps(rec_doc, ensure_ascii=False), encoding="utf-8")
        flow_path = parent_root / "AR/story-src/story-flow.json"
        flow_path.parent.mkdir(parents=True, exist_ok=True)
        flow_doc = {"schema": 7, "reqNo": BLUEPRINT, "status": "story_written", "rounds": [], "update": {"open": rid}}
        flow_path.write_text(json.dumps(flow_doc, ensure_ascii=False), encoding="utf-8")
        # 1) 父需求 update 开放 → canonical CU reviewInputs 命中父需求轮次与两份必审输入
        ri_open = self._review_inputs()
        keys_open = {i["key"] for i in ri_open["inputs"]}
        self.assertIn(f"doc/features/{BLUEPRINT}/{before_rel}/inbox/review/fetch-1/review.md", keys_open)
        self.assertIn(f"doc/features/{BLUEPRINT}/{notes_rel}", keys_open)
        # 2) 父需求 update 收口 → canonical CU reviewInputs 卸下，但父需求 Story comparisonContext 仍可读（E5@4）
        flow_doc["update"] = {"open": None, "last_closed": rid}
        rec_doc["status"] = "closed"
        rec_path.write_text(json.dumps(rec_doc, ensure_ascii=False), encoding="utf-8")
        flow_path.write_text(json.dumps(flow_doc, ensure_ascii=False), encoding="utf-8")
        ri_closed = self._review_inputs()
        keys_closed = {i["key"] for i in ri_closed["inputs"]}
        self.assertNotIn(f"doc/features/{BLUEPRINT}/{notes_rel}", keys_closed)
        cc_probe = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const [mod, root, feat, flowPath] = process.argv.slice(1);"
             "const fs = await import('node:fs');"
             "const { comparisonContext } = await import(mod);"
             "process.stdout.write(JSON.stringify(comparisonContext(root, feat, JSON.parse(fs.readFileSync(flowPath,'utf8')))));",
             (self.root / "doc/extensions/devops/base/skills/story/scripts/core/story/review-object.mjs").resolve().as_uri(),
             str(self.root), BLUEPRINT, str(flow_path)],
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(0, cc_probe.returncode, cc_probe.stderr)
        self.assertEqual(rid, json.loads(cc_probe.stdout)["rid"])

    def test_s14_r5_and_r6_materialized_commands_execute_and_out_blocks_link_escape(self) -> None:
        """S14 R5/R6：从实际物化的 SKILL.md 与 design.md 提取取包命令可执行且 spec/plan 篇别正确；--out 经原生 realProjectPath 拦链接逃逸。"""
        import os  # noqa: PLC0415
        import re  # noqa: PLC0415
        self.use("freeze")
        self._seed_knowledge()
        self._set_blueprint(lambda d: d.__setitem__("story_details", [{
            "id": "detail-stat-own", "kind": "event", "title": "余额刷新成功率",
            "evidence_refs": ["view:logical/node:wallet-balance"],
            "body": "定义：刷新成功率。\n\n| 统计点 | 触发 |\n|---|---|\n| 首页余额刷新 | 返回首页 |\n",
        }]))
        # R5：从 SKILL.md 与 design.md 实际正文提取命令模板并原样代换参数执行
        pat = re.compile(r"node <ext>/devops/base/hooks/shared/knowledge-task\.mjs [^\n`]+--out <工程内相对路径>")
        for rel, phase, expect_in, expect_out in [
            ("doc/extensions/devops/base/skills/story-knowledge/SKILL.md", "plan", "前言与下篇", "前言与上篇"),
            ("doc/extensions/devops/base/skills/story/phases/design.md", "spec", "doc/extensions/devops/knowledge/facts/custom-eng-facts.md", "前言与下篇"),
        ]:
            with self.subTest(doc=rel, phase=phase):
                txt = (self.root / rel).read_text(encoding="utf-8")
                scope_txt = txt.split("## 范围未冻结时", 1)[1] if "## 范围未冻结时" in txt else txt
                m = pat.search(scope_txt)
                self.assertIsNotNone(m, f"{rel} 缺少完整可执行 knowledge-task.mjs --out 命令")
                out_rel = f"doc/features/{BLUEPRINT}/balance-refresh/{phase}/materialized-task.md"
                cmd_str = (m.group(0)
                           .replace("<ext>", "doc/extensions")
                           .replace("<工程根>", str(self.root)).replace("<根>", str(self.root))
                           .replace("<Feature id>", CU).replace("<FID>", CU)
                           .replace("<阶段>", phase).replace(" --action P ", f" --action {phase} ")
                           .replace("<工程内相对路径>", out_rel))
                proc = subprocess.run(cmd_str.split(), cwd=str(self.root), capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=120)
                self.assertEqual(0, proc.returncode, f"cmd={cmd_str}\n{proc.stdout}\n{proc.stderr}")
                body = (self.root / out_rel).read_text(encoding="utf-8")
                self.assertIn(expect_in, body)
                self.assertNotIn(expect_out, body)

        # R6：工程内目录链接指向工程外时，--out 必须拒绝写入且工程外无文件落盘
        outside = Path(tempfile.mkdtemp(prefix="story-r6-outside-"))
        self.addCleanup(shutil.rmtree, outside, True)
        link_dir = self.root / "doc/features/link-escape"
        link_dir.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(link_dir), str(outside)],
                                capture_output=True, text=True, check=False)
            self.assertEqual(0, mk.returncode, mk.stdout + mk.stderr)
        else:
            os.symlink(outside, link_dir)
        esc = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan",
                              "--audience", "author", "--out", "doc/features/link-escape/sub/task.md")
        self.assertEqual(2, esc.returncode, esc.stdout + esc.stderr)
        self.assertFalse((outside / "sub" / "task.md").exists(), "链接逃逸写出了工程外文件")


class S15AndS05DeliveryAndReviewInputsTests(CuFormalKnowledgeDeliveryAndR2Contrasts):
    """S15 (R6) & S05 (R08/R09)：
    1) 无独立评审投影的冻结小 CU 作者与独核只接收原生 binding 真实可达路径，不猜测 component-blueprint.review.md；
    2) 统一阅读口吻（先看决定、已选义务及影响当前决策的原件）；
    3) required_outputs 未取得时不伪报无 requested_results；reviewInputs 仅在 required_outputs 明确含 plan.md 时必审正文。
    """

    test_dual_delivery_renamed_facets_and_cu_owned_halves_lower_half = None
    test_external_gap_only_event_does_not_inject_halves_lower_half = None

    def test_s15_small_cu_without_projection_delivers_real_binding_paths_to_author_and_verifier(self) -> None:
        self.use("candidate")
        self._seed_knowledge()
        proj = self.root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.review.md"
        proj.unlink(missing_ok=True)
        self.assertFalse(proj.exists())

        # 1) 未冻结预览：保留「未决（执行范围未冻结」前缀，且仅指向真实可达的蓝图 canonical 路径，不指向不存在的 acceptance.yaml
        preview = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, preview.returncode, preview.stderr)
        front_prev = preview.stdout.split("## 2.", 1)[0]
        self.assertIn("未决（执行范围未冻结", front_prev)
        self.assertIn(f"doc/features/{BLUEPRINT}/blueprint/component-blueprint.yaml", front_prev)
        self.assertNotIn("balance-refresh/acceptance.yaml", front_prev)
        self.assertNotIn("component-blueprint.review.md", preview.stdout)
        self.assertNotIn("````markdown", preview.stdout)
        self.assertIn("有效内容摘要 sha256:", preview.stdout)

        # 2) 冻结后（无物理 acceptance.yaml、无评审投影）：作者与独核均拿到 derive binding 的真实来源，统一阅读口吻
        fr = self.run_script("knowledge-task.mjs", "--feature", CU, "--freeze-scope")
        self.assertEqual(0, fr.returncode, fr.stdout + fr.stderr)
        author = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, author.returncode, author.stderr)
        ri = self._review_inputs()
        pv = subprocess.run(
            ["node", "--input-type=module", "-e",
             "const m = (await import(process.argv[1])).default;"
             "const out = await m({ phase: 'plan', feature: process.argv[2], projectRoot: process.argv[3] });"
             "process.stdout.write((out.promptFragments || []).join('\\n'));",
             (self.root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri(),
             CU, str(self.root)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, pv.returncode, pv.stderr)

        for body in (author.stdout, ri["text"], pv.stdout):
            self.assertNotIn("component-blueprint.review.md", body)
            self.assertIn(f"doc/features/{BLUEPRINT}/blueprint/component-blueprint.yaml", body)
            self.assertIn("derive derive.blueprint-acceptance", body)
            self.assertNotIn("````markdown", body)
            self.assertIn("有效内容摘要 sha256:", body)
        self.assertIn("先看本 CU 决定、已选义务及影响当前决策的约束原文与有效出处（必须打开读）", author.stdout)
        self.assertNotIn("只有条款解释、选型、例外或输入换版", author.stdout)

        # 3) 物化物理 acceptance.yaml 后再冻结检查，呈现真实可达的 artifact 路径
        self.use("materialize", "freeze")
        self._seed_knowledge()
        acc_file = self.root / f"doc/features/{BLUEPRINT}/balance-refresh/acceptance.yaml"
        self.assertTrue(acc_file.is_file())
        author_art = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, author_art.returncode, author_art.stderr)
        self.assertIn(f"doc/features/{BLUEPRINT}/balance-refresh/acceptance.yaml", author_art.stdout)
        self.assertIn("有效验收来自原生绑定产物", author_art.stdout)

    def test_s18_derived_acceptance_criteria_and_boundaries_reach_spec_and_plan_authors(self) -> None:
        """S18：无物理 `acceptance.yaml` 的小 CU 原生派生验收，在 `spec` 与 `plan` 作者任务均给出 `criteria`/`boundaries` 条件与边界原文及绑定来源，且不与 `statDelivery` 重复输出。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(root=Path(tmp) / "p")
            bp_path = root / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
            bp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
            dev_view = next(v for v in bp["design_views"] if v["view_id"] == "development")
            node = dev_view["nodes"][0]
            node["acceptance"]["boundaries"] = [
                {
                    "id": "BD-001",
                    "priority": "P0",
                    "description": "余额为空态时保留占位并提示暂无可用数据",
                    "scenario": "首次进入且余额字段为空",
                    "handling": "保留占位文案并提示暂无可用数据",
                    "expected_behavior": "界面展示占位文案且不出现空值报错",
                    "ut_layer": "unit",
                    "ut_focus": "空态分支保留占位展示",
                }
            ]
            bp_path.write_text(yaml.safe_dump(bp, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu_yaml = root / "doc/features" / BLUEPRINT / "balance-refresh/change-unit.yaml"
            old_fp = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))["component_blueprint_ref"]["source_fingerprint"]
            old_sha = yaml.safe_load(cu_yaml.read_text(encoding="utf-8"))["component_blueprint_ref"]["artifact_sha256"]
            subprocess.run(["node", "--input-type=module", "-e", _REFRESH_BP_FP, str(root), str(bp_path)],
                           capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
            new_fp = yaml.safe_load(bp_path.read_text(encoding="utf-8"))["source_fingerprint"]
            new_sha = "sha256:" + hashlib.sha256(bp_path.read_bytes()).hexdigest()
            cu_yaml.write_text(cu_yaml.read_text(encoding="utf-8").replace(old_fp, new_fp).replace(old_sha, new_sha), encoding="utf-8")
            prepare(root, "freeze")
            acc_file = root / f"doc/features/{BLUEPRINT}/balance-refresh/acceptance.yaml"
            self.assertFalse(acc_file.exists())

            kt = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
            for action in ("spec", "plan"):
                proc = subprocess.run(
                    ["node", str(kt), "--project-root", str(root), "--feature", CU, "--action", action, "--audience", "author"],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, proc.returncode, proc.stderr)
                duties = proc.stdout.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
                for needle in (
                    "derive derive.blueprint-acceptance",
                    f"doc/features/{BLUEPRINT}/blueprint/component-blueprint.yaml",
                    "criteria `AC-001`",
                    "expected_result：账户卡片展示最新余额",
                    "boundaries `BD-001`",
                    "description：余额为空态时保留占位并提示暂无可用数据",
                    "scenario：首次进入且余额字段为空",
                    "expected_behavior：界面展示占位文案且不出现空值报错",
                ):
                    self.assertIn(needle, duties, (action, needle))
                self.assertEqual(1, duties.count("boundaries `BD-001`"), (action, "验收条目重复输出"))

        # 加上本 CU 埋点明细后，在独立新工作区冻结，plan 作者由 statDelivery 输出完整条目且不再重复输出「解析验收条目原文」
        with tempfile.TemporaryDirectory() as tmp2:
            root2 = make_project(root=Path(tmp2) / "p")
            bp_path2 = root2 / "doc/features" / BLUEPRINT / "blueprint/component-blueprint.yaml"
            bp2 = yaml.safe_load(bp_path2.read_text(encoding="utf-8"))
            dev_view2 = next(v for v in bp2["design_views"] if v["view_id"] == "development")
            node2 = dev_view2["nodes"][0]
            node2["acceptance"]["boundaries"] = [
                {
                    "id": "BD-001",
                    "priority": "P0",
                    "description": "余额为空态时保留占位并提示暂无可用数据",
                    "scenario": "首次进入且余额字段为空",
                    "handling": "保留占位文案并提示暂无可用数据",
                    "expected_behavior": "界面展示占位文案且不出现空值报错",
                    "ut_layer": "unit",
                    "ut_focus": "空态分支保留占位展示",
                }
            ]
            bp2["story_details"] = [{
                "id": "detail-refresh-event", "kind": "event", "title": "余额刷新埋点",
                "body": "刷新结果进统计。\n\n| 统计点 | 动作 |\n|---|---|\n| 余额刷新 | 返回首页 |",
                "evidence_refs": [f"view:{dev_view2['view_id']}/node:{node2['node_id']}"],
            }]
            bp_path2.write_text(yaml.safe_dump(bp2, allow_unicode=True, sort_keys=False), encoding="utf-8")
            cu_yaml2 = root2 / "doc/features" / BLUEPRINT / "balance-refresh/change-unit.yaml"
            old_fp2 = yaml.safe_load(cu_yaml2.read_text(encoding="utf-8"))["component_blueprint_ref"]["source_fingerprint"]
            old_sha2 = yaml.safe_load(cu_yaml2.read_text(encoding="utf-8"))["component_blueprint_ref"]["artifact_sha256"]
            subprocess.run(["node", "--input-type=module", "-e", _REFRESH_BP_FP, str(root2), str(bp_path2)],
                           capture_output=True, text=True, encoding="utf-8", check=True, timeout=60)
            new_fp2 = yaml.safe_load(bp_path2.read_text(encoding="utf-8"))["source_fingerprint"]
            new_sha2 = "sha256:" + hashlib.sha256(bp_path2.read_bytes()).hexdigest()
            cu_yaml2.write_text(cu_yaml2.read_text(encoding="utf-8").replace(old_fp2, new_fp2).replace(old_sha2, new_sha2), encoding="utf-8")
            prepare(root2, "freeze")
            kt2 = root2 / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
            plan_stat = subprocess.run(
                ["node", str(kt2), "--project-root", str(root2), "--feature", CU, "--action", "plan", "--audience", "author"],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, plan_stat.returncode, plan_stat.stderr)
            duties_stat = plan_stat.stdout.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
            self.assertIn("验收条目（完整字段）：", duties_stat)
            self.assertNotIn("解析验收条目原文（当前绑定有效条目）：", duties_stat)
            self.assertEqual(1, duties_stat.count("boundaries `BD-001`"))

        # 核 spec/author.md 与 plan/author.md 的 S18 规则一致
        spec_author = (REPO_ROOT / "extensions/devops/base/hooks/spec/author.md").read_text(encoding="utf-8")
        plan_author = (REPO_ROOT / "extensions/devops/base/hooks/plan/author.md").read_text(encoding="utf-8")
        self.assertNotIn("照录了与本单位相关的 Story 小节", spec_author)
        self.assertIn("原生 resolved acceptance", spec_author)
        self.assertNotIn("物理 `spec.md`/`acceptance.yaml` 存在则直接读文件", plan_author)
        self.assertIn("原生 resolved acceptance", plan_author)

    def test_s05_unacquired_required_outputs_and_review_inputs_plan_md_gating(self) -> None:
        # 1) 未冻结：readFeature 给出 required_outputs: null 与原因；reviewInputs 在 gaps 披露，且不将盘上 plan/plan.md 列入必审
        self.use()
        plan_md = self.root / f"doc/features/{BLUEPRINT}/balance-refresh/plan/plan.md"
        plan_md.parent.mkdir(parents=True, exist_ok=True)
        plan_md.write_text("# 旧草稿\n", encoding="utf-8")
        _, unfrozen_f = self.feature("plan")
        self.assertIsNone(unfrozen_f["required_outputs"])
        self.assertIn("未冻结", unfrozen_f["required_outputs_reason"])
        ri_probe = (
            "const [mod, root, feat] = process.argv.slice(1);"
            "const { reviewInputs } = await import(mod);"
            "const r = reviewInputs(root, feat, 'plan');"
            "process.stdout.write(JSON.stringify({ inputs: r.inputs, gaps: r.gaps }));"
        )
        mod_uri = (self.root / "doc/extensions/devops/base/hooks/shared/review-inputs.mjs").resolve().as_uri()
        p0 = subprocess.run(["node", "--input-type=module", "-e", ri_probe, mod_uri, str(self.root), CU],
                            capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, p0.returncode, p0.stderr)
        d0 = json.loads(p0.stdout)
        self.assertTrue(any("required_outputs" in g for g in d0["gaps"]), d0["gaps"])
        self.assertFalse(any(i["key"].endswith("plan/plan.md") for i in d0["inputs"]), d0["inputs"])

        # 2) typed-only 冻结（无 plan.md）：盘上有旧 plan/plan.md 仍不纳入必审，contracts.yaml 继续核
        prepare(self.root, "freeze")
        _, frozen_typed = self.feature("plan")
        self.assertIsInstance(frozen_typed["required_outputs"], list)
        self.assertFalse(any(str(x).endswith("plan.md") for x in frozen_typed["required_outputs"]))
        p1 = subprocess.run(["node", "--input-type=module", "-e", ri_probe, mod_uri, str(self.root), CU],
                            capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, p1.returncode, p1.stderr)
        d1 = json.loads(p1.stdout)
        self.assertFalse(any(i["key"].endswith("plan/plan.md") for i in d1["inputs"]), d1["inputs"])
        self.assertTrue(any(i["key"].endswith("contracts.yaml") and i["required"] for i in d1["inputs"]), d1["inputs"])

        # 3) 显式要求 plan.md 冻结：plan/plan.md 纳入 required=True 必审；且冻结但阻塞/无 inputContext 时不误报（无显式 requested_results）
        self.use()
        prepare(self.root, "prepare_plan")
        _, frozen_plan = self.feature("plan")
        self.assertTrue(any(str(x).endswith("plan.md") for x in frozen_plan["required_outputs"] or []))
        p2 = subprocess.run(["node", "--input-type=module", "-e", ri_probe, mod_uri, str(self.root), CU],
                            capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(0, p2.returncode, p2.stderr)
        d2 = json.loads(p2.stdout)
        plan_entry = next((i for i in d2["inputs"] if i["key"].endswith("plan/plan.md")), None)
        self.assertIsNotNone(plan_entry, d2["inputs"])
        self.assertTrue(plan_entry["required"] and plan_entry.get("output"))

        # 验证 knowledge-task 在 f.scope === 'frozen' 且 required_outputs === null 时不输出（无显式 requested_results）
        kt_probe = (
            "const [mod, faMod, root, feat] = process.argv.slice(1);"
            "const kt = await import(mod);"
            "const fa = await import(faMod);"
            "const r = fa.readFeature(root, feat, 'plan');"
            "r.required_outputs = null; r.required_outputs_reason = '未取得：模拟原生未返回 required_outputs';"
            "process.stdout.write(kt.knowledgeTask(root, { action: 'plan', audience: 'author', feature: feat }));"
        )
        p3 = subprocess.run(
            ["node", "--input-type=module", "-e", kt_probe,
             (self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs").resolve().as_uri(),
             (self.root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs").resolve().as_uri(),
             str(self.root), CU],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(0, p3.returncode, p3.stderr)
        self.assertNotIn("（无显式 requested_results）", p3.stdout)
        self.assertIn("未取得：模拟原生未返回 required_outputs", p3.stdout)

    def test_s21_native_ownership_in_feature_and_front_block(self) -> None:
        """S21：readFeature 透出 phase_chain/scope_owner/frozen_scope_fingerprint/facts_context，knowledge-task 第 1 块直接呈现且 review-inputs 对齐 CU 定位。"""
        self.use("candidate")
        _, unfrozen = self.feature("plan")
        self.assertIsNone(unfrozen["phase_chain"])
        self.assertIsNone(unfrozen["scope_owner"])
        self.assertIsNone(unfrozen["frozen_scope_fingerprint"])
        self.assertIsNone(unfrozen["facts_context"])
        prev_task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, prev_task.returncode, prev_task.stderr)
        prev_front = prev_task.stdout.split("## 1. 当前动作与对象", 1)[1].split("## 2.", 1)[0]
        self.assertIn("- 当前范围持有者：未冻结", prev_front)

        prepare(self.root, "freeze")
        _, frozen = self.feature("plan")
        self.assertEqual("frozen", frozen["scope"])
        self.assertEqual("feature", frozen["scope_owner"])
        self.assertIsNone(frozen["run_id"])
        self.assertEqual(["plan", "coding", "review", "ut", "testing"], frozen["phase_chain"])
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", frozen["frozen_scope_fingerprint"] or ""))
        self.assertEqual({"first_phase": "plan", "has_baseline": False, "baseline_established_by": None,
                          "rebuild_reason": None, "expected_establishing": "plan"}, frozen["facts_context"])

        author_task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, author_task.returncode, author_task.stderr)
        front = author_task.stdout.split("## 1. 当前动作与对象", 1)[1].split("## 2.", 1)[0]
        self.assertIn("- 当前范围持有者：`feature`", front)
        self.assertIn(frozen["frozen_scope_fingerprint"], front)
        self.assertIn("- 实际 `phase_chain`：`plan` → `coding` → `review` → `ut` → `testing`", front)
        self.assertIn("established_by: plan", front)

        self._seed_knowledge()
        ri = self._review_inputs()
        purposes = [it.get("purpose", "") for it in ri["inputs"]]
        self.assertTrue(any("定位与摘要在知识任务第 4 块，按此文件位置直接打开原件读" in p for p in purposes), purposes)
        self.assertFalse(any("本单位相关知识的正文（" in p for p in purposes), purposes)
        rev_task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "reviewer")
        self.assertEqual(0, rev_task.returncode, rev_task.stderr)
        self.assertIn("按第 4 块位置与摘要直接打开相关知识原件核被审对象", rev_task.stdout)


if __name__ == "__main__":
    unittest.main()
