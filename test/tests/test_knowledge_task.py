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
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml
from ext_workspace import REPO_ROOT, installed_package, link_framework

sys.path.insert(0, str(REPO_ROOT / "test" / "scripts"))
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


def expand_pre_verifier(root: Path, text: str) -> str:
    assert len(text.encode("utf-8")) <= 3072, f"pre_verifier 注入超 3072 B：{len(text.encode('utf-8'))}"
    m = re.search(r"完整对照表路径：`([^`]+)`", text)
    if not m:
        return text
    return text + "\n" + (root / m.group(1)).read_text(encoding="utf-8")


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
        # 同一个真实 CLI：参数先于任何读取失败（缺 --feature、缺 --phase、非法 --purpose、未知 --action），工程一个字节不动
        before = files_under(self.root / "doc")
        self.assertEqual(2, self.access("--action", "feature")[0])
        self.assertEqual(2, self.access("--action", "feature", "--feature", CU)[0])
        self.assertEqual(2, self.access("--action", "blueprint", "--blueprint", BLUEPRINT, "--purpose", "x")[0])
        self.assertEqual(2, self.access("--action", "other")[0])
        self.assertEqual(before, files_under(self.root / "doc"), "参数失败却读写了需求目录")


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

    def test_a_local_contract_changed_after_freezing_follows_the_native_owner(self) -> None:
        """冻结后改了本地契约：契约归 plan 产出，plan 读到的就是改后的本地契约；下游 review 原生判过期，
        不能借蓝图派生变绿，知识任务失败、不给半份。读取不写任何东西。
        改之前同一次 resolver 已交出这份 artifact 的身份、依赖与指纹；改之后 owner 不变，依赖与指纹跟着真实字节走。"""
        self.use("materialize", "freeze")
        unit = f"doc/features/{BLUEPRINT}/balance-refresh"
        code, frozen = self.feature("plan")
        self.assertEqual((0, "ok", "frozen"), (code, frozen["status"], frozen["scope"]), frozen)
        binding = frozen["inputs"]["contracts"]["binding"]
        self.assertEqual(("contracts", {"kind": "artifact", "artifact": "contracts@1"}), (binding["input_id"], binding["source"]))
        self.assertEqual({f"{unit}/contracts.yaml", f"{unit}/change-unit.yaml",
                          f"doc/features/{BLUEPRINT}/blueprint/component-blueprint.yaml", REQUIREMENT, IMPACT_BASIS},
                         set(binding["source_refs"]))
        digests = lambda b: {ref: hashlib.sha256((self.root / ref).read_bytes()).hexdigest() for ref in b["source_refs"]}  # noqa: E731
        depended = lambda b: {next(ref for ref in b["source_refs"] if Path(d["path"]).as_posix().endswith(ref)): d["sha256"]  # noqa: E731
                              for d in b["dependencies"]}
        self.assertEqual(digests(binding), depended(binding), "原生绑定的依赖摘要与真实字节不一致")
        self.assertRegex(binding["content_fingerprint"], r"^[0-9a-f]{64}$", "原生绑定的内容指纹没有原样交出")
        self.assertNotIn("LocalOwner", json.dumps(frozen["inputs"]["contracts"]["value"], ensure_ascii=False))

        prepare(self.root, "edit")
        features = self.root / "doc" / "features"
        state = self.root / "framework" / "harness" / "state"
        listed = lambda: sorted(p.name for p in state.iterdir()) if state.is_dir() else []  # noqa: E731
        before, state_before = files_under(features), listed()
        code, out = self.feature("plan")
        self.assertEqual((0, "ok"), (code, out["status"]), out)
        changed = out["inputs"]["contracts"]["binding"]
        self.assertEqual((binding["input_id"], binding["source"], binding["source_refs"]),
                         (changed["input_id"], changed["source"], changed["source_refs"]), "改后 owner 或来源集合变了")
        self.assertEqual(digests(changed), depended(changed), "改后依赖摘要没跟着真实字节走")
        contracts_sha = lambda b: next(d["sha256"] for d in b["dependencies"]  # noqa: E731
                                       if Path(d["path"]).as_posix().endswith(f"{unit}/contracts.yaml"))
        self.assertNotEqual(contracts_sha(binding), contracts_sha(changed), "本地契约的依赖摘要没变")
        self.assertNotEqual(binding["content_fingerprint"], changed["content_fingerprint"], "内容指纹没跟着改后的字节走")
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "plan", "--audience", "author")
        self.assertEqual(0, task.returncode, task.stderr)
        self.assertIn("契约来自 artifact contracts@1。", task.stdout)
        self.assertIn("`components.LocalOwner`：doc/extensions/knowledge/constraints/local.md#LOCAL-1 本地加的义务（验证 ut）",
                      task.stdout, "plan 没读到它自己改过的本地契约")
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

    # S06 R5 契约：knowledge-task.mjs（无论作者、预览、审查者或导入函数）严格只读，不写入 doc/usage.json；
    # 实际工作的 usage.mjs --begin 记使用记录且重跑保留最早起点。

    def test_the_formal_author_task_begins_once_and_the_rest_do_not(self) -> None:
        self.use("freeze")
        module = (self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs").resolve().as_uri()
        imported = subprocess.run(["node", "--input-type=module", "-e",
                                   "await import(process.argv[1]); process.stdout.write('imported');", module],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual("imported", imported.stdout, imported.stderr)
        self.assertEqual(0, self.task("plan", "reviewer").returncode)
        self.assertEqual(0, self.task("plan").returncode)
        self.assertEqual({}, self.starts(), "S06 R5：只读调 knowledge-task.mjs 不得写使用记录")

        usage_js = self.root / "doc/extensions/devops/base/skills/story/scripts/core/usage.mjs"
        b1 = subprocess.run(["node", str(usage_js), "--project-root", str(self.root), "--feature", CU, "--begin", "--step", "plan"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, b1.returncode, b1.stdout + b1.stderr)
        first = self.starts()["plan"]
        b2 = subprocess.run(["node", str(usage_js), "--project-root", str(self.root), "--feature", CU, "--begin", "--step", "plan"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, b2.returncode, b2.stdout + b2.stderr)
        self.assertEqual(first, self.starts()["plan"], "重跑 begin 换了最早起点")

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

    def test_a_phase_the_native_resolver_blocks_fails_the_task(self) -> None:
        """原生判本阶段缺必需能力（无 run 的 coding 缺需求正文）：照原生结论失败，不当作空义务。"""
        code, out = self.feature("coding")
        self.assertEqual((1, "invalid", "blocked"), (code, out["status"], out["assurance"]), out)
        self.assertEqual("capability_blocked", out["issues"][0]["code"])
        task = self.run_script("knowledge-task.mjs", "--feature", CU, "--action", "coding", "--audience", "author")
        self.assertEqual((1, ""), (task.returncode, task.stdout))
        # 同一个 CLI 的坏输入：平铺 Feature 的契约形状坏了、Feature 不存在、CU id 非法，都失败且不给半份
        broken = self.root / "doc" / "features" / "flat-bad"
        broken.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, broken, True)
        (broken / "contracts.yaml").write_text("feature: flat-bad\nfiles: wrong-shape\n", encoding="utf-8")
        bad_shape = self.run_script("knowledge-task.mjs", "--feature", "flat-bad", "--action", "coding", "--audience", "author")
        self.assertEqual((1, ""), (bad_shape.returncode, bad_shape.stdout))
        self.assertIn("feature_spec_shape", bad_shape.stderr)
        missing = self.run_script("knowledge-task.mjs", "--feature", "no-such-flat", "--action", "coding", "--audience", "author")
        self.assertEqual((1, ""), (missing.returncode, missing.stdout))
        self.assertIn("feature_missing", missing.stderr)
        invalid = self.run_script("knowledge-task.mjs", "--feature", "cu-bad", "--action", "plan", "--audience", "author")
        self.assertEqual((1, ""), (invalid.returncode, invalid.stdout))
        self.assertIn("change_unit_feature_id_invalid", invalid.stderr)

    # 候选记下了需求来源文件：按它恢复，与原生同结果，审查者拿到同一份任务。


class BeforeTheScopeIsFrozen(UsageStarts, StagePreparation, FreshProject):
    """范围候选已生成、还没冻结（`use("candidate")`）：同一种准备归成一组。"""

    # 作者取 Feature 阶段的正式任务就是开始这一阶段：命令入口记使用记录的 begin，重取保留最早的起点；
    # 预览、审查者与被导入的渲染函数都不记。


    # 独立 spec / plan 入口、范围还没冻结、本阶段投影还没物化：作者任务的缺口指向冻结之前先跑原生
    # `prepare-blueprint-design --phase`；照它跑，spec 只物化验收、plan 只物化契约且不重写已有验收，物化之后不再提示。

    # 首阶段：先原生准备范围，再重取任务动笔；接续的阶段准备只出本阶段自己那份。

    def test_the_first_phase_is_prepared_natively_before_the_task_is_used(self) -> None:
        """首阶段（S41 R4）：范围未冻结时作者先读知识预览（送达事实/规约/模式与归属、零 usage 零写盘）；再经 --freeze-scope 绑定后重取正式任务。"""
        self.use("candidate")
        # 范围未冻结时同一次 owner 解析只有身份：阶段输入不由 Extension 自己派生顶上，也不代为冻结
        code, unfrozen = self.feature("plan")
        self.assertEqual((0, "ok"), (code, unfrozen["status"]), unfrozen)
        self.assertEqual({"kind": "cu", "blueprintId": BLUEPRINT, "changeUnitId": "balance-refresh"},
                         {k: unfrozen["identity"][k] for k in ("kind", "blueprintId", "changeUnitId")})
        self.assertEqual("doc/features/wallet-balance-refresh/balance-refresh", unfrozen["feature_path"])
        self.assertTrue(unfrozen["design_refs"])
        self.assertEqual(("not_frozen", {}), (unfrozen["scope"], unfrozen["inputs"]))
        self.assertFalse((self.root / unfrozen["feature_path"] / "execution-scope.json").exists(), "读取代为冻结了范围")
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
        # 核 S05 退场后主作者入口 spec & plan author.md 指向 cu-requirement.md / cu-obligations-<phase>.md 与 Facts 1.1 约束
        self.assertFalse((self.root / "doc/extensions/devops/base/skills/story-knowledge/SKILL.md").exists())
        for phase in ("spec", "plan"):
            author_top = (self.root / f"doc/extensions/devops/base/hooks/{phase}/author.md").read_text(encoding="utf-8").split("## ", 1)[0]
            self.assertNotIn("node -e ", author_top)
            for token in ("cu-requirement.md", f"cu-obligations-{phase}.md", "--freeze-scope", 'schema_version: "1.1"', "established_by", "frozen_scope_fingerprint", "run_id", f"--action {phase}"):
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
        # 一次连续的阶段准备（范围仍未冻结）：Spec 只物化验收、不碰 Plan 的契约；接续 Plan 只出自己那份且不重写已有验收
        self.use("candidate")
        unit = self.root / "doc" / "features" / BLUEPRINT / "balance-refresh"
        self.assertIn(f"{self.HINT} {CU} --phase spec", self.gaps("spec"))
        self.assertEqual(["acceptance.yaml"], self.prepare_phase("spec"))
        self.assertFalse((unit / "contracts.yaml").exists(), "spec 阶段物化了 plan 的契约")
        self.assertNotIn(self.HINT, self.gaps("spec"), "物化之后还在提示")
        # spec 作者在本阶段写完验收（这里补一行作者说明），再进独立 plan
        (unit / "acceptance.yaml").write_bytes((unit / "acceptance.yaml").read_bytes() + "# spec 作者：刷新失败的验收按日志核\n".encode("utf-8"))
        accepted = (unit / "acceptance.yaml").read_bytes()
        self.assertIn(f"{self.HINT} {CU} --phase plan", self.gaps("plan"))
        self.assertIn("contracts.yaml", self.prepare_phase("plan"))
        self.assertEqual(accepted, (unit / "acceptance.yaml").read_bytes(), "plan 重写了已有的验收")
        self.assertNotIn(self.HINT, self.gaps("plan"))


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
        module = (self.ext / "base" / "skills" / "story" / "scripts" / "core" / "materials.mjs").resolve().as_uri()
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
        items_by_id = {it["id"]: it for it in self.index()["items"]}
        state_rel = "AR/story-src/state.json"
        for action, audience in (("design", "author"), ("questioning", "reviewer")):
            with self.subTest(action=action):
                proc = self.task(action, audience)
                self.assertEqual(0, proc.returncode, proc.stderr[-800:])
                index = proc.stdout.split("### 候选采用的来源", 1)[1].split("## 2.", 1)[0]
                self.assertIn(f"`{self.prd}`", index)
                self.assertIn("采用的材料版本", index)
                for key in ("direct:RR/prd.md", "direct:AR/design.md", "local:RR/prd.md", "local:AR/design.md"):
                    if key in items_by_id:
                        it = items_by_id[key]
                        self.assertIn(f"`doc/features/{self.FEATURE}/{it['source']['path']}`（original），sha256:{it['source']['sha256']}", index)
                        self.assertIn(f"`doc/features/{self.FEATURE}/{it['reading']['path']}`（text），sha256:{it['reading']['sha256']}", index)
                self.assertIn("人答原件（必读", index)
                self.assertIn(f"`doc/features/{self.FEATURE}/{state_rel}`（answer_record）", index)
        got = self.readers()
        self.assertEqual([], got["unit"]["problems"])
        self.assertEqual((self.root / self.prd).read_text(encoding="utf-8"), got["unit"]["documents"][self.prd])
        # 候选声明把同一条已采用版本位置写成反斜杠（原生判合法）：施工单位来源的键仍是正斜杠工程路径，内容身份不变
        text = self.canonical.read_bytes().decode("utf-8")
        self.assertIn(self.prd, text, "夹具变了，用例要跟着改")
        self.canonical.write_bytes(text.replace(self.prd, self.prd.replace("/", "\\\\")).encode("utf-8"))
        back = self.readers()
        self.assertEqual([], back["unit"]["problems"])
        self.assertEqual(sorted(got["unit"]["documents"]), sorted(back["unit"]["documents"]))
        self.canonical.write_bytes(text.encode("utf-8"))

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
        cli_mjs = self.ext / "base/skills/story/scripts/core/story-cli.mjs"
        proc = subprocess.run(["node", str(cli_mjs), "import", "--feature", self.FEATURE, "--project-root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        items = design_kit.handed_items(self.root, self.FEATURE, self.access)
        latest = {it["id"]: it for it in self.index()["items"]}
        flow, notes = latest["local:flow.png"]["source"]["path"], latest["local:notes.md"]["source"]["path"]
        [picture] = design_kit.fill_scope_items(
            self.feature_root, self.root,
            [{"item_id": "flow-picture", "kind": "invariant", "source": flow,
              "authority": {"owner": "需求负责人", "formality": "unspecified"}}],
        )
        design_kit.install_blueprint(self.root, self.FEATURE, self.access, items=[*items, {k: v for k, v in picture.items() if k != "authority"}])
        _, self.unit = place_unit(self.root, self.BLUEPRINT, self.blueprint_ref())
        self.assertEqual([], self.readers()["unit"]["problems"])
        index_with_raw = self.task().stdout
        for rel in (flow, notes):
            self.assertIn(f"`doc/features/{self.FEATURE}/{rel}`", index_with_raw, f"{rel} 没进来源索引")

        # 5) 取得 v2 后候选仍采用 v1：任务仍交 v1，不配上新版本
        current = self.feature_root / "inbox" / "notes.md"
        current.write_bytes(current.read_bytes() + "新版本补的一句。\n".encode("utf-8"))
        proc2 = subprocess.run(["node", str(cli_mjs), "import", "--feature", self.FEATURE, "--project-root", str(self.root)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(0, proc2.returncode, proc2.stdout + proc2.stderr)
        v2_file = next(it["reading"]["path"] for it in self.index()["items"] if it["id"] == "local:notes.md" and it["version"] == 2)
        self.assertTrue((self.feature_root / v2_file).is_file())
        index_v1 = self.task().stdout.split("## 2.", 1)[0]
        self.assertIn(f"`{self.prd}`", index_v1)
        self.assertNotIn("v2.md", index_v1, "候选配上了没采用的新版本")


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
        # 链的起点前移到蓝图未起步：discovery 先返回当前入口（六块齐全、从材料索引起手、缺口点名蓝图、作者页），随后设计者仍读到 knowledge context
        not_started = self.run_task("--blueprint", "REQ-DEMO-NEXT", "--action", "discovery", "--audience", "author")
        self.assertEqual(0, not_started.returncode, not_started.stderr)
        for block in ("## 1. 当前动作与对象", "## 2. 有效事实与决定", "## 3. 当前契约与义务",
                      "## 4. 激活知识：索引与本动作的原文", "## 5. 本次完成条件", "## 6. 缺口与责任"):
            self.assertIn(block, not_started.stdout)
        self.assertIn("对象：蓝图 `REQ-DEMO-NEXT`（尚未建立）", not_started.stdout)
        self.assertIn("登记的材料版本见材料索引 `AR/story-src/materials.json`，从那里起手", not_started.stdout)
        self.assertIn("蓝图 REQ-DEMO-NEXT 还不存在：设计作者按原生 component-design 流程建立。",
                      not_started.stdout.split("## 6. 缺口与责任", 1)[1])
        self.assertIn("doc/extensions/devops/base/hooks/blueprint/author.md", not_started.stdout)

        # 夹具蓝图已登记 knowledge_context 与 sample-domain.md 的判断（SMP-01 applied, SMP-02 not_applicable），
        # 未涉及 sample-pattern.md（未选中）与未引用 facts（已引用 sample-facts? 仅 sample-domain）
        disc = self.run_task("--blueprint", self.FEATURE, "--action", "discovery", "--audience", "author")
        des = self.run_task("--blueprint", self.FEATURE, "--action", "design", "--audience", "author")
        ques = self.run_task("--blueprint", self.FEATURE, "--action", "questioning", "--audience", "reviewer")
        for p in (disc, des, ques):
            self.assertEqual(0, p.returncode, p.stderr)

        # 实际来源：激活清单里启用的三份知识，按登记顺序给，路径在工程里真的打得开
        kdir = self.root / "doc/extensions/devops/knowledge"
        refs = [f"doc/extensions/devops/knowledge/{e['path']}"
                for e in yaml.safe_load((kdir / "manifest.yaml").read_text(encoding="utf-8"))["entries"] if e.get("enabled")]
        located = lambda text: re.findall(r"- 位置：`([^`]+)`", text)  # noqa: E731
        indexed = lambda text: re.findall(r"^- `([^`]+)` · ", text, re.M)  # noqa: E731
        for task in (not_started, disc, ques):
            self.assertEqual(refs, located(task.stdout))
        for ref in refs:
            self.assertTrue((self.root / ref).is_file(), ref)

        # 正文：每份知识的真实正文原样送到（上下篇按篇名送前言与本侧那一篇）；知识输入身份逐字段对上真实文件
        def delivered(ref: str, half: str = "上篇") -> str:
            front, body = (self.root / ref).read_text(encoding="utf-8").split("\n---\n", 1)
            select = re.search(r"^\s+select:\s*(.+)$", front, re.M)
            implement = re.search(r"^\s+implement:\s*(.+)$", front, re.M)
            if not select or not implement:
                return body.strip()
            preface, rest = body.split(f"# {select.group(1).strip()}", 1)
            upper, lower = rest.split(f"# {implement.group(1).strip()}", 1)
            lower = re.split(r"^# ", lower, maxsplit=1, flags=re.M)[0]  # 本篇止于下一个同级标题
            part = f"# {select.group(1).strip()}{upper}" if half == "上篇" else f"# {implement.group(1).strip()}{lower}"
            return f"{preface.strip()}\n\n{part.strip()}"

        def identity() -> list[dict]:
            out = []
            for ref in sorted(refs):
                front, _ = (self.root / ref).read_text(encoding="utf-8").split("\n---\n", 1)
                fm = yaml.safe_load(front)
                out.append({"source_ref": ref, "kind": fm["kind"], "form": fm["form"],
                            "sha256": f"sha256:{hashlib.sha256((self.root / ref).read_bytes()).hexdigest()}"})
            return out

        def context(text: str) -> dict:
            duties = text.split("## 3. 当前契约与义务", 1)[1].split("## 4.", 1)[0]
            return json.loads(duties.split("```json\n", 1)[1].split("```", 1)[0])

        for task in (not_started, disc, ques):
            for ref in refs:
                self.assertIn(delivered(ref), task.stdout)
        for task in (not_started, disc, des):
            self.assertEqual(identity(), context(task.stdout)["entries"])
        # questioning 任务带入 S07 真实恢复合同核验句
        self.assertIn("无查询能力时不强加查询", ques.stdout)

        # design 承接有效 discovery 判断：索引仍在，但只展开适用/引用的 sample-domain.md（未选中的 sample-pattern.md 与未引用的 sample-facts.md 不重复展正文）
        domain, pattern, facts = (f"doc/extensions/devops/knowledge/{p}" for p in
                                  ("constraints/sample-domain.md", "design-patterns/sample-pattern.md", "facts/sample-facts.md"))
        self.assertEqual(refs, indexed(des.stdout))
        self.assertEqual([domain], located(des.stdout))
        self.assertIn(delivered(domain), des.stdout)
        self.assertNotIn(delivered(pattern), des.stdout)
        self.assertNotIn(delivered(facts), des.stdout)

        # 知识原文发生变更后，design 自动重新展开变更那份知识的正文；给设计作者的知识输入身份也换成新的一份
        facts_file = self.root / facts
        facts_file.write_text(facts_file.read_text(encoding="utf-8") + "\n补充变更事实。\n", encoding="utf-8")
        des_changed = self.run_task("--blueprint", self.FEATURE, "--action", "design", "--audience", "author")
        self.assertEqual(0, des_changed.returncode, des_changed.stderr)
        self.assertEqual([facts, domain], located(des_changed.stdout))
        self.assertIn(delivered(facts), des_changed.stdout)
        self.assertNotIn(delivered(pattern), des_changed.stdout)
        changed = context(des_changed.stdout)
        self.assertEqual(identity(), changed["entries"])
        self.assertNotEqual(context(des.stdout)["digest"], changed["digest"])
        self.assertIn(f"原文变了 {facts}", des_changed.stdout.split("## 6. 缺口与责任", 1)[1])

        # 接续到计划期：同一知识夹具里的平铺维护 Feature，plan 作者读到完整的角色上下文（这一轮的知识输入身份 + 全部登记知识的正文），spec 作者不拿身份
        (self.root / "doc" / "features" / "flat-maintenance").mkdir(parents=True)
        flat_spec = self.run_task("--feature", "flat-maintenance", "--action", "spec", "--audience", "author")
        flat_plan = self.run_task("--feature", "flat-maintenance", "--action", "plan", "--audience", "author")
        for p in (flat_spec, flat_plan):
            self.assertEqual(0, p.returncode, p.stderr)
        self.assertEqual(identity(), context(flat_plan.stdout)["entries"])
        self.assertEqual(refs, located(flat_plan.stdout))
        for ref in refs:
            self.assertIn(delivered(ref, "下篇"), flat_plan.stdout)
        self.assertNotIn("knowledge_context", flat_spec.stdout)

        # 三类真实消费者（spec 作者、plan 作者、plan 独审）读到的是同一 protocol 与同一正文；
        # 夹具工程只装了知识与清单，阶段判据 overlay 从本次扩展补进来，审查侧的片段才按真实判据装配
        shutil.copytree(self.ext / "base" / "rules", self.root / "doc" / "extensions" / "devops" / "base" / "rules", dirs_exist_ok=True)
        pv = subprocess.run(
            ["node", "--input-type=module", "-e",
             f"const m = (await import({json.dumps((self.ext / 'base' / 'hooks' / 'shared' / 'pre_verifier.mjs').resolve().as_uri())})).default;"
             "const out = await m({ phase: 'plan', feature: 'flat-maintenance', projectRoot: process.argv[1] });"
             "process.stdout.write((out.promptFragments || []).join('\\n\\n'));", str(self.root)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        self.assertEqual(0, pv.returncode, pv.stderr)
        review = expand_pre_verifier(self.root, pv.stdout)
        protocol = "doc/extensions/devops/base/skills/story/reference/knowledge/protocol.md"
        for who, text in (("spec 作者", flat_spec.stdout), ("plan 作者", flat_plan.stdout), ("plan 独审", review)):
            self.assertIn(protocol, text, who)
            for ref in (domain, facts):
                self.assertIn(delivered(ref), text, (who, ref))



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
                return expand_pre_verifier(root, p.stdout)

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
            "const [ktMod, pvMod, root, feat] = process.argv.slice(1);"
            "const { knowledgeTaskData } = await import(ktMod);"
            "const pv = (await import(pvMod)).default;"
            "const kt = knowledgeTaskData(root, { action: 'plan', audience: 'reviewer', feature: feat });"
            "const r = await pv({ phase: 'plan', feature: feat, projectRoot: root });"
            "process.stdout.write(JSON.stringify({ docs: kt.documents ?? [], text: kt.text ?? '', pv: (r.promptFragments || []).join('\\n') }));"
        )
        p = subprocess.run(
            ["node", "--input-type=module", "-e", probe,
             (self.root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs").resolve().as_uri(),
             (self.root / "doc/extensions/devops/base/hooks/shared/pre_verifier.mjs").resolve().as_uri(),
             str(self.root), CU],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(0, p.returncode, p.stderr)
        data = json.loads(p.stdout)
        data["pv"] = expand_pre_verifier(self.root, data["pv"])
        return data

    def test_dual_delivery_renamed_facets_and_cu_owned_halves_lower_half(self) -> None:
        self.use("candidate")
        self._seed_knowledge()

        def coexist(d: dict) -> None:
            # 同一份蓝图里本 CU 持有的埋点明细与一条纯外部结算缺口并存
            d["decisions_and_gaps"]["gaps"] = [{
                "gap_id": "gap-ext-stat", "title": "云侧外部结算", "status": "open_decision",
                "knowledge_state": "unknown", "owner": "bi-team", "needed_by": "future",
                "unlock_condition": "数仓提供口径", "provenance": d["provenance"],
                "verification_refs": ["verify:gap-ext-stat"],
            }]
            d["story_details"] = [
                {"id": "detail-stat-own", "kind": "event", "title": "余额刷新成功率",
                 "evidence_refs": ["view:logical/node:wallet-balance"],
                 "body": "定义：刷新成功率。\n\n| 统计点 | 触发 |\n|---|---|\n| 首页余额刷新 | 返回首页 |\n"},
                {"id": "detail-stat-ext", "kind": "event", "title": "月活转化率",
                 "evidence_refs": ["gap:gap-ext-stat"],
                 "body": "纯外部结算指标，本端无上报动作。"},
            ]
        self._set_blueprint(coexist)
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
        self.assertIn(halves_loc, ri["pv"])
        # 同一实际 CU 的作者与独审送达：相关侧（本 CU 持有的明细与下篇）与外部缺口（结算负责方、解锁条件与不派生本端义务的边界）各读各的，
        # 下篇只按本 CU 持有的明细送一次
        for text in (author.stdout, ri["text"], ri["pv"]):
            self.assertIn("**余额刷新成功率**（detail-stat-own；依据 view:logical/node:wallet-balance）", text)
            self.assertIn("外部结算埋点缺口（仅挂蓝图 gap，不派生本施工单位上报方法或端侧埋点义务；供作者与审查核对结算负责方、解锁条件与边界）：", text)
            self.assertIn("**月活转化率**（detail-stat-ext；依据 gap:gap-ext-stat；关联缺口 gap:gap-ext-stat（负责方：bi-team；解锁条件：数仓提供口径））", text)
            self.assertIn("纯外部结算指标，本端无上报动作。", text)
            self.assertEqual(1, text.count(f"- 位置：`{halves_loc}`"), "下篇没有按本 CU 持有的明细送一次")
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

        for body in (author.stdout, ri["text"], expand_pre_verifier(self.root, pv.stdout)):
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
            # file-bound Spec 与原生 harness 同份解析：正常入口的 assurance 与需求输入状态同原生
            native_proc = subprocess.run(["node", "--input-type=module", "-e", NATIVE_SPEC, str(root), CU, ""],
                                         capture_output=True, text=True, encoding="utf-8", timeout=300)
            self.assertEqual(0, native_proc.returncode, native_proc.stderr[-800:])
            native = json.loads(native_proc.stdout)
            self.assertEqual(("full", "resolved", []), (native["assurance"], native["requirement"], native["blocked"]))
            spec_proc = subprocess.run(
                ["node", str(root / "doc/extensions/devops/base/hooks/shared/framework-access.mjs"),
                 "--project-root", str(root), "--action", "feature", "--feature", CU, "--phase", "spec"],
                capture_output=True, text=True, encoding="utf-8", timeout=300,
            )
            spec_out = json.loads(spec_proc.stdout)
            self.assertEqual((0, "ok", native["assurance"]), (spec_proc.returncode, spec_out["status"], spec_out["assurance"]), spec_out)

            kt = root / "doc/extensions/devops/base/hooks/shared/knowledge-task.mjs"
            for action in ("spec", "plan"):
                proc = subprocess.run(
                    ["node", str(kt), "--project-root", str(root), "--feature", CU, "--action", action, "--audience", "author"],
                    capture_output=True, text=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertTrue(proc.stdout.splitlines()[0].endswith("（作者）"), proc.stdout.splitlines()[0])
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


if __name__ == "__main__":
    unittest.main()
