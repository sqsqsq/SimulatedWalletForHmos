"""双检查点：到目标不终止、同一次对话续第二段、两段各自回流。

D18 要的形态是「先给初评、回流原结果且不终止，再触发同一会话的 update，
第二次评测后终止、回流为 `<需求编号>-update`」。装置原来做不到：到目标就 break，
finalize 的目的地固定成原编号。这一组锁住改完之后的几件确定的事：

  ① **不配就不变**：没有 `after_initial` 的用例行为逐字节照旧；
  ② 第一段到目标停在检查点上，`session` 落了盘、租约照常续，**不终止**；
  ③ 快照要在 worker 停着的时候取；复制期间目录变了就判这次快照作废；
  ④ 没固定快照不许续跑，没回流不许续跑——顺序错了，第一段的产物就只剩快照里那一份；
  ⑤ 第二段的终点**看流程契约那一笔**，不看模型说没说「更新完成」；
  ⑥ 终态文档另名落地，第一段回流的那一份不被覆盖。

真实的两段实跑归 T2，这里一个被测模型都不起。
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_case as rc  # noqa: E402
import run_multi_case as rmc  # noqa: E402




class TheSecondSegmentEndsOnTheContract(unittest.TestCase):
    """第二段写完没有，看 `AR/story-src/state.json` 的 `update`，不看模型的说法。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = self.tmp / "doc" / "features" / "AR1" / "AR" / "story-src"
        self.src.mkdir(parents=True)
        self._real_root = rc.REPO_ROOT
        rc.REPO_ROOT = self.tmp
        self.addCleanup(lambda: setattr(rc, "REPO_ROOT", self._real_root))

    def write_state(self, update: dict | None) -> None:
        body: dict = {"schema": 1, "feature": "AR1"}
        if update is not None:
            body["update"] = update
        (self.src / "state.json").write_text(json.dumps(body), encoding="utf-8")

    def test_update_round_contract_states(self) -> None:
        """无契约不可读、开着轮次未收口、已收口轮次如实返回。"""
        no_contract = rc.update_round("AR1")
        self.assertEqual((False, None), (no_contract["readable"], no_contract["last_closed"]))

        self.write_state({"open": {"id": "20260920-100000", "record": "AR/story-src/updates/20260920-100000/record.json"}, "closed_rounds": []})
        opened = rc.update_round("AR1")
        self.assertEqual(("20260920-100000", None), (opened["open"], opened["last_closed"]))

        self.write_state({"open": None, "closed_rounds": [{"id": "20260920-100000", "closed_at": "2026-09-20T10:10:00Z"}], "last_closed": "20260920-100000"})
        closed = rc.update_round("AR1")
        self.assertEqual((None, "20260920-100000"), (closed["open"], closed["last_closed"]))


class TheCheckpointNeedsAStoppedWorker(unittest.TestCase):
    """快照要在 worker 停着的时候取：跑着复制，复制到一半模型又写一笔。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_digest_only_sees_content_and_place(self) -> None:
        """同一份东西复制一遍摘要不变，内容改变与文件移位均改变摘要。"""
        a, b = self.tmp / "a", self.tmp / "b"
        (a / "x").mkdir(parents=True)
        (a / "x" / "f.md").write_text("内容\n", encoding="utf-8")
        shutil.copytree(a, b)
        first = rc._tree_digest(a)
        self.assertEqual(first, rc._tree_digest(b))
        (b / "x" / "f.md").write_text("改了\n", encoding="utf-8")
        self.assertNotEqual(first, rc._tree_digest(b))
        (a / "x" / "f.md").rename(a / "f.md")
        self.assertNotEqual(first, rc._tree_digest(a))


class TheOrderIsSnapshotThenPromoteThenResume(unittest.TestCase):
    """顺序错了，第一段的产物就只剩快照里那一份——三处各自把关。"""


    def test_a_case_without_a_second_segment_refuses_resume(self) -> None:
        """没配 after_initial 的交互用例也停在第一检查点，但那里只能答本段的交付选择或收工，不投第二段。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cp_dir = out / "checkpoints"
            (cp_dir / "initial").mkdir(parents=True)
            deps_dir = cp_dir / "initial.dependencies"
            deps_dir.mkdir(parents=True)
            tree_digest = rc._tree_digest(cp_dir / "initial")
            dep_manifest = deps_dir / "manifest.json"
            dep_manifest.write_bytes((json.dumps({
                "schema_version": 1, "status": "complete", "tree_digest": tree_digest, "dependencies": [],
            }) + "\n").encode("utf-8"))
            dep_sha = hashlib.sha256(dep_manifest.read_bytes()).hexdigest()
            rev_dir = cp_dir / "initial.review"
            rev_dir.mkdir(parents=True)
            (rev_dir / "manifest.json").write_bytes((json.dumps({
                "schema_version": 2,
                "tree_digest": tree_digest,
                "dependencies_manifest_sha256": dep_sha,
                "files": {},
                "missing_items": [],
            }) + "\n").encode("utf-8"))
            with unittest.mock.patch.object(rc, "_load_case", return_value=(None, out, "AR1")), \
                    unittest.mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, st: st), \
                    unittest.mock.patch.object(rc, "read_state", return_value={
                        "awaiting_kind": "initial_checkpoint", "after_initial": "update"}), \
                    unittest.mock.patch("sys.stdout", new=io.StringIO()) as no_auth_out:
                self.assertEqual(1, rc.cmd_resume_update("c", "/story update AR1"))
                self.assertIn("--authorize-update", no_auth_out.getvalue())
                self.assertFalse((out / rc.RESUME_FILE).exists(), "未授权却仍排了续跑请求")

            for after, ok in ((None, False), ("update", True)):
                with self.subTest(after_initial=after), \
                        unittest.mock.patch.object(rc, "_load_case", return_value=(None, out, "AR1")), \
                        unittest.mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _o, st: st), \
                        unittest.mock.patch.object(rc, "read_state", return_value={
                            "awaiting_kind": "initial_checkpoint", "after_initial": after}), \
                        unittest.mock.patch.object(rc, "deliver_update_inputs", return_value=[]), \
                        unittest.mock.patch.object(rc, "deliver_supplements", return_value=[]), \
                        unittest.mock.patch("sys.stdout", new=io.StringIO()) as out_text:
                    code = rc.cmd_resume_update("c", "/story update AR1", authorize_update=True)
                    self.assertEqual(0 if ok else 1, code, out_text.getvalue())
                    if not ok:
                        self.assertIn("没有第二段", out_text.getvalue())
                        self.assertFalse((out / rc.RESUME_FILE).exists(), "拒绝了却仍排了续跑请求")


    def test_the_snapshot_is_what_gets_promoted(self) -> None:
        """回流的是固定下来的那一份，不是还在跑第二段的工作区；6 场分段身份均通过真实回流落地到对应的 promoted_feature_name。"""
        cases = (
            ("只跑了第一段、没到检查点", {"after_initial": "update", "status": "stop_failed"}, ("initial", True), "AR-1"),
            ("第一段到了检查点", {"after_initial": "update", "status": "concluded_by_host", "checkpoints": {"initial": {"path": "x"}}}, ("initial", False), "AR-1"),
            ("续跑了第二段、没到检查点", {"after_initial": "update", "status": "stopped", "resumed_update": {"text": "t"},
                                  "checkpoints": {"initial": {"path": "x"}}}, ("update", True), "AR-1-update"),
            ("第二段到了检查点", {"after_initial": "update", "status": "finished", "resumed_update": {"text": "t"},
                            "checkpoints": {"initial": {"path": "x"}, "update": {"path": "y"}}}, ("update", False), "AR-1-update"),
            ("单段单自然到达目标", {"status": "finished"}, ("initial", False), "AR-1"),
            ("单段单被停", {"status": "stopped"}, ("initial", True), "AR-1"),
        )
        for name, fields, want_seg, want_dir in cases:
            with self.subTest(name), tempfile.TemporaryDirectory(prefix="cp-promote-seg-") as tmp:
                root = Path(tmp)
                demo = root / "demo"
                demo.mkdir()
                ws = root / "ws"
                (ws / "doc" / "features" / "AR-1").mkdir(parents=True)
                (ws / "doc" / "features" / "AR-1" / "story.md").write_text(f"稿件-{name}", encoding="utf-8")
                bundle = root / "bundle"
                baseline_path = bundle / "cases" / "c" / "workspace-baseline.json"
                baseline_path.parent.mkdir(parents=True)
                rmc.write_json(baseline_path, rmc.snapshot_workspace_sources(ws))
                features_root = root / "maintenance" / "doc" / "features"
                suite = {"bundle_root": str(bundle), "main_source_baseline": rmc.snapshot_workspace_sources(demo)}
                record = {
                    "case": "c", "feature": "AR-1", "workspace": str(ws),
                    "workspace_baseline": str(baseline_path),
                    "execution_status": fields["status"], **fields,
                }
                with unittest.mock.patch.object(rmc, "DEMO_ROOT", demo), \
                        unittest.mock.patch.object(rmc, "FEATURES_ROOT", features_root), \
                        unittest.mock.patch.object(rmc, "run_pointer_state", return_value=None):
                    res = rmc.promote_case_workspace(suite, record)
                self.assertEqual("promoted", res["status"], res)
                self.assertEqual(want_seg, (res["segment"], res["partial"]), name)
                self.assertEqual(f"稿件-{name}", (features_root / want_dir / "story.md").read_text(encoding="utf-8"))
                other_dir = "AR-1-update" if want_dir == "AR-1" else "AR-1"
                self.assertFalse((features_root / other_dir).exists(), f"{name} 不应落到 {other_dir}")

        # 检查点快照回流：即使工作区已被第二段改写，command_promote_checkpoint 仍只回流锚定快照，目的地有冲突时保留两边
        with tempfile.TemporaryDirectory(prefix="cp-promote-snap-") as tmp:
            root = Path(tmp)
            demo = root / "demo"
            demo.mkdir()
            suites_root = root / "suites"
            bundle = suites_root / "suite-cp"
            ws = root / "ws"
            (ws / "doc" / "features" / "AR-1").mkdir(parents=True)
            (ws / "doc" / "features" / "AR-1" / "story.md").write_text("第二段还在改的草稿", encoding="utf-8")
            cp_dir = bundle / "cases" / "c" / "run-1" / "checkpoints"
            snapshot = cp_dir / "initial"
            snapshot.mkdir(parents=True)
            (snapshot / "story.md").write_text("第一段固定快照", encoding="utf-8")
            digest = rmc._checkpoint_tree_digest(snapshot)
            deps = cp_dir / "initial.dependencies"
            deps.mkdir(parents=True)
            (deps / "manifest.json").write_bytes(
                (json.dumps({"status": "complete", "tree_digest": digest, "dependencies": []}) + "\n").encode("utf-8"))
            dep_sha = hashlib.sha256((deps / "manifest.json").read_bytes()).hexdigest()
            rev = cp_dir / "initial.review"
            rev.mkdir(parents=True)
            ev_bytes = b'{"seq":1,"type":"text","content":"ok"}\n'
            (rev / "events.jsonl").write_bytes(ev_bytes)
            (rev / "manifest.json").write_bytes((json.dumps({
                "schema_version": 2, "tree_digest": digest, "dependencies_manifest_sha256": dep_sha,
                "files": {"events.jsonl": hashlib.sha256(ev_bytes).hexdigest()}, "missing_items": [],
            }) + "\n").encode("utf-8"))
            rev_sha = hashlib.sha256((rev / "manifest.json").read_bytes()).hexdigest()
            record = {
                "case": "c", "run_id": "run-1", "feature": "AR-1", "status": "awaiting_reply",
                "checkpoints": {"initial": {
                    "path": str(snapshot), "digest": digest,
                    "dependencies": {"path": str(deps), "manifest_sha256": dep_sha},
                    "review": {"path": str(rev), "manifest_sha256": rev_sha},
                }},
            }
            rmc.write_json(bundle / "suite.json", {"bundle_root": str(bundle), "case_states": {"c": record}, "events": []})
            features_root = root / "maintenance" / "doc" / "features"
            with unittest.mock.patch.object(rmc, "DEMO_ROOT", demo), \
                    unittest.mock.patch.object(rmc, "FEATURES_ROOT", features_root), \
                    unittest.mock.patch.object(rmc, "SUITES_ROOT", suites_root), \
                    unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    unittest.mock.patch("sys.stdout"):
                self.assertEqual(0, rmc.command_promote_checkpoint("suite-cp", "c", "initial"))
                self.assertEqual("第一段固定快照", (features_root / "AR-1" / "story.md").read_text(encoding="utf-8"))
                (features_root / "AR-1" / "story.md").write_text("目的地已有不同内容", encoding="utf-8")
                self.assertEqual(1, rmc.command_promote_checkpoint("suite-cp", "c", "initial"))
                self.assertEqual("目的地已有不同内容", (features_root / "AR-1" / "story.md").read_text(encoding="utf-8"))
                self.assertEqual("第一段固定快照", (snapshot / "story.md").read_text(encoding="utf-8"))




class TheSecondCheckpointAlsoWaits(unittest.TestCase):
    """第二段写完也要停着 —— **快照要在停着的时候取**。

    上一版这里直接 break，run 以 `finished` 收场，而 `checkpoint` 只认等待态：
    TEST §4.4 第 7 步「checkpoint --point update → 后评 → conclude」会卡在第一条命令上。
    """


    def test_the_checkpoint_also_freezes_the_story_reports(self) -> None:
        """Story 的独立审查报告在需求目录之外：检查点与需求目录同一刻固定它。"""
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp) / "ws", Path(tmp) / "out"
            (root / rc.FEATURES_DIR / "AR1").mkdir(parents=True)
            (root / rc.FEATURES_DIR / "AR1" / "story.md").write_text("正文", encoding="utf-8")
            report = root / "doc" / "reports" / "story" / "AR1" / "k1" / "review-original.1.md"
            report.parent.mkdir(parents=True)
            report.write_text("审查原件", encoding="utf-8")
            with unittest.mock.patch.object(rc, "REPO_ROOT", root), \
                    unittest.mock.patch.object(rc, "_load_case", return_value=({}, out, "AR1")), \
                    unittest.mock.patch.object(rc, "reconcile_worker_state", return_value={"status": "awaiting_reply"}), \
                    unittest.mock.patch.object(rc, "read_state", return_value={}), \
                    unittest.mock.patch("sys.stdout", new=io.StringIO()) as said:
                self.assertEqual(0, rc.cmd_checkpoint("c", "initial"))
            self.assertIn("reports_path", json.loads(said.getvalue()))
            kept = out / "checkpoints" / "initial.reports" / "k1" / "review-original.1.md"
            self.assertEqual("审查原件", kept.read_text(encoding="utf-8"))



class EachPointKeepsItsOwnDependencies(unittest.TestCase):
    """检查点与终态各自固定需求目录以外、设计实际依赖的工程文件：同一份来源索引给出清单，需求目录里的随需求树走；
    逐份记期望与实际摘要，读不到或对不上标 incomplete；同一位置同内容复用，内容不同不覆盖；回流按检查点记的清单取同一组。
    来源索引本身由产品的读取入口产生（来源测试覆盖），这里在进程边界给定它。"""

    def setUp(self) -> None:
        import hashlib  # noqa: PLC0415
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "ws"
        self.contract = self.root / "doc" / "design-contracts" / "AR1" / "api.yaml"
        self.contract.parent.mkdir(parents=True)
        self.contract.write_bytes(b"operations: {}\n")
        self.inside = self.root / rc.FEATURES_DIR / "AR1" / "blueprint" / "contracts" / "a.yaml"
        self.inside.parent.mkdir(parents=True)
        self.inside.write_bytes(b"x: 1\n")
        self.sha = lambda b: hashlib.sha256(b).hexdigest()
        self.dest = Path(self._tmp.name) / "out" / "initial.dependencies"

    def index(self, expected: str | None = None, extra: list | None = None) -> dict:
        return {"status": "ok", "problems": [], "authorityFiles": [
            {"path": "doc/design-contracts/AR1/api.yaml", "sha256": f"sha256:{expected or self.sha(self.contract.read_bytes())}",
             "role": "contract_authority"},
            {"path": f"{rc.FEATURES_DIR}/AR1/blueprint/contracts/a.yaml", "sha256": "sha256:" + "0" * 64, "role": "contract_authority"}],
            "projectFiles": list(extra or [])}

    def freeze(self, index: dict) -> dict:
        with unittest.mock.patch.object(rc, "REPO_ROOT", self.root.resolve()), \
                unittest.mock.patch.object(rc, "_source_index", return_value=(index, {"revision": 3}, None)):
            return rc._freeze_dependencies("c", "AR1", "tree-1", self.dest, "initial")

    def manifest(self) -> dict:
        return json.loads((self.dest / "manifest.json").read_text(encoding="utf-8"))


    def test_the_same_point_is_reused_and_different_content_is_not_overwritten(self) -> None:
        first = self.freeze(self.index())
        again = self.freeze(self.index())
        self.assertTrue(again.get("reused"), again)
        self.assertEqual(first["manifest_sha256"], again["manifest_sha256"])
        self.contract.write_bytes(b"operations: {changed: true}\n")
        changed = self.freeze(self.index())
        self.assertFalse(changed["ok"])
        self.assertIn("没有覆盖", changed["error"])
        self.assertEqual(b"operations: {}\n", (self.dest / "project" / "doc" / "design-contracts" / "AR1" / "api.yaml").read_bytes(),
                         "已固定的依赖被后来的字节改掉了")


    def test_promotion_takes_the_dependency_set_the_checkpoint_recorded(self) -> None:
        self.freeze(self.index())
        bundle = Path(self._tmp.name)
        cp_dir = bundle / "cases" / "c" / "run-1" / "checkpoints"
        snapshot = cp_dir / "initial"
        snapshot.mkdir(parents=True)
        shutil.copytree(self.dest, cp_dir / "initial.dependencies")
        record = {"case": "c", "run_id": "run-1", "feature": "AR1", "checkpoints": {"initial": {
            "path": str(snapshot),
            "digest": rc._tree_digest(snapshot),
            "dependencies": {"path": str(cp_dir / "initial.dependencies"), "manifest_sha256": "0" * 64}}}}
        suite = {"case_states": {"c": record}}
        with unittest.mock.patch.object(rmc, "load_suite", return_value=(bundle, suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
            with self.assertRaises(SystemExit) as stop:
                rmc.command_promote_checkpoint("s", "c", "initial")
        self.assertIn("依赖清单", str(stop.exception))

class LongPathsDoNotBreakTheRun(unittest.TestCase):
    """T2 实跑撞上的：Windows 260 字符上限。

    更新轮次的 `before/` 镜像里原样套着带 64 位哈希的阶段报告，放进 output 下的
    检查点目录或 run 的 artifact 副本就过了 300 字符。上一版三处都崩：检查点快照、
    收尾的 artifact 副本（崩在这里 worker 连终态都没写成，被判 worker_lost）、
    宿主侧的回流与摘要。报错还说成「系统找不到指定的路径」——文件明明在。
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(rc._long(self.tmp), ignore_errors=True))

    def deep_tree(self) -> Path:
        """造一棵真的超过 260 字符的目录：路径长度照实跑里那一条的形态。"""
        root = self.tmp / "src"
        leaf = root.joinpath("AR", "story-src", "updates", "20260920-123715", "before",
                             "spec", "reports")
        name = "verifier.material." + "a" * 64 + ".json"
        rc._long(leaf).mkdir(parents=True)
        (rc._long(leaf) / name).write_text("{}", encoding="utf-8")
        return root

    def test_prefix_and_digest_on_long_deep_tree(self) -> None:
        """Windows 长路径前缀只加一次，且两侧摘要口径一致。"""
        p = rc._long(self.tmp)
        if os.name == "nt":
            self.assertTrue(str(p).startswith("\\\\?\\"))
            self.assertEqual(p, rc._long(p), "前缀加了两次")
        else:
            self.assertEqual(self.tmp, p)
        root = self.deep_tree()
        self.assertIsNotNone(rc._tree_digest(root))
        self.assertIsNotNone(rmc._tree_digest(root))







class TheTwoSegmentsAreMeasuredApart(unittest.TestCase):
    """分界取 `state.json` 的 `resumed_at`——带日期与时区。

    `live.jsonl` 的 `ts` 只有时分秒：两段跨过午夜时（第一段晚上跑完、第二段第二天早上
    才续上）根本比不出先后。T2 里 car 两段合计量出 919 分钟，全是夜里的睡眠空档。
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        sys.path.insert(0, str(SCRIPTS))
        import measure_run  # noqa: PLC0415
        self.mr = measure_run

    def test_it_cuts_across_midnight(self) -> None:
        (self.tmp / "state.json").write_text(
            json.dumps({"resumed_at": "2026-09-21T02:34:36+00:00"}), encoding="utf-8")
        events = [{"timestamp": "2026-09-20T20:40:00+08:00"},   # 第一段，前一晚
                  {"timestamp": "2026-09-20T20:51:00+08:00"},
                  {"timestamp": "2026-09-21T10:35:00+08:00"},   # 第二段，第二天早上
                  {"timestamp": "2026-09-21T10:50:00+08:00"}]
        self.assertEqual(2, self.mr.split_at_checkpoint(events, self.tmp))



class TheSecondCheckpointShowsTheReviewClosure(unittest.TestCase):
    """第二检查点把各阶段审查闭环是哪一种带给宿主。

    预跑里 auto 写了审查报告却没同步闭环，summary 仍是「沿用历史 PASS」，模型报了完成；
    宿主要逐份翻文件才看得见。这里只报事实，不判。
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        feature = self.tmp / "doc" / "features" / "AR1"
        for phase, body in (("spec", {"verifier_closure": {"mode": "completed_with_prior_review"},
                                      "readiness_signals": [{"id": "semantic_not_reverified"}],
                                      "verifier_subject_id": "e1de"}),
                            ("plan", {"readiness_signals": [], "verifier_subject_id": "6233"})):
            (feature / phase / "reports").mkdir(parents=True)
            (feature / phase / "reports" / "summary.json").write_text(json.dumps(body),
                                                                      encoding="utf-8")
        patcher = unittest.mock.patch.multiple(rc, REPO_ROOT=self.tmp, FEATURES_DIR="doc/features")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_it_reports_each_phase_as_it_is(self) -> None:
        out = rc.review_closure(self.tmp / "doc" / "features" / "AR1")
        self.assertEqual("completed_with_prior_review", out["spec"]["mode"])
        self.assertEqual(["semantic_not_reverified"], out["spec"]["signals"])
        self.assertEqual([], out["plan"]["signals"])
        self.assertNotIn("coding", out, "没有产物的阶段不该出现")

    def test_phase_results_carry_the_review_apart_from_closure(self) -> None:
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        from contextlib import redirect_stdout  # noqa: PLC0415
        from tools.cli.models import EventPage, RunHandle  # noqa: PLC0415

        facts = {
            "end_at": "phase:plan",
            "target_closed": True,
            "target_complete": True,
            "target_missing": [],
            "responsible_phases": ["spec", "plan"],
            "units": [{
                "change_unit_id": "cu1", "feature_id": "cu-x",
                "feature_path": "doc/features/AR1", "design": "constructable",
                "phases": {p: {"state": "open", "missing": []} for p in ("spec", "plan")},
            }],
        }

        class FakeClient:
            def __init__(self, *a, **k) -> None:
                pass

            def start(self, request):
                return RunHandle(run_id="r-cli", status="running")

            def resume(self, request, on_event=None):
                from types import SimpleNamespace  # noqa: PLC0415
                return SimpleNamespace(run_id="r-cli", status="succeeded", exit_code=0,
                                       failure_kind=None, session_id="s-upd", timed_out=False)

            def poll(self, run_id, **k):
                return EventPage(run_id=run_id, cursor=0, next_cursor=0, has_more=False, events=[],
                                 run={"status": "succeeded", "session_id": "s-upd"})

            def stop(self, *a, **k) -> None:
                pass

        out_root = self.tmp / "out"
        out_dir = out_root / "c-upd" / "r-upd"
        out_dir.mkdir(parents=True)
        (out_dir / rc.RESUME_FILE).write_text(
            json.dumps({"mode": "session_resume", "text": "继续第二段", "source_run_id": "r-init", "session_id": "s-init", "initial_digest": "d1"}),
            encoding="utf-8",
        )
        case = {"id": "c-upd", "ar": "AR1", "prompt": "更新",
                "start_phase": "story", "end_at": "phase:plan", "after_initial": "update"}
        with unittest.mock.patch.object(rc, "OUT_ROOT", out_root), \
                unittest.mock.patch.object(rc, "TARGET", self.tmp), \
                unittest.mock.patch.object(rc, "CliClient", FakeClient), \
                unittest.mock.patch.object(rc, "_load_case", return_value=(case, out_dir, "AR1")), \
                unittest.mock.patch.object(rc, "select_cli", return_value={
                    "id": "opencode-test", "name": "opencode", "model": "test-model", "profile": "build"}), \
                unittest.mock.patch.object(rc, "cli_version", return_value={"value": "test", "why": None}), \
                unittest.mock.patch.object(rc, "snapshot_phase_slot", return_value=None), \
                unittest.mock.patch.object(rc, "restore_phase_slot", return_value="absent"), \
                unittest.mock.patch.object(rc, "update_round", side_effect=[
                    {"open": False, "last_closed": "u1"},
                    {"open": False, "last_closed": "u2"},
                ]), \
                unittest.mock.patch.object(rc, "publish_closure", return_value=facts), \
                unittest.mock.patch.object(rc, "closure_facts", return_value=facts), \
                unittest.mock.patch.object(rc, "pop_conclude_request", return_value=None), \
                unittest.mock.patch.object(rc, "reading_turn", return_value=None), \
                unittest.mock.patch.object(rc, "_run_story_gates", return_value={"story_build_check": "pass"}), \
                unittest.mock.patch.object(rc, "wait_at_update_checkpoint", return_value={
                    "reason": "done", "segment": "update", "turn": 1}), \
                unittest.mock.patch.object(rc, "run_gates", return_value={
                    "story_build_check": "pass", "harness_spec@cu1": "pass", "harness_plan@cu1": "pass"}), \
                unittest.mock.patch.object(rc, "reconcile_update_receipts", return_value={}), \
                unittest.mock.patch.object(rc, "_freeze_dependencies", return_value={"ok": True, "status": "complete"}), \
                redirect_stdout(io.StringIO()), \
                unittest.mock.patch("sys.stderr"):
            code = rc.foreground("c-upd", prepared=True, run_id="r-upd", resume_update_from_initial=True, authorize_update=True)
        self.assertEqual(0, code)
        live_events = [json.loads(line) for line in (out_dir / "live.jsonl").read_text(encoding="utf-8").splitlines()
                       if line.strip()]
        cp_event = next(e for e in live_events if e.get("type") == "update_checkpoint")
        expected_review_closure = rc.units_review_closure(facts)
        self.assertEqual("u2", cp_event.get("round"))
        self.assertEqual(expected_review_closure, cp_event.get("closure"))
        self.assertEqual("completed_with_prior_review", cp_event["closure"]["cu1"]["spec"]["mode"])
        self.assertFalse(cp_event["closure"]["cu1"]["spec"]["report_adopted"])

        state_saved = json.loads((out_dir / "state.json").read_text(encoding="utf-8"))
        spec_res = state_saved["phase_results"]["spec@cu1"]
        self.assertEqual("completed_with_prior_review", spec_res["review"]["mode"])
        self.assertFalse(spec_res["review"]["report_adopted"])
        self.assertEqual("open", spec_res["closure_status"])
        self.assertNotEqual(cp_event["closure"], state_saved.get("closure"))


class ReportAdoptedMeansTheCurrentReportPassedAndWasTakenIn(unittest.TestCase):
    """`report_adopted` 只在当前报告确实被采纳且通过时为 true。

    判据同 phases/update.md「与闭环、修正入口的关系」第 4 步：summary 闭环、PASS、零阻断；
    报告在盘，终态块的 subject 是当前 subject、PASS、零阻断；没有兜底闭环、没挂未重审信号。
    终态块按 framework `parseResultBlock` 的协议读：恰好一个完整块，块外文字不算，字段值合法。
    """

    SUBJECT = "5a036a42e5bf1aafcb49d8e64a8f2e33e93200bc96d1dda1abb2a999c5bb8a8d"
    OTHER = "208a977e110f80d2be405b8298bf9f07c46b36b4acb98d7d13cbee3870b32d36"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.reports = self.tmp / "doc" / "features" / "AR1" / "plan" / "reports"
        self.reports.mkdir(parents=True)
        patcher = unittest.mock.patch.multiple(rc, REPO_ROOT=self.tmp, FEATURES_DIR="doc/features")
        patcher.start()
        self.addCleanup(patcher.stop)

    def summary(self, **overrides) -> None:
        rel = f"doc/features/AR1/plan/reports/verifier.report.{self.SUBJECT}.md"
        body = {"verdict": "PASS", "blocker_count": 0, "closure_status": "closed",
                "readiness_signals": [], "verifier_subject_id": self.SUBJECT, "verifier_report": rel}
        body.update(overrides)
        (self.reports / "summary.json").write_text(json.dumps(body), encoding="utf-8")

    @staticmethod
    def block(subject: str, verdict: str = "PASS", blockers: str = "0", close: bool = True) -> str:
        return ("<!-- maison-verifier-result:v1 -->\n"
                f"verifier_subject_id: {subject}\nverdict: {verdict}\nblocker_count: {blockers}\n"
                + ("<!-- /maison-verifier-result:v1 -->\n" if close else ""))

    def report(self, text: str) -> None:
        (self.reports / f"verifier.report.{self.SUBJECT}.md").write_text(
            "审查正文\n\n" + text, encoding="utf-8")

    def review(self) -> dict:
        return rc.review_closure(self.tmp / "doc" / "features" / "AR1")["plan"]

    def test_the_current_passing_report_taken_in_counts(self) -> None:
        self.summary()
        self.report(self.block(self.SUBJECT))
        self.assertTrue(self.review()["report_adopted"])

    def test_missing_mismatched_open_failing_or_prior_review_not_adopted(self) -> None:
        """盘上无报告、subject 不符、阶段未闭环、终态块判 FAIL 或仅凭先审收口均不算已采纳。"""
        self.summary()
        self.assertFalse(self.review()["report_adopted"])
        self.assertEqual({"present": False}, self.review()["report"])

        self.report(self.block(self.OTHER))
        self.assertFalse(self.review()["report_adopted"])

        self.report(self.block(self.SUBJECT, "FAIL", "2"))
        self.assertFalse(self.review()["report_adopted"])

        self.summary(verifier_closure={"mode": "completed_with_prior_review"},
                     readiness_signals=[{"id": "semantic_not_reverified"}])
        self.report(self.block(self.SUBJECT))
        self.assertFalse(self.review()["report_adopted"])

        self.reports.joinpath(f"verifier.report.{self.SUBJECT}.md").unlink()
        self.summary(closure_status="open", verdict="FAIL", report_validity="UNVERIFIED")
        self.assertFalse(self.review()["report_adopted"])





class StoryGatesTellNotRunFromFailed(unittest.TestCase):
    """收尾的需求交付门（`story-build check --deliver`）：「检查没跑成」与「内容不通过」分开记，同一份输入只跑一次。

    T2 两个 Case 收工之后 node 起不来（0xC0000142、日志为空），被记成 gate_failed；
    事后在同一工作区重跑，检查通过。那是机器的账，不是被测产物的。
    """

    PASS = ("[story-build check] 通过：10 章\n", "", 0)
    CONTENT_FAIL = ("", "[story-build check] 2 处未通过\n", 1)
    PREFLIGHT_FAIL = ("", "[story-build] AR/story-src/ 台账缺 1 件：decisions.json（由 skeleton 产出）\n", 1)
    NOT_STARTED = ("", "", 3221225794)

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        entry = self.tmp / "doc" / "extensions" / "devops" / "base" / "skills" / "story" / "scripts" / "core" / "story-cli.mjs"
        entry.parent.mkdir(parents=True)
        entry.write_text("// 替身\n", encoding="utf-8")
        self.feature = self.tmp / "doc" / "features" / "AR1"
        (self.feature / "AR" / "story-src").mkdir(parents=True)
        (self.feature / "AR" / "story.md").write_text("# story\n", encoding="utf-8")
        self.out = self.tmp / "run"
        self.out.mkdir()
        patcher = unittest.mock.patch.multiple(rc, REPO_ROOT=self.tmp, FEATURES_DIR="doc/features")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls = 0
        self.build = self.PASS

    def fake_gate(self, command, *, cwd, log_path, shell=False):
        self.calls += 1
        self.assertIn("--deliver", command, "需求交付门要以只读交付检查运行")
        out, err, code = self.build
        log_path.write_text(out + err, encoding="utf-8")
        return (subprocess.CompletedProcess(command, code, out, err),
                {"command": command, "returncode": code})

    def run_gates(self, feed=None) -> dict:
        with unittest.mock.patch.object(rc, "_run_logged_gate", self.fake_gate):
            return rc._run_story_gates("AR1", self.out, feed)

    def test_the_verdict_follows_the_output_protocol(self) -> None:
        cases = {self.PASS: "pass", self.CONTENT_FAIL: "fail", self.PREFLIGHT_FAIL: "fail",
                 self.NOT_STARTED: None, ("", "", 1): None, ("随便什么\n", "", 0): None}
        for (out, err, code), want in cases.items():
            with self.subTest(code=code, out=out, err=err):
                self.assertEqual(want, rc._story_build_verdict(
                    subprocess.CompletedProcess([], code, out, err)))
        self.assertIsNone(rc._story_build_verdict(None), "启动异常也是没跑成")

    def test_a_check_that_did_not_run_is_absent_then_reruns_on_recovery(self) -> None:
        """没跑成不写进 gates（记 diag not_run 且不缓存），恢复后下一次调用重查并写入结果。"""
        self.build = self.NOT_STARTED
        gates = self.run_gates()
        self.assertNotIn("story_build_check", gates)
        diag = json.loads((self.out / "gate_diagnostics.json").read_text(encoding="utf-8"))
        self.assertEqual("not_run", diag["story_build_check"]["status"])
        self.assertIn("story_build_check",
                      set(rc.expected_gate_names("story", {"units": [], "responsible_phases": []})) - set(gates),
                      "缺席没有落到装置的账上")
        self.build = self.PASS
        gates2 = self.run_gates()
        self.assertEqual(2, self.calls, "输入没变，但上次没跑成，这次该重查")
        self.assertEqual("pass", gates2["story_build_check"])

    def test_any_input_change_reruns(self) -> None:
        """输入不变只检查一次；正文、侧车、检查器实现、蓝图与工程配置任一变化都重跑。"""
        first = self.run_gates()
        self.assertEqual(1, self.calls)
        self.assertEqual(first, self.run_gates(), "输入未变却重复起检查或缓存结果不同")
        self.assertEqual(1, self.calls, "输入一字未变，却又起了检查进程")
        (self.feature / "blueprint").mkdir(parents=True, exist_ok=True)
        changes = [
            ("doc/features/AR1/AR/story.md", None),
            ("doc/features/AR1/AR/story-src/story-template.md", None),
            ("doc/extensions/devops/base/skills/story/scripts/core/story-build.mjs", None),
            ("doc/features/AR1/blueprint/component-blueprint.yaml", None),
            ("framework.config.json", json.dumps({"paths": {"extension_dir": "tools/other-ext"}})),
        ]
        for rel, new_text in changes:
            with self.subTest(rel=rel):
                self.run_gates()
                before = self.calls
                target = self.tmp / rel
                body = new_text if new_text is not None else (
                    (target.read_text(encoding="utf-8") if target.exists() else "") + "改了一行\n"
                )
                target.write_text(body, encoding="utf-8")
                self.run_gates()
                self.assertEqual(before + 1, self.calls, f"{rel} 变了却复用了旧结果")

    def test_configured_story_build_exists_in_demo(self) -> None:
        """test/config/test.yaml 登记的 gates.story_build 必须指向当前被测来源的 2.0 脚本路径（离线核 extensions/，正式候选核 demo/）。"""
        import os  # noqa: PLC0415
        rel = str(rc.CFG.get("gates", {}).get("story_build") or "")
        self.assertTrue(rel.startswith("doc/extensions/devops/base/"), f"gates.story_build 仍指向旧路径：{rel}")
        repo_root = Path(__file__).resolve().parents[2]
        dev_rel = rel.removeprefix("doc/extensions/")
        self.assertTrue((repo_root / "extensions" / dev_rel).is_file(), f"extensions 中不存在 gates.story_build：{dev_rel}")
        if os.environ.get("STORY_VERIFY_CANDIDATE") == "1":
            self.assertTrue((repo_root / "demo" / rel).is_file(), f"demo 中不存在 gates.story_build：{rel}")







class TheInitialQuestionIsAnsweredInsideTheInitialSegment(unittest.TestCase):
    """第一检查点上模型那一问（如归档送审）按回话答，仍在第一段：被授权的动作做完再停、再固定快照；
    已固定的旧快照不当终稿；第二检查点只收工；第一段回流后不再在第一段里继续。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / "run"
        self.out.mkdir()

    def reply(self, kind: str, **state_extra) -> dict:
        state = {"status": "awaiting_reply", "awaiting_kind": kind, "lease_expires_epoch": 0, "pid": os.getpid(),
                 "run_id": "r1", "awaiting_turn": 3, **state_extra}
        with unittest.mock.patch.object(rc, "_load_case", return_value=(None, self.out, "AR1")), \
                unittest.mock.patch.object(rc, "reconcile_worker_state", return_value=state), \
                unittest.mock.patch.object(rc, "deliver_supplements", return_value=[]), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as said:
            code = rc.cmd_reply("case", "1 归档送审", run_id="r1", turn="3")
        return {"code": code, **json.loads(said.getvalue())}

    def test_a_reply_that_cannot_be_queued_keeps_the_snapshot(self) -> None:
        """回话写不进队列：第一段快照与它的报告、依赖原样留在原位，状态与「没答过」一致。"""
        for suffix in ("", ".reports", ".dependencies"):
            (self.out / "checkpoints" / f"initial{suffix}").mkdir(parents=True)
        (self.out / rc.REPLY_FILE).mkdir()  # 回话文件位置被目录占着，写入必然失败
        got = self.reply("initial_checkpoint")
        self.assertEqual(1, got["code"], got)
        for suffix in ("", ".reports", ".dependencies"):
            self.assertTrue((self.out / "checkpoints" / f"initial{suffix}").is_dir(), f"写失败后 initial{suffix} 没回到原位")
        self.assertFalse(list((self.out / "checkpoints").glob("initial.superseded-*")), "失败留下了改名的快照")

    def test_the_snapshot_its_reports_and_dependencies_are_superseded_together(self) -> None:
        """补答之后旧的一组整体换成同一个 superseded 名：新的 initial 不会撞上旧报告或旧依赖。"""
        for suffix in ("", ".reports", ".dependencies"):
            (self.out / "checkpoints" / f"initial{suffix}").mkdir(parents=True)
        got = self.reply("initial_checkpoint")
        self.assertEqual(0, got["code"], got)
        moved = Path(got["superseded_checkpoint"])
        for suffix in ("", ".reports", ".dependencies"):
            self.assertFalse((self.out / "checkpoints" / f"initial{suffix}").exists(), f"initial{suffix} 还在原位")
            self.assertTrue(moved.with_name(moved.name + suffix).is_dir(), f"initial{suffix} 没跟着换名")

    def test_the_superseded_record_still_reads_its_own_version(self) -> None:
        """固定初段 H1 → 补答 → 重新固定 H2：suite 里作废的那条记录指向 H1 现在的位置，摘要与清单对得上；新记录指向 H2。
        生产者是真实的 `cmd_reply`，消费者是真实的 `command_reply` / `command_checkpoint` 与 `save_suite`，只替换起子进程那一层。"""
        points = self.out / "checkpoints"

        def fix(version: str) -> dict:
            (points / "initial").mkdir(parents=True)
            (points / "initial" / "story.md").write_text(version, encoding="utf-8")
            (points / "initial.dependencies").mkdir()
            manifest = points / "initial.dependencies" / "manifest.json"
            manifest.write_text(json.dumps({"version": version}), encoding="utf-8")
            return {"path": str(points / "initial"), "digest": f"tree-{version}", "session": None,
                    "dependencies_path": str(points / "initial.dependencies"),
                    "dependencies_manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
                    "dependencies_status": "complete"}

        def invoke(case_id, command, *args, suite=None):
            if command == "checkpoint":
                return 0, fixed, "", ""
            got = self.reply("initial_checkpoint")
            return got.pop("code"), got, "", ""

        record = {"case": "c", "feature": "AR1", "status": rmc.WAITING_STATUS, "run_id": "r1",
                  "last_awaiting": {"turn": 3, "kind": "initial_checkpoint", "prompt": "归档送审还是进入 plan？"}}
        suite = {"bundle_root": self._tmp.name, "case_states": {"c": record}, "events": []}
        bundle = Path(self._tmp.name)
        with unittest.mock.patch.object(rmc, "load_suite", side_effect=lambda _id: (bundle, suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "invoke_case", invoke), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value=None), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            fixed = fix("H1")
            self.assertEqual(0, rmc.command_checkpoint("s", "c", "initial"))
            self.assertEqual(0, rmc.command_reply("s", "c", "1 归档送审", run_id="r1", turn="3"))
            fixed = fix("H2")
            self.assertEqual(0, rmc.command_checkpoint("s", "c", "initial"))
        saved = json.loads((bundle / "suite.json").read_text(encoding="utf-8"))["case_states"]["c"]
        [old] = saved["superseded_checkpoints"]
        new = saved["checkpoints"]["initial"]

        def reads(entry: dict) -> tuple[str, bool]:
            manifest = Path(entry["dependencies"]["path"]) / "manifest.json"
            return ((Path(entry["path"]) / "story.md").read_text(encoding="utf-8"),
                    hashlib.sha256(manifest.read_bytes()).hexdigest() == entry["dependencies"]["manifest_sha256"])
        self.assertEqual(("H1", True), reads(old), old)
        self.assertEqual("tree-H1", old["digest"])
        self.assertEqual(("H2", True), reads(new), new)



    def test_a_reply_at_the_first_checkpoint_continues_the_first_segment(self) -> None:
        (self.out / "checkpoints" / "initial").mkdir(parents=True)
        got = self.reply("initial_checkpoint")
        self.assertEqual(0, got["code"], got)
        self.assertFalse((self.out / "checkpoints" / "initial").exists(), "答复前的快照仍当第一段终稿")
        self.assertTrue(Path(got["superseded_checkpoint"]).is_dir(), "旧快照没留作证据")
        feed = unittest.mock.Mock()
        runlog = unittest.mock.Mock()
        resumed = rc.wait_for_resume(self.out, feed, runlog, {}, turn=3, pending="归档送审还是进入 plan？")
        self.assertEqual({"reply": "1 归档送审"}, resumed, "回话没有交回第一段")

    def test_update_checkpoint_or_promoted_initial_rejects_reply(self) -> None:
        """第二检查点只收工；已 promoted 的第一段拒绝继续回话。"""
        got = self.reply("update_checkpoint")
        self.assertEqual(1, got["code"])
        self.assertIn("conclude", got["error"])

        record = {"case": "c", "status": rmc.WAITING_STATUS, "promotions": {"initial": {"status": "promoted"}}}
        suite = {"case_states": {"c": record}}
        with unittest.mock.patch.object(rmc, "load_suite", return_value=(Path(self._tmp.name), suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "invoke_case") as invoke, \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(1, rmc.command_reply("s", "c", "1"))
        invoke.assert_not_called()


class S07ReviewBundleAndLongPathTests(unittest.TestCase):
    """2.0.9 S07：Windows >260 字符四域长路径采集与晋升复读、枚举不可读入缺件、采集失败禁回退 live、0 子件与非 DSH。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="s07-cp-")
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(lambda: shutil.rmtree(rc._long(self.root), ignore_errors=True))

    @staticmethod
    def _write_v4_zstd(dest: Path, rows: list[dict]) -> None:
        import zstandard as _zstd  # noqa: PLC0415
        ld = rc._long(dest)
        ld.parent.mkdir(parents=True, exist_ok=True)
        payload = ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode("utf-8")
        ld.write_bytes(_zstd.ZstdCompressor().compress(payload))

    def _deep_prefix(self, base: Path, min_len: int = 265) -> Path:
        cur = base
        idx = 0
        while len(str(cur.resolve())) < min_len:
            idx += 1
            cur = cur / f"nested_long_dir_{idx:02d}_padding_segment"
        rc._long(cur).mkdir(parents=True, exist_ok=True)
        return cur

    def test_s07_long_paths_four_domains_unreadable_and_promote_readback(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import contextlib  # noqa: PLC0415

        ws = self.root / "ws"
        feat = "AR-S07"
        (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
        (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR-S07\n", encoding="utf-8")
        (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
            json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
        # CU 外置目录配 >260 字符深层文件
        cu_rel = "doc/features/bp/cu-s07"
        cu_file = self._deep_prefix(ws / cu_rel) / "deep_cu_report.md"
        rc._long(cu_file).write_text("cu-deep-body\n", encoding="utf-8")
        self.assertGreater(len(str(cu_file)), 260)

        # suite + run_dir，并在 prompts、system-snapshot、native-sessions 三处均造 >260 字符真实文件
        suite_dir = self.root / "suite-s07"
        run_dir = suite_dir / "cases/auto/run-s07"
        run_dir.mkdir(parents=True)
        (run_dir / "events.jsonl").write_text('{"seq":1,"type":"text","content":"ok"}\n', encoding="utf-8")
        (run_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
        (run_dir / "runlog.md").write_text("# log\n", encoding="utf-8")
        (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
        (run_dir / "cli-runtime/cr-1/events.jsonl").write_text('{"type":"text"}\n', encoding="utf-8")
        (run_dir / "cli-runtime/cr-1/run.json").write_text(
            json.dumps({"cli": "dsh", "session_id": "sess-p1"}), encoding="utf-8")
        prompt_deep = self._deep_prefix(run_dir / "prompts") / "prompt-deep.txt"
        rc._long(prompt_deep).write_text("deep-prompt\n", encoding="utf-8")
        self.assertGreater(len(str(prompt_deep)), 260)

        sys_dir = self.root / "sys-s07"
        sys_deep = self._deep_prefix(sys_dir) / "req-deep.json"
        rc._long(sys_deep).write_text('{"id":"AR-S07"}\n', encoding="utf-8")
        self.assertGreater(len(str(sys_deep)), 260)

        dsh_home = self.root / "dsh-home"
        p_sess = dsh_home / "sessions/p/sess-p1/session.v4.jsonl.zstd"
        c_sess = dsh_home / "sessions/p/sess-c1/session.v4.jsonl.zstd"
        # 用长 suite 根路径测试 native-sessions/<父>/children/<子>/ 过 260 字符仍完整入包与校验
        self._write_v4_zstd(p_sess, [
            {"type": "session", "version": 4, "id": "sess-p1", "cwd": str(ws)},
            {"type": "subagent/catalog", "time": 1, "data": {"childId": "sess-c1", "label": "sub"}},
        ])
        self._write_v4_zstd(c_sess, [
            {"type": "session", "version": 4, "id": "sess-c1", "parentSession": "sess-p1", "cwd": str(ws)},
        ])

        state = {
            "case": "auto", "run_id": "run-s07", "cli": "dsh", "cli_run_id": "cr-1", "cli_session_id": "sess-p1",
            "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "initial_checkpoint",
            "checkpoint_stage": "initial", "workspace": str(ws), "requirement_system_dir": str(sys_dir),
            "lease_expires_epoch": 9999999999,
            "closure": {"target_closed": True, "units": [{"change_unit_id": "cu-s07", "feature_path": cu_rel}]},
        }
        (run_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        suite = {
            "suite_id": "suite-s07", "bundle_root": str(suite_dir), "events": [],
            "case_states": {
                "auto": {"case": "auto", "feature": feat, "workspace": str(ws), "run_id": "run-s07",
                         "out_dir": str(run_dir), "status": "awaiting_reply"},
            },
        }
        rmc.write_json(suite_dir / "suite.json", suite)

        # 构造一个使子会话目的路径 >260 字符的超长 suite 根（而 run_dir/state.json 本身 <260）
        deep_bundle_parent = self._deep_prefix(self.root / "long-suite-out", min_len=165)
        deep_run = deep_bundle_parent / "cases/auto/run-s07"
        shutil.copytree(rc._long(run_dir), rc._long(deep_run))
        (deep_run / "state.json").write_text(json.dumps(state), encoding="utf-8")
        deep_suite = {
            "suite_id": "suite-deep", "bundle_root": str(deep_bundle_parent), "events": [],
            "case_states": {
                "auto": {"case": "auto", "feature": feat, "workspace": str(ws), "run_id": "run-s07",
                         "out_dir": str(deep_run), "status": "awaiting_reply"},
            },
        }
        rmc.write_json(deep_bundle_parent / "suite.json", deep_suite)
        deep_child_target = deep_run / "checkpoints/initial.review/native-sessions/sess-p1/children/sess-c1/session.v4.jsonl.zstd"
        self.assertGreater(len(str(deep_child_target)), 260)

        def invoke_cp(cid: str, action: str, *extra: str, suite=None):
            def _opt(flag: str) -> str | None:
                return extra[extra.index(flag) + 1] if flag in extra else None
            ns_arg = _opt("--native-sessions-dir")
            exp_run = _opt("--expected-run-id")
            exp_turn = _opt("--expected-turn")
            exp_kind = _opt("--expected-awaiting-kind")
            buf = io.StringIO()
            with unittest.mock.patch.object(rc, "REPO_ROOT", ws), \
                    unittest.mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, deep_run, feat)), \
                    unittest.mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    contextlib.redirect_stdout(buf):
                code = rc.cmd_checkpoint(cid, "initial", native_sessions_dir=ns_arg,
                                         expected_run_id=exp_run, expected_turn=exp_turn,
                                         expected_awaiting_kind=exp_kind)
            return code, json.loads(buf.getvalue()), buf.getvalue(), ""

        promo_dst = self.root / "promoted"
        with unittest.mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home), "STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}), \
                unittest.mock.patch.object(rmc, "load_suite", return_value=(deep_bundle_parent, deep_suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", promo_dst), \
                unittest.mock.patch.object(rmc, "run_pointer_state", return_value={"run_dir": str(deep_run), **state}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=invoke_cp), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}):
            with unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(0, rmc.command_checkpoint("suite-deep", "auto", "initial"))
                # promote_checkpoint 经 verify_checkpoint_bundle 复读 >260 字符已签包全部文件
                self.assertEqual(0, rmc.command_promote_checkpoint("suite-deep", "auto", "initial"))

        rev_dir = deep_run / "checkpoints/initial.review"
        man = json.loads(rc._long(rev_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([], man["missing_items"], man["missing_items"])
        keys = set(man["files"].keys())
        self.assertTrue(any(k.startswith("prompts/") and k.endswith("prompt-deep.txt") for k in keys))
        self.assertTrue(any(k.startswith("cu-evidence/cu-s07/") and k.endswith("deep_cu_report.md") for k in keys))
        self.assertTrue(any(k.startswith("system-snapshot/") and k.endswith("req-deep.json") for k in keys))
        self.assertIn("native-sessions/sess-p1/children/sess-c1/session.v4.jsonl.zstd", keys)
        # 签发后原地改坏 >260 字符已签文件 -> verify_checkpoint_bundle 拒绝
        rc._long(deep_child_target).write_bytes(b"corrupted")
        chk = rc.verify_checkpoint_bundle(deep_run / "checkpoints", "initial", suite_record=deep_suite["case_states"]["auto"], require_suite_registration=True)
        self.assertFalse(chk["ok"])
        self.assertTrue(any("漂移" in e for e in chk["errors"]), chk["errors"])

        # 可枚举但不可读的文件 -> 写入 missing_items 拒签，同时保留可读文件
        unreadable_dir = self.root / "unreadable-test"
        (unreadable_dir / "a.txt").parent.mkdir(parents=True)
        (unreadable_dir / "a.txt").write_text("ok", encoding="utf-8")
        (unreadable_dir / "b.txt").write_text("secret", encoding="utf-8")
        miss: list[dict[str, str]] = []
        orig_rb = Path.read_bytes
        def _deny_b(self_p: Path) -> bytes:
            if self_p.name == "b.txt":
                raise PermissionError("denied")
            return orig_rb(self_p)
        with unittest.mock.patch.object(Path, "read_bytes", _deny_b):
            got_bytes = rc._collect_dir_bytes(unreadable_dir, "prompts", missing_items=miss, kind="prompts")
        self.assertIn("prompts/a.txt", got_bytes)
        self.assertNotIn("prompts/b.txt", got_bytes)
        self.assertEqual(1, len(miss))
        self.assertEqual(("prompts", "prompts/b.txt"), (miss[0]["kind"], miss[0]["path"]))

    def test_s07_capture_failure_forbids_stale_live_fallback_and_handles_zero_child_and_non_dsh(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import contextlib  # noqa: PLC0415

        ws = self.root / "ws2"
        feat = "AR-LIVE"
        (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
        (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR\n", encoding="utf-8")
        (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
            json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
        sys_dir = self.root / "sys2"
        sys_dir.mkdir()
        (sys_dir / "AR.json").write_text("{}", encoding="utf-8")

        suite_dir = self.root / "suite-s07-b"
        run_dir = suite_dir / "cases/c1/run-1"
        run_dir.mkdir(parents=True)
        for name, txt in (("events.jsonl", '{"seq":1,"type":"text"}\n'), ("live.jsonl", "{}\n"), ("runlog.md", "#\n")):
            (run_dir / name).write_text(txt, encoding="utf-8")
        (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
        (run_dir / "cli-runtime/cr-1/events.jsonl").write_text("{}\n", encoding="utf-8")
        (run_dir / "cli-runtime/cr-1/run.json").write_text(json.dumps({"cli": "dsh", "session_id": "sess-live"}), encoding="utf-8")
        # 故意留一份旧窗 live native-sessions，但当次 capture 失败：绝不得回 fallback 到旧 live 目录
        stale_v4 = run_dir / "native-sessions/sess-live/session.v4.jsonl.zstd"
        self._write_v4_zstd(stale_v4, [{"type": "session", "version": 4, "id": "sess-live", "cwd": str(ws)}])
        (run_dir / "native-sessions/manifest.json").write_text(
            json.dumps({"status": "captured", "sessions": [{"session_id": "sess-live", "copy_rel": "sess-live/session.v4.jsonl.zstd",
                                                            "sha256": hashlib.sha256(stale_v4.read_bytes()).hexdigest(), "children": []}]}),
            encoding="utf-8")
        state = {"case": "c1", "run_id": "run-1", "cli": "dsh", "cli_run_id": "cr-1", "cli_session_id": "sess-live",
                 "status": "awaiting_reply", "awaiting_turn": 1, "lease_expires_epoch": 9999999999,
                 "workspace": str(ws), "requirement_system_dir": str(sys_dir)}
        (run_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        suite = {"suite_id": "suite-s07-b", "bundle_root": str(suite_dir), "events": [],
                 "case_states": {"c1": {"case": "c1", "feature": feat, "workspace": str(ws), "run_id": "run-1",
                                        "out_dir": str(run_dir), "status": "awaiting_reply"}}}
        rmc.write_json(suite_dir / "suite.json", suite)

        def invoke_cp(cid: str, action: str, *extra: str, suite=None):
            def _opt(flag: str) -> str | None:
                return extra[extra.index(flag) + 1] if flag in extra else None
            buf = io.StringIO()
            with unittest.mock.patch.object(rc, "REPO_ROOT", ws), \
                    unittest.mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, run_dir, feat)), \
                    unittest.mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    contextlib.redirect_stdout(buf):
                code = rc.cmd_checkpoint(
                    cid, "initial",
                    native_sessions_dir=_opt("--native-sessions-dir"),
                    expected_run_id=_opt("--expected-run-id"),
                    expected_turn=_opt("--expected-turn"),
                    expected_awaiting_kind=_opt("--expected-awaiting-kind"),
                )
            return code, json.loads(buf.getvalue()), buf.getvalue(), ""

        with unittest.mock.patch.dict(os.environ, {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}), \
                unittest.mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", return_value={"run_dir": str(run_dir), **state}), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", side_effect=RuntimeError("capture exploded")), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=invoke_cp), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, rmc.command_checkpoint("suite-s07-b", "c1", "initial"))

        man_fail = json.loads((run_dir / "checkpoints/initial.review/manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(any(m["kind"] == "native_capture_manifest_error" for m in man_fail["missing_items"]), man_fail["missing_items"])
        self.assertNotIn("native-sessions/sess-live/session.v4.jsonl.zstd", man_fail["files"])
        with unittest.mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r):
            with self.assertRaises(SystemExit):
                rmc.command_promote_checkpoint("suite-s07-b", "c1", "initial")

        # 0 子件合法 + 非 DSH 无 native-sessions 合法
        shutil.rmtree(run_dir / "checkpoints")
        rev0 = rc._freeze_review_bundle(run_dir, state, "c1", "initial", feature=feat,
                                        tree_digest="t0", dependencies_manifest_sha256="d0")
        self.assertTrue(rev0["ok"], rev0)
        self.assertEqual([], rev0["missing_items"])
        oc_dir = self.root / "run-oc"
        oc_dir.mkdir()
        for name, txt in (("events.jsonl", "{}\n"), ("live.jsonl", "{}\n"), ("runlog.md", "#\n"),
                          ("state.json", json.dumps({"cli": "opencode", "requirement_system_dir": str(sys_dir)}))):
            (oc_dir / name).write_text(txt, encoding="utf-8")
        rev_oc = rc._freeze_review_bundle(oc_dir, {"cli": "opencode", "requirement_system_dir": str(sys_dir)},
                                         "oc", "initial", feature=feat, tree_digest="t1", dependencies_manifest_sha256="d1")
        self.assertTrue(rev_oc["ok"], rev_oc)
        self.assertEqual([], rev_oc["missing_items"])

    def test_s16_window_shift_during_capture_or_staging_rejects_and_preserves_prior_bundle(self) -> None:
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import contextlib  # noqa: PLC0415

        ws = self.root / "ws-win"
        feat = "AR-WIN"
        (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
        (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR-WIN\n", encoding="utf-8")
        (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
            json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
        sys_dir = self.root / "sys-win"
        sys_dir.mkdir()
        (sys_dir / "req.json").write_text("{}", encoding="utf-8")

        suite_dir = self.root / "suite-win"
        run_dir = suite_dir / "cases/c1/run-win"
        run_dir.mkdir(parents=True)
        (run_dir / "events.jsonl").write_text('{"seq":1,"type":"text"}\n', encoding="utf-8")
        (run_dir / "live.jsonl").write_text("{}\n", encoding="utf-8")
        (run_dir / "runlog.md").write_text("#\n", encoding="utf-8")
        (run_dir / "cli-runtime/cr-1").mkdir(parents=True)
        (run_dir / "cli-runtime/cr-1/events.jsonl").write_text("{}\n", encoding="utf-8")
        (run_dir / "cli-runtime/cr-1/run.json").write_text(
            json.dumps({"cli": "opencode", "session_id": "sess-oc"}), encoding="utf-8")
        (run_dir / "cli-runtime/cr-1/request.json").write_text(
            json.dumps({"cli": "opencode", "prompt": "/story init AR-WIN", "session_id": None}), encoding="utf-8")

        state = {
            "case": "c1", "run_id": "run-win", "cli": "opencode", "cli_run_id": "cr-1", "cli_session_id": "sess-oc",
            "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "initial_checkpoint",
            "checkpoint_stage": "initial", "workspace": str(ws), "requirement_system_dir": str(sys_dir),
            "lease_expires_epoch": 9999999999,
        }
        (run_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        suite = {
            "suite_id": "suite-win", "bundle_root": str(suite_dir), "events": [],
            "case_states": {"c1": {"case": "c1", "feature": feat, "workspace": str(ws), "run_id": "run-win",
                                   "out_dir": str(run_dir), "status": "awaiting_reply",
                                   "last_awaiting": {"turn": 1, "kind": "initial_checkpoint"}}},
        }
        rmc.write_json(suite_dir / "suite.json", suite)

        def invoke_cp(cid: str, action: str, *extra: str, suite=None):
            def _opt(flag: str) -> str | None:
                return extra[extra.index(flag) + 1] if flag in extra else None
            buf = io.StringIO()
            with unittest.mock.patch.object(rc, "REPO_ROOT", ws), \
                    unittest.mock.patch.object(rc, "_load_case", return_value=({"feature": feat}, run_dir, feat)), \
                    unittest.mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    contextlib.redirect_stdout(buf):
                code = rc.cmd_checkpoint(
                    cid, "initial",
                    native_sessions_dir=_opt("--native-sessions-dir"),
                    expected_run_id=_opt("--expected-run-id"),
                    expected_turn=_opt("--expected-turn"),
                    expected_awaiting_kind=_opt("--expected-awaiting-kind"),
                )
            return code, json.loads(buf.getvalue()), buf.getvalue(), ""

        # 1) 正常同窗签发成功，并保全 cli-runtime/*/request.json；同窗重入可复用
        with unittest.mock.patch.dict(os.environ, {"STORY_REQUIREMENT_SYSTEM_DIR": str(sys_dir)}), \
                unittest.mock.patch.object(rmc, "load_suite", return_value=(suite_dir, suite)), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", return_value={"run_dir": str(run_dir), **state}), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=invoke_cp), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, rmc.command_checkpoint("suite-win", "c1", "initial"))
            rev_manifest_path = run_dir / "checkpoints/initial.review/manifest.json"
            orig_manifest_bytes = rev_manifest_path.read_bytes()
            orig_man = json.loads(orig_manifest_bytes.decode("utf-8"))
            self.assertIn("cli-runtime/cr-1/request.json", orig_man["files"])
            # 同窗再入：不覆盖、返回 0
            self.assertEqual(0, rmc.command_checkpoint("suite-win", "c1", "initial"))
            self.assertEqual(orig_manifest_bytes, rev_manifest_path.read_bytes())

            # 2) 采集期间等待回合从 turn=1 漂移到 turn=2 -> 公开多案入口拒签并保留先前合格包
            def shift_during_capture(_suite, _rec, dest_root=None):
                shifted = {**state, "awaiting_turn": 2}
                (run_dir / "state.json").write_text(json.dumps(shifted), encoding="utf-8")
                return {"status": "skipped"}

            with unittest.mock.patch.object(rmc, "capture_native_sessions", side_effect=shift_during_capture):
                rc_code = rmc.command_checkpoint("suite-win", "c1", "initial")
            self.assertEqual(1, rc_code)
            self.assertEqual(orig_manifest_bytes, rev_manifest_path.read_bytes())

        # 3) _freeze_review_bundle 在 os.replace 前发生换窗 -> 拒签且清掉 .building，保留先前合格包
        (run_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        dest_dir = run_dir / "checkpoints/update.review"
        orig_replace = os.replace
        def shift_before_replace(src_p: str, dst_p: str) -> None:
            raise AssertionError("换窗后不应执行 os.replace")
        calls = {"n": 0}
        orig_win_check = rc._check_checkpoint_window
        def _win_shift_on_second(od: Path, **kw):
            calls["n"] += 1
            if calls["n"] >= 2:
                (run_dir / "state.json").write_text(json.dumps({**state, "awaiting_turn": 9}), encoding="utf-8")
            return orig_win_check(od, **kw)
        with unittest.mock.patch.object(rc, "REPO_ROOT", ws), \
                unittest.mock.patch.object(rc, "_check_checkpoint_window", side_effect=_win_shift_on_second), \
                unittest.mock.patch("os.replace", side_effect=shift_before_replace):
            res_shift = rc._freeze_review_bundle(
                run_dir, state, "c1", "update", feature=feat, tree_digest="t2",
                dependencies_manifest_sha256="d2", expected_window=("run-win", 1, "initial_checkpoint"),
            )
        self.assertFalse(res_shift["ok"])
        self.assertIn("变更", res_shift["error"])
        self.assertFalse(dest_dir.exists())
        self.assertFalse((run_dir / "checkpoints/update.review.building").exists())
        self.assertEqual(orig_manifest_bytes, rev_manifest_path.read_bytes())


class S08SuiteSharedSetup:
    """S08/S19 共用的多案 suite 建场与运行补丁（不含 test_*，各测试类独立继承）。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="s08-mc-")
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _setup_suite(self, suite_id: str, *, run_id: str = "run-a-01") -> dict:
        ws = self.root / f"ws-{suite_id}"
        feat = "AR-S08"
        (ws / f"doc/features/{feat}/AR/story-src").mkdir(parents=True)
        (ws / f"doc/features/{feat}/AR/story.md").write_text("# AR-S08 初段\n", encoding="utf-8")
        (ws / f"doc/features/{feat}/AR/story-src/source-index.json").write_text(
            json.dumps({"schema_version": "1.0", "sources": []}), encoding="utf-8")
        sys_dir = self.root / f"sys-{suite_id}"
        sys_dir.mkdir()
        (sys_dir / f"{feat}.json").write_text("{}", encoding="utf-8")

        suite_dir = self.root / "suites" / suite_id
        run_dir = suite_dir / "cases" / "case-a" / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "events.jsonl").write_text(
            json.dumps({"seq": 1, "type": "text", "timestamp": "2026-12-06T01:00:00Z", "content": "init"}) + "\n",
            encoding="utf-8",
        )
        (run_dir / "live.jsonl").write_text('{"event":"run_start"}\n', encoding="utf-8")
        (run_dir / "runlog.md").write_text("# runlog\n", encoding="utf-8")
        (run_dir / "native-sessions").mkdir()
        (run_dir / "native-sessions/manifest.json").write_text(json.dumps({"sessions": []}), encoding="utf-8")

        state_doc = {
            "case": "case-a", "run_id": run_id, "feature": feat, "cli": "opencode", "cli_session_id": "ses-a-init",
            "status": "awaiting_reply", "awaiting_turn": 1, "awaiting_kind": "initial_checkpoint",
            "checkpoint_stage": "initial", "after_initial": "update", "requested_end_at": "story",
            "workspace": str(ws), "requirement_system_dir": str(sys_dir), "lease_expires_epoch": 9999999999,
        }
        (run_dir / "state.json").write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        (run_dir / "run.json").write_text(json.dumps(state_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        sib_dir = suite_dir / "cases" / "case-b" / "run-b-01"
        sib_dir.mkdir(parents=True)
        (sib_dir / "state.json").write_text(
            json.dumps({"case": "case-b", "run_id": "run-b-01", "feature": "AR-SIB", "status": "running"}),
            encoding="utf-8",
        )

        suite_obj = {
            "suite_id": suite_id, "bundle_root": str(suite_dir), "status": "running",
            "case_states": {
                "case-a": {
                    "case": "case-a", "feature": feat, "run_id": run_id,
                    "out_dir": str(run_dir), "workspace": str(ws),
                    "status": rmc.WAITING_STATUS, "after_initial": "update",
                    "checkpoints": {}, "promotions": {}, "resumed_update": None,
                    "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
                },
                "case-b": {
                    "case": "case-b", "feature": "AR-SIB", "run_id": "run-b-01",
                    "out_dir": str(sib_dir), "status": "running", "after_initial": None,
                    "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
                },
            },
            "events": [],
        }
        suite_json = suite_dir / "suite.json"
        rmc.write_json(suite_json, suite_obj)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(suite_dir)}):
            rc.run_layout.publish_latest(suite_dir, "case-a", run_id, "awaiting_reply")

        promo_dir = self.root / f"promoted-{suite_id}"
        promo_dir.mkdir()
        return {
            "suite_id": suite_id, "suite_dir": suite_dir, "suite_json": suite_json,
            "ws": ws, "feat": feat, "run_id": run_id, "run_dir": run_dir,
            "sys_dir": sys_dir, "promo_dir": promo_dir, "state_doc": state_doc,
        }

    def _run_case_patches(self, ctx: dict, *, popen_side_effect=None):
        import contextlib  # noqa: PLC0415

        case_def = (
            {"case": "case-a", "feature": ctx["feat"], "after_initial": "update", "update_inputs": []},
            ctx["suite_dir"] / "_control" / "case-a",
            ctx["feat"],
        )
        suite_dir = ctx["suite_dir"]
        ws = ctx["ws"]

        def _load_s(_sid: str):
            return suite_dir, json.loads(ctx["suite_json"].read_text(encoding="utf-8"))

        def _invoke(cid: str, subcmd: str, *sub_args: str, suite=None):
            def _opt(flag: str) -> str | None:
                return sub_args[sub_args.index(flag) + 1] if flag in sub_args else None

            buf = io.StringIO()
            with unittest.mock.patch.dict(rc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(suite_dir)}), \
                    unittest.mock.patch.object(rc, "REPO_ROOT", ws), \
                    unittest.mock.patch.object(rc, "OUT_ROOT", suite_dir), \
                    unittest.mock.patch.dict(rc.CFG["output"], {"dir": str(suite_dir)}), \
                    unittest.mock.patch.object(rc, "_load_case_definition", return_value=case_def), \
                    unittest.mock.patch.object(rc, "reconcile_worker_state", side_effect=lambda _d, st: st), \
                    unittest.mock.patch.object(rc, "_source_index", return_value=(None, None, "同根蓝图原生读取 missing")), \
                    unittest.mock.patch.object(rc, "select_cli", return_value={"id": "opencode-default", "name": "opencode"}), \
                    unittest.mock.patch.object(rc.subprocess, "Popen", side_effect=popen_side_effect or (lambda *a, **kw: unittest.mock.Mock(pid=42424))), \
                    contextlib.redirect_stdout(buf):
                if subcmd == "checkpoint":
                    pt = "update" if "update" in sub_args and _opt("--expected-awaiting-kind") != "initial_checkpoint" else "initial"
                    if len(sub_args) >= 1 and sub_args[0] in ("initial", "update"):
                        pt = sub_args[0]
                    code = rc.cmd_checkpoint(
                        cid, pt,
                        native_sessions_dir=_opt("--native-sessions-dir"),
                        expected_run_id=_opt("--expected-run-id"),
                        expected_turn=_opt("--expected-turn"),
                        expected_awaiting_kind=_opt("--expected-awaiting-kind"),
                    )
                elif subcmd == "resume-update":
                    code = rc.cmd_resume_update(
                        cid, _opt("--text") or "",
                        source_run_id=_opt("--source-run-id"),
                        authorize_update=("--authorize-update" in sub_args),
                    )
                else:
                    raise AssertionError(f"unexpected subcmd: {subcmd} {sub_args}")
            out_s = buf.getvalue()
            return code, (json.loads(out_s) if out_s.strip() else None), out_s, ""

        return _load_s, _invoke


class S08UpdateOnlyContaminationMixin(S08SuiteSharedSetup):
    """同 run same_session 续更后仅 update 段被确认污染时：干净 initial 保留可复核与可晋升，update 段被阻断。

    S08 与 S19 各自继承这一条，节点在两个测试类下各收集一次。"""

    def test_s08_same_run_update_only_contamination_preserves_clean_initial_review_and_promote(self) -> None:
        """同 run same_session 续更后仅 update 段被确认污染时：干净 initial 保留可复核与可晋升，update 段被阻断。"""
        import measure_run  # noqa: PLC0415

        ctx = self._setup_suite("s08-iso", run_id="run-same-iso")
        _load_s, _invoke = self._run_case_patches(ctx)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=_invoke), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "initial"))
            self.assertEqual(0, rmc.command_promote_checkpoint(ctx["suite_id"], "case-a", "initial"))
            self.assertEqual(0, rmc.command_resume_update(ctx["suite_id"], "case-a", "/story update AR-S08", authorize_update=True))

            # 同 run 续更进入 update 段后发生待核隔离访问，宿主经真实 resolve-isolation 确认为仅 update 段污染
            st_doc = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            st_doc["case_states"]["case-a"]["isolation"] = {
                "contaminated": False,
                "contaminated_segments": [],
                "pending_host_check": [{"line": 9, "tool": "read", "access": "needs_review", "resolved_path": "c:/outside"}],
                "pending_host_check_count": 1,
            }
            rmc.write_json(ctx["suite_json"], st_doc)
            self.assertEqual(0, rmc.command_resolve_isolation(
                ctx["suite_id"], "case-a", "confirm_contaminated", "update 段越界访问，initial 快照保持干净",
            ))

            st_after = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            rec_a = st_after["case_states"]["case-a"]
            res = rec_a["host_isolation_resolution"]
            self.assertEqual("confirmed_contaminated", res["disposition"])
            self.assertEqual(["update"], res["contaminated_segments"])
            self.assertFalse(res["formal_scoring_allowed"])

            # 干净 initial 保留可复核（verify_checkpoint_bundle + measure_run）且可向新目标路径重新晋升
            with unittest.mock.patch.object(rc, "REPO_ROOT", ctx["ws"]):
                chk_init = rc.verify_checkpoint_bundle(
                    ctx["run_dir"] / "checkpoints", "initial",
                    suite_record=rec_a, require_suite_registration=True,
                )
            self.assertTrue(chk_init["ok"], chk_init)
            self.assertTrue(chk_init["formal_scoring_allowed"], chk_init)

            init_rev = ctx["run_dir"] / "checkpoints" / "initial.review"
            m_init = measure_run.measure(init_rev / "events.jsonl", run_dir=init_rev)
            self.assertFalse(m_init["isolation_boundary"]["contaminated"])
            self.assertTrue(m_init["formal_scoring_allowed"])

            fresh_promo = self.root / "fresh-promo"
            fresh_promo.mkdir()
            with unittest.mock.patch.object(rmc, "FEATURES_ROOT", fresh_promo):
                self.assertEqual(0, rmc.command_promote_checkpoint(ctx["suite_id"], "case-a", "initial"))
            self.assertTrue((fresh_promo / "AR-S08" / "AR" / "story.md").is_file())
            self.assertTrue(rc._resolution_applies_to_segment(res, run_id=ctx["run_id"], segment="update"))
            self.assertFalse(rc._resolution_applies_to_segment(res, run_id=ctx["run_id"], segment="initial"))


class S08MultiCaseIndependentResumeAndIsolationTests(S08UpdateOnlyContaminationMixin, unittest.TestCase):
    """2.0.9 S08：多案 suite 旁案仍在 running 时独立推进（未晋升 initial 拒续更、same_session / independent_from_initial）。"""

    def test_s08_unpromoted_initial_rejects_resume_and_same_session_advances_while_sibling_running(self) -> None:
        """旁案仍在 running 时：未晋升 initial 拒 resume-update；promote initial 后 same_session 独立续更并留独立 update 回执。"""
        ctx = self._setup_suite("s08-same")
        _load_s, _invoke = self._run_case_patches(ctx)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=_invoke), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "initial"))

            # 1) 未授权或未晋升 initial 均必须拒绝 resume-update，且不得投递 resume/update-delivery
            self.assertEqual(1, rmc.command_resume_update(ctx["suite_id"], "case-a", "/story update AR-S08"))
            with self.assertRaises(SystemExit) as refused:
                rmc.command_resume_update(ctx["suite_id"], "case-a", "/story update AR-S08", authorize_update=True)
            self.assertIn("promote-checkpoint", str(refused.exception))
            self.assertFalse((ctx["run_dir"] / rc.RESUME_FILE).exists())
            self.assertFalse((ctx["run_dir"] / rc.UPDATE_DELIVERY_RECORD).exists())

            # 2) promote-checkpoint --point initial 后，旁案仍在 running，本案 same_session 推进
            self.assertEqual(0, rmc.command_promote_checkpoint(ctx["suite_id"], "case-a", "initial"))
            self.assertTrue((ctx["promo_dir"] / "AR-S08" / "AR" / "story.md").is_file())
            out_buf.truncate(0)
            out_buf.seek(0)
            self.assertEqual(0, rmc.command_resume_update(ctx["suite_id"], "case-a", "/story update AR-S08", authorize_update=True))
            res_same = json.loads(out_buf.getvalue())
            self.assertEqual("same_session", res_same["mode"])
            self.assertEqual(ctx["run_id"], res_same["run_id"])
            self.assertEqual("same_session", json.loads((ctx["run_dir"] / rc.RESUME_FILE).read_text(encoding="utf-8"))["mode"])
            delivery = json.loads((ctx["run_dir"] / rc.UPDATE_DELIVERY_RECORD).read_text(encoding="utf-8"))
            self.assertEqual("/story update AR-S08", delivery["request"])

            st_mid = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            self.assertEqual("awaiting_reply", st_mid["status"])
            self.assertNotIn(st_mid["status"], rmc.TERMINAL_STATUS)
            self.assertEqual("running", st_mid["case_states"]["case-b"]["status"])
            self.assertIsNone(st_mid.get("finalization"))
            self.assertEqual("same_session", st_mid["case_states"]["case-a"]["resumed_update"]["mode"])

            # 3) 第二段完成停在 update_checkpoint → 独立 update 回执落地到 AR-S08-update，不覆盖 AR-S08
            (ctx["run_dir"] / rc.RESUME_FILE).unlink()
            (ctx["ws"] / "doc/features/AR-S08/AR/story.md").write_text("# AR-S08 更新段\n", encoding="utf-8")
            upd_state = {**ctx["state_doc"], "awaiting_turn": 2, "awaiting_kind": "update_checkpoint", "checkpoint_stage": "update"}
            (ctx["run_dir"] / "state.json").write_text(json.dumps(upd_state, ensure_ascii=False, indent=2), encoding="utf-8")
            st_mid["case_states"]["case-a"].update(
                checkpoint_stage="update",
                last_awaiting={"turn": 2, "kind": "update_checkpoint"},
            )
            rmc.write_json(ctx["suite_json"], st_mid)

            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "update"))
            self.assertEqual(0, rmc.command_promote_checkpoint(ctx["suite_id"], "case-a", "update"))
            self.assertEqual("# AR-S08 初段\n", (ctx["promo_dir"] / "AR-S08" / "AR" / "story.md").read_text(encoding="utf-8"))
            self.assertEqual("# AR-S08 更新段\n", (ctx["promo_dir"] / "AR-S08-update" / "AR" / "story.md").read_text(encoding="utf-8"))
            st_end = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            self.assertEqual("awaiting_reply", st_end["status"])
            self.assertNotIn(st_end["status"], rmc.TERMINAL_STATUS)
            self.assertEqual("running", st_end["case_states"]["case-b"]["status"])
            self.assertEqual("promoted", st_end["case_states"]["case-a"]["promotions"]["update"]["status"])

    def test_s08_independent_from_initial_advances_while_sibling_running(self) -> None:
        """旁案仍在 running 时：初段已结束（concluded_by_host）且已晋升 initial 后，走 independent_from_initial 独立建新 run 并留独立 update 回执。"""
        ctx = self._setup_suite("s08-indep", run_id="run-a-init")
        spawned: list[list[str]] = []

        def fake_popen(argv, **_kw):
            spawned.append(list(argv))
            return unittest.mock.Mock(pid=51515)

        _load_s, _invoke = self._run_case_patches(ctx, popen_side_effect=fake_popen)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=_invoke), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "initial"))
            self.assertEqual(0, rmc.command_promote_checkpoint(ctx["suite_id"], "case-a", "initial"))

            # 本案初段已终态收工，旁案 case-b 仍保持 running
            term_state = {**ctx["state_doc"], "status": "concluded_by_host", "awaiting_kind": None}
            (ctx["run_dir"] / "state.json").write_text(json.dumps(term_state, ensure_ascii=False, indent=2), encoding="utf-8")
            st_doc = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            st_doc["case_states"]["case-a"]["status"] = "concluded_by_host"
            rmc.write_json(ctx["suite_json"], st_doc)

            out_buf.truncate(0)
            out_buf.seek(0)
            self.assertEqual(0, rmc.command_resume_update(ctx["suite_id"], "case-a", "/story update AR-S08", authorize_update=True))
            res_ind = json.loads(out_buf.getvalue())
            self.assertEqual("session_resume", res_ind["mode"])
            self.assertEqual("run-a-init", res_ind["source_run_id"])
            self.assertEqual("ses-a-init", res_ind["session_id"])
            new_run_id = res_ind["run_id"]
            self.assertNotEqual("run-a-init", new_run_id)
            self.assertEqual(1, len(spawned))
            self.assertIn("--resume-update-from-initial", spawned[0])
            self.assertIn("--authorize-update", spawned[0])

            new_dir = Path(res_ind["run_dir"])
            self.assertEqual("session_resume", json.loads((new_dir / rc.RESUME_FILE).read_text(encoding="utf-8"))["mode"])
            delivery = json.loads((new_dir / rc.UPDATE_DELIVERY_RECORD).read_text(encoding="utf-8"))
            self.assertEqual(("session_resume", "run-a-init"), (delivery["mode"], delivery["source_run_id"]))

            st_after = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            self.assertEqual("running", st_after["status"])
            self.assertEqual("running", st_after["case_states"]["case-b"]["status"])
            self.assertIsNone(st_after.get("finalization"))
            self.assertEqual("run-a-init", st_after["case_states"]["case-a"]["initial_run_id"])
            self.assertEqual(new_run_id, st_after["case_states"]["case-a"]["resumed_update"]["run_id"])


class S19CheckpointSegmentAndUserChoiceTests(S08UpdateOnlyContaminationMixin, unittest.TestCase):
    """2.0.9 S19：point/segment 强绑定拒签、checkpoint 冻结 user-choice-evidence.json 与仅 update 污染保干净 initial 源码晋升。"""

    def test_s19_point_segment_mismatch_rejected_and_user_choice_evidence_frozen(self) -> None:
        ctx = self._setup_suite("s19-cp-seg", run_id="run-s19")
        (ctx["run_dir"] / "cli-runtime/cr-1").mkdir(parents=True)
        (ctx["run_dir"] / "cli-runtime/cr-1/request.json").write_text(
            json.dumps({"cli": "opencode", "prompt": "/story init AR-S08", "session_id": None}), encoding="utf-8",
        )
        (ctx["run_dir"] / "cli-runtime/cr-1/run.json").write_text(
            json.dumps({"created_at": "2026-12-06T01:00:00+00:00"}), encoding="utf-8",
        )
        obs_path = ctx["suite_dir"] / "cases/case-a/observations.jsonl"
        obs_path.write_text(
            json.dumps({
                "kind": "interaction_reply", "result": "accepted", "run_id": "run-s19",
                "turn": 1, "segment": "initial",
                "prompt": "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进",
                "text": "实现方案", "deliver": [],
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        _load_s, _invoke = self._run_case_patches(ctx)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=_invoke), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            # 1) initial 段错绑 update → run_multi_case 与 run_case 双双拒签
            self.assertEqual(1, rmc.command_checkpoint(ctx["suite_id"], "case-a", "update"))
            self.assertFalse((ctx["run_dir"] / "checkpoints/update").exists())
            with unittest.mock.patch.object(rc, "REPO_ROOT", ctx["ws"]), \
                    unittest.mock.patch.object(rc, "_load_case", return_value=({"feature": ctx["feat"]}, ctx["run_dir"], ctx["feat"])):
                self.assertEqual(1, rc.cmd_checkpoint("case-a", "update"))
                self.assertEqual(1, rc.cmd_checkpoint("case-a", "initial", expected_segment="update"))

            # 2) 正确 initial 签发 → 冻结 user-choice-evidence.json 并纳入 manifest
            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "initial"))

        rev_dir = ctx["run_dir"] / "checkpoints/initial.review"
        uce_path = rev_dir / "user-choice-evidence.json"
        self.assertTrue(uce_path.is_file())
        uce_doc = json.loads(uce_path.read_text(encoding="utf-8"))
        self.assertEqual("run-s19", uce_doc["run_id"])
        self.assertEqual("initial", uce_doc["segment"])
        self.assertEqual("实现方案", uce_doc["replies"][0]["text"])
        self.assertEqual("/story init AR-S08", uce_doc["initial_requests"][0]["text"])

        man_path = rev_dir / "manifest.json"
        orig_man_bytes = man_path.read_bytes()
        man = json.loads(orig_man_bytes.decode("utf-8"))
        self.assertEqual("initial", man["point"])
        self.assertEqual("initial", man["segment"])
        self.assertIn("user-choice-evidence.json", man["files"])

        suite_doc = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
        rec_a = suite_doc["case_states"]["case-a"]
        with unittest.mock.patch.object(rc, "REPO_ROOT", ctx["ws"]):
            ok_chk = rc.verify_checkpoint_bundle(ctx["run_dir"] / "checkpoints", "initial", suite_record=rec_a, require_suite_registration=True)
            self.assertTrue(ok_chk["ok"], ok_chk)

            # 3) 篡改 user-choice-evidence.json（即使重算 files 摘要也不容段不符）或 manifest segment → verify 拒签
            orig_uce_bytes = uce_path.read_bytes()
            try:
                bad_uce = {**uce_doc, "segment": "update"}
                bad_uce_bytes = (json.dumps(bad_uce, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                uce_path.write_bytes(bad_uce_bytes)
                bad_man = {**man, "files": {**man["files"], "user-choice-evidence.json": hashlib.sha256(bad_uce_bytes).hexdigest()}}
                man_path.write_bytes((json.dumps(bad_man, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                bad_chk = rc.verify_checkpoint_bundle(ctx["run_dir"] / "checkpoints", "initial", suite_record=rec_a)
                self.assertFalse(bad_chk["ok"])
                self.assertTrue(any("user-choice-evidence.json" in e for e in bad_chk["errors"]), bad_chk["errors"])
            finally:
                uce_path.write_bytes(orig_uce_bytes)
                man_path.write_bytes(orig_man_bytes)

    def test_s22_command_reply_freezes_host_delivery_decision_and_verify_checks_consistency(self) -> None:
        """S22：真实 `command_reply` 生产裁定（含后续普通回复不覆盖）→ checkpoint 冻结 `user-choice-evidence.json`
        中的 `host_delivery_decision` → `verify_checkpoint_bundle` 核验一致性并拒签篡改。"""
        ctx = self._setup_suite("s22-cp-hdd", run_id="run-s22")
        ch_dst = ctx["ws"] / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json"
        ch_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rmc.DEMO_ROOT / "doc/extensions/devops/base/skills/story/contracts/story-chapters.json", ch_dst)
        (ctx["run_dir"] / "cli-runtime/cr-1").mkdir(parents=True)
        (ctx["run_dir"] / "cli-runtime/cr-1/request.json").write_text(
            json.dumps({"cli": "dsh", "prompt": "/story init AR-S08", "session_id": None}), encoding="utf-8",
        )
        (ctx["run_dir"] / "cli-runtime/cr-1/run.json").write_text(
            json.dumps({"created_at": "2026-12-06T02:00:00+00:00"}), encoding="utf-8",
        )
        suite_doc = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
        rec = suite_doc["case_states"]["case-a"]
        rec["status"] = rmc.WAITING_STATUS
        rec["last_awaiting"] = {
            "turn": 1, "kind": "story_gate",
            "prompt": "交付门通过，请选择后续目标：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进",
        }
        ctx["suite_json"].write_text(json.dumps(suite_doc, ensure_ascii=False, indent=2), encoding="utf-8")

        _load_s, _invoke = self._run_case_patches(ctx)
        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=lambda *a, **kw: (0, {"ok": True, "delivered": []}, "", "")), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, rmc.command_reply(
                ctx["suite_id"], "case-a", "我只要 Spec 正文", run_id="run-s22", turn="1",
                delivery_status="determined", delivery_option="spec_plan",
                delivery_phases=["spec"], delivery_results=["spec.md"],
            ))
            # 普通后续回复（含业务提问出现"交付范围"字样）均不覆盖先前交付门裁定
            cur_suite = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            cur_suite["case_states"]["case-a"]["status"] = rmc.WAITING_STATUS
            cur_suite["case_states"]["case-a"]["last_awaiting"] = {
                "turn": 2, "kind": "question", "prompt": "是否记录依赖说明？",
            }
            ctx["suite_json"].write_text(json.dumps(cur_suite, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertEqual(0, rmc.command_reply(
                ctx["suite_id"], "case-a", "按需记录即可", run_id="run-s22", turn="2",
            ))
            cur_suite = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
            cur_suite["case_states"]["case-a"]["status"] = rmc.WAITING_STATUS
            cur_suite["case_states"]["case-a"]["last_awaiting"] = {
                "turn": 3, "kind": "question", "prompt": "这个接口请求 body 的交付范围字段怎么命名？",
            }
            ctx["suite_json"].write_text(json.dumps(cur_suite, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertEqual(0, rmc.command_reply(
                ctx["suite_id"], "case-a", "字段名为 deliveryScope。", run_id="run-s22", turn="3",
            ))

        with unittest.mock.patch.dict(rmc.os.environ, {rc.run_layout.RUN_BUNDLE_ENV: str(ctx["suite_dir"])}), \
                unittest.mock.patch.object(rmc, "OUT_ROOT", ctx["suite_dir"]), \
                unittest.mock.patch.object(rmc, "FEATURES_ROOT", ctx["promo_dir"]), \
                unittest.mock.patch.object(rmc, "load_suite", side_effect=_load_s), \
                unittest.mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                unittest.mock.patch.object(rmc, "run_pointer_state", side_effect=lambda _c, _r=None: json.loads((ctx["run_dir"] / "state.json").read_text(encoding="utf-8"))), \
                unittest.mock.patch.object(rmc, "capture_native_sessions", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "snapshot_usage", return_value={"status": "skipped"}), \
                unittest.mock.patch.object(rmc, "invoke_case", side_effect=_invoke), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(0, rmc.command_checkpoint(ctx["suite_id"], "case-a", "initial"))

        rev_dir = ctx["run_dir"] / "checkpoints/initial.review"
        uce_path = rev_dir / "user-choice-evidence.json"
        man_path = rev_dir / "manifest.json"
        uce_doc = json.loads(uce_path.read_text(encoding="utf-8"))
        hdd = uce_doc.get("host_delivery_decision")
        self.assertIsInstance(hdd, dict, uce_doc)
        self.assertEqual("spec_plan", hdd["option_id"])
        self.assertEqual(["spec"], hdd["phases"])
        self.assertEqual(["spec.md"], hdd["expected_results"])
        self.assertEqual("1", str(hdd["turn"]))
        self.assertEqual("我只要 Spec 正文", hdd["text"])

        suite_after = json.loads(ctx["suite_json"].read_text(encoding="utf-8"))
        rec_a = suite_after["case_states"]["case-a"]
        man = json.loads(man_path.read_text(encoding="utf-8"))
        orig_uce_bytes = uce_path.read_bytes()
        orig_man_bytes = man_path.read_bytes()
        with unittest.mock.patch.object(rc, "REPO_ROOT", ctx["ws"]):
            ok_chk = rc.verify_checkpoint_bundle(ctx["run_dir"] / "checkpoints", "initial", suite_record=rec_a, require_suite_registration=True)
            self.assertTrue(ok_chk["ok"], ok_chk)

            # 篡改 host_delivery_decision.turn 使其与 replies 不一致（即使重算 manifest 摘要）→ 拒签
            try:
                bad_uce = {**uce_doc, "host_delivery_decision": {**hdd, "turn": "999"}}
                bad_uce_bytes = (json.dumps(bad_uce, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                uce_path.write_bytes(bad_uce_bytes)
                bad_man = {**man, "files": {**man["files"], "user-choice-evidence.json": hashlib.sha256(bad_uce_bytes).hexdigest()}}
                man_path.write_bytes((json.dumps(bad_man, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                bad_chk = rc.verify_checkpoint_bundle(ctx["run_dir"] / "checkpoints", "initial", suite_record=rec_a)
                self.assertFalse(bad_chk["ok"])
                self.assertTrue(any("host_delivery_decision" in e for e in bad_chk["errors"]), bad_chk["errors"])
            finally:
                uce_path.write_bytes(orig_uce_bytes)
                man_path.write_bytes(orig_man_bytes)

    def test_s19_update_only_contamination_blocks_update_promotion_and_keeps_clean_initial_source_promotion(self) -> None:
        with tempfile.TemporaryDirectory(prefix="s19-src-promo-") as td:
            root = Path(td)
            demo = root / "demo"
            (demo / "02-Feature/WalletMain").mkdir(parents=True)
            (demo / "02-Feature/WalletMain/app.ts").write_text("export const v = 0;\n", encoding="utf-8")
            ws = root / "ws"
            (ws / "02-Feature/WalletMain").mkdir(parents=True)
            (ws / "02-Feature/WalletMain/app.ts").write_text("export const v = 1;\n", encoding="utf-8")
            (ws / "doc/features/AR-S19").mkdir(parents=True)
            (ws / "doc/features/AR-S19/story.md").write_text("# story\n", encoding="utf-8")
            bundle = root / "bundle"
            (bundle / "cases/c1/run-1").mkdir(parents=True)
            baseline_path = bundle / "cases/c1/workspace-baseline.json"
            rmc.write_json(baseline_path, rmc.snapshot_workspace_sources(ws))
            # 改写 workspace 源码使 changed=["02-Feature/WalletMain/app.ts"]
            (ws / "02-Feature/WalletMain/app.ts").write_text("export const v = 2;\n", encoding="utf-8")

            auth_ref = root / "promo-auth.json"
            auth_ref.write_text(json.dumps({
                "suite_id": "s19-src", "case": "c1", "run_id": "run-1",
                "allowed_paths": ["02-Feature/WalletMain/app.ts"],
            }), encoding="utf-8")
            suite = {
                "suite_id": "s19-src", "bundle_root": str(bundle),
                "main_source_baseline": rmc.snapshot_workspace_sources(demo),
            }
            common = {
                "case": "c1", "feature": "AR-S19", "run_id": "run-1",
                "workspace": str(ws), "workspace_baseline": str(baseline_path),
                "end_at": "phase:coding", "effective_end_at": "phase:coding",
                "status": "finished", "closure": {"target_closed": True},
                "isolation": {"contaminated": True, "contaminated_segments": ["update"], "pending_host_check": []},
                "host_isolation_resolution": {
                    "disposition": "confirmed_contaminated", "formal_scoring_allowed": False,
                    "run_id": "run-1", "contaminated_segments": ["update"],
                },
            }
            features_root = root / "features"
            with unittest.mock.patch.object(rmc, "DEMO_ROOT", demo), \
                    unittest.mock.patch.object(rmc, "FEATURES_ROOT", features_root), \
                    unittest.mock.patch.object(rmc, "run_pointer_state", return_value=None):
                # 1) update 段晋升 → 严格拒晋（blocked_contaminated）
                rec_upd = {**common, "after_initial": "update", "resumed_update": {"text": "upd"},
                           "checkpoints": {"initial": {"path": "x"}}}
                res_upd = rmc.promote_case_workspace(suite, rec_upd, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("blocked_contaminated", res_upd["source_promotion"]["status"], res_upd)

                # 2) initial 段干净（仅 update 段在案上标污染）→ 保留干净 initial 的源码晋升权
                rec_init = {**common, "after_initial": "update", "checkpoints": {"initial": {"path": "x"}}}
                res_init = rmc.promote_case_workspace(suite, rec_init, source_promotion_refs=[str(auth_ref)])
                self.assertEqual("promoted", res_init["status"], res_init)
                self.assertEqual("authorized", res_init["source_promotion"]["status"], res_init)
                self.assertEqual("export const v = 2;\n", (demo / "02-Feature/WalletMain/app.ts").read_text(encoding="utf-8"))

