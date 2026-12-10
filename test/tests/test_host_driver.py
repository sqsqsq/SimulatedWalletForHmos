"""宿主装置不替模型说话、不吞模型的问题：检查点留着待答的一问，规划只作候选展示，检查点不收回话，
watch 只敲门，评审表态按宿主指定的 D 议题写进人工区、写前核全、原换行不动。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "test" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import run_multi_case  # noqa: E402


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rc = _load("story_run_case_host_driver", "run_case.py")

REVIEW = (
    "# 评审记录\n\n## 1. 待确认事项\n\n### 1.1 业务规则\n\n"
    "#### 1.1.1 撤销宽限的时长\n\n**决策点**：撤销后多久失效。\n\n请产品负责人评审。\n\n"
    "评审结论：\n- [ ] 同意\n- [ ] 需修改\n- [ ] 暂缓\n修改意见：\n\n<!-- decision: D2 -->\n\n"
    "#### 1.1.2 转分享是否允许\n\n**决策点**：拿到钥匙的人能否再分享。\n\n请产品负责人评审。\n\n"
    "评审结论：\n- [ ] 同意\n- [ ] 需修改\n- [ ] 暂缓\n修改意见：\n\n<!-- decision: D3 -->\n"
)


class TheCheckpointKeepsThePendingQuestion(unittest.TestCase):
    """AC29：第一检查点带着模型最后那句话给宿主评；续跑只投第二段请求，不替模型答别的。"""

    def test_the_resume_request_carries_only_the_update_request(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / rc.RESUME_FILE).write_text(json.dumps(
                {"text": "/story update AR90006", "answer": "送审。"}, ensure_ascii=False),
                encoding="utf-8")
            got = rc.pop_resume_request(out)
            self.assertEqual({"text": "/story update AR90006"}, got)
            self.assertFalse((out / rc.RESUME_FILE).exists(), "取走之后请求还在")

    def test_the_update_request_and_a_reply_file_reach_the_driver_verbatim(self) -> None:
        """第二段请求默认取 case.yaml 的 update_request；回话文件按原样读，以 / 开头、多行与引号都不变。"""
        import yaml  # noqa: PLC0415
        multi = run_multi_case
        case = yaml.safe_load((REPO_ROOT / "test" / "cases" / "auto-topup" / "case.yaml").read_text(encoding="utf-8"))
        self.assertEqual("/story update AR90006", case["update_request"])
        text = '/story update AR90006\n第二行 "引号" \'单引号\' E:/a/b'
        with tempfile.TemporaryDirectory() as tmp:
            reply = Path(tmp) / "reply.txt"
            reply.write_bytes((text + "\n").encode("utf-8"))
            self.assertEqual(text, multi.text_from_file(reply))

    def test_waiting_at_the_checkpoint_shows_the_models_question(self) -> None:
        feed, runlog = mock.Mock(), mock.Mock()
        state: dict = {}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(rc, "refresh_worker_lease"), \
                mock.patch.object(rc, "pop_resume_request",
                                  return_value={"text": "/story update AR90006"}):
            got = rc.wait_for_resume(Path(tmp), feed, runlog, state, turn=7,
                                     pending="要归档送审，还是进入 plan？")
        self.assertEqual("要归档送审，还是进入 plan？", state["awaiting_prompt"])
        self.assertEqual("要归档送审，还是进入 plan？", state["pending_question"])
        emitted = feed.emit.call_args_list[0]
        self.assertEqual("initial_checkpoint", emitted.args[0])
        self.assertEqual("要归档送审，还是进入 plan？", emitted.kwargs["pending_question"])
        self.assertEqual({"text": "/story update AR90006"}, got)


class ThePlanIsShownOnlyWhenItFits(unittest.TestCase):
    """S07 软提示路由：类型对不上的条目不展示；等待类型一致的条目按当前段全量展示，阶段未知或跨阶段保留为 `phase_ready=False` 的候选。"""

    def record(self, kind: str, phase: str | None = None) -> dict:
        return {"case": "c", "status": run_multi_case.WAITING_STATUS, "current_phase": phase,
                "interaction_index": 0,
                "interaction_script": [{"id": "enter-plan", "expected_kind": "story_gate",
                                        "expected_phase": "spec", "text": "进入 plan。"}],
                "last_awaiting": {"turn": 3, "kind": kind, "prompt": "模型的那一问"}}

    def request(self, record: dict) -> dict:
        with mock.patch.object(run_multi_case, "append_event"), \
                mock.patch.object(run_multi_case, "append_case_observation"):
            run_multi_case.request_host_reply(record, {"case_states": {}})
        return record["last_adaptive_request"]

    def test_adaptive_candidate_routing_by_kind_and_phase(self) -> None:
        wrong_kind = self.request(self.record("initial_checkpoint", "spec"))
        self.assertIsNone(wrong_kind["planned_step_id"])
        self.assertEqual("模型的那一问", wrong_kind["question"])

        unknown_phase = self.request(self.record("story_gate", None))
        self.assertEqual([("enter-plan", False)], [(c["id"], c["phase_ready"]) for c in unknown_phase["candidate_steps"]])

        for wrong_phase in ("plan", "story"):
            with self.subTest(wrong_phase=wrong_phase):
                req = self.request(self.record("story_gate", wrong_phase))
                self.assertEqual("enter-plan", req["planned_step_id"], f"{wrong_phase} 阶段应保留候选为软提示")
                self.assertEqual([("enter-plan", False)], [(c["id"], c["phase_ready"]) for c in req["candidate_steps"]])
        got = self.request(self.record("story_gate", "spec"))
        self.assertEqual("enter-plan", got["planned_step_id"])
        self.assertEqual([("enter-plan", True)], [(c["id"], c["phase_ready"]) for c in got["candidate_steps"]])




class WatchOnlyKnocks(unittest.TestCase):
    """AC31：watch 要回话、要收尾、连续失败时退出并写明原因，不产生回话。"""


    def test_it_stops_after_repeated_failures_and_never_replies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(run_multi_case, "load_suite",
                                  side_effect=[(Path(tmp), {})] + [RuntimeError("坏了")] * 5), \
                mock.patch.object(run_multi_case, "command_reply") as replied, \
                mock.patch.object(run_multi_case.time, "sleep"), \
                mock.patch("builtins.print") as printed:
            self.assertEqual(2, run_multi_case.command_watch("s", 1, 1000))
        replied.assert_not_called()
        self.assertIn("连续失败", printed.call_args.args[0])

    def test_it_writes_the_last_poll_and_exits_when_a_reply_is_needed(self) -> None:
        payload = {"adaptive_reply_requests": [{"case": "a"}], "cases": []}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(run_multi_case, "load_suite", return_value=(Path(tmp), {"status": "running"})), \
                mock.patch.object(run_multi_case, "poll_suite"), \
                mock.patch.object(run_multi_case, "settle_scripted_interactions"), \
                mock.patch.object(run_multi_case, "finalize_suite_status", return_value="running"), \
                mock.patch.object(run_multi_case, "save_suite"), \
                mock.patch.object(run_multi_case, "control_payload", return_value=payload), \
                mock.patch.object(run_multi_case, "command_reply") as replied, \
                mock.patch("builtins.print"):
            self.assertEqual(0, run_multi_case.command_watch("s", 1, 1000))
            self.assertEqual(payload, json.loads((Path(tmp) / "host" / "last-poll.json").read_text(encoding="utf-8")))
        replied.assert_not_called()


class ReviewOpinionsLandOnTheChosenIssues(unittest.TestCase):
    """人工区意见：宿主为每条静态意见选真实 D 议题；脚本核完全部输入才一次写入，机器区不动、原换行保持。"""

    STATIC = "- verdict: 需修改\n  opinion: 定为 36 小时。\n- verdict: 暂缓\n  opinion: 转分享这次仍不定。\n"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.feature = self.root / "feature"
        self.out = self.root / "run"
        (self.feature / "AR").mkdir(parents=True)
        (self.out / "checkpoints" / "initial" / "AR").mkdir(parents=True)
        self.review = self.feature / "AR" / "review.md"
        self.put(REVIEW)
        self.zone = self.root / "static.yaml"
        self.zone.write_text(self.STATIC, encoding="utf-8")

    def put(self, text: str, newline: str = "\n") -> None:
        data = text.replace("\n", newline).encode("utf-8")
        self.review.write_bytes(data)
        (self.out / "checkpoints" / "initial" / "AR" / "review.md").write_bytes(data)

    def feedback(self, items: list[dict]) -> Path:
        import yaml  # noqa: PLC0415
        f = self.root / "feedback.yaml"
        f.write_text(yaml.safe_dump(items, allow_unicode=True), encoding="utf-8")
        return f

    GOOD = [{"source_item": 1, "decision_id": "D2", "verdict": "需修改", "opinion": "定为 36 小时。"},
            {"source_item": 2, "decision_id": "D3", "verdict": "暂缓", "opinion": "转分享这次仍不定。"}]

    def deliver(self, items: list[dict]) -> None:
        _, write = rc._review_zone_plan(self.feature, self.out, [self.zone], self.feedback(items))
        write()

    def test_each_opinion_lands_on_its_chosen_issue_with_the_newlines_kept(self) -> None:
        for newline in ("\n", "\r\n"):
            with self.subTest(newline=repr(newline)):
                self.put(REVIEW, newline)
                self.deliver(self.GOOD)
                raw = self.review.read_bytes().decode("utf-8")
                self.assertEqual(REVIEW.count("\n"), raw.count(newline), "换行被改了")
                first, second = raw.replace("\r\n", "\n").split("#### 1.1.2", 1)
                self.assertIn("- [x] 需修改\n- [ ] 暂缓", first)
                self.assertIn("修改意见：定为 36 小时。", first)
                self.assertIn("- [ ] 需修改\n- [x] 暂缓", second)
                self.assertEqual(rc._machine_view(REVIEW.split("\n")), rc._machine_view(raw.replace("\r\n", "\n").split("\n")),
                                 "机器区被改了")
                self.deliver(self.GOOD)
                self.assertEqual(raw, self.review.read_bytes().decode("utf-8"), "同样的输入重投不幂等")
        self.put(REVIEW.replace("撤销宽限的时长", "收回钥匙的期限"))
        self.deliver(self.GOOD)
        self.assertIn("修改意见：定为 36 小时。", self.review.read_text(encoding="utf-8").split("#### 1.1.2")[0])



    def test_a_repeated_tick_or_opinion_line_is_refused(self) -> None:
        """F4：同一议题的三态有重复行或意见行有两行：写前拒绝，原件不动，不替人删多余的行。"""
        for label, old, new in (
                ("三态重复", "- [ ] 暂缓\n修改意见：\n\n<!-- decision: D2", "- [ ] 暂缓\n- [x] 需修改\n修改意见：\n\n<!-- decision: D2"),
                ("意见两行", "- [ ] 暂缓\n修改意见：\n\n<!-- decision: D2", "- [ ] 暂缓\n修改意见：\n修改意见：另一处\n\n<!-- decision: D2")):
            with self.subTest(case=label):
                self.put(REVIEW.replace(old, new))
                before = self.review.read_bytes()
                with self.assertRaises(SystemExit) as stopped:
                    self.deliver(self.GOOD)
                self.assertIn("各恰好一行", str(stopped.exception))
                self.assertEqual(before, self.review.read_bytes())

    def test_a_different_human_opinion_is_kept_as_a_conflict(self) -> None:
        self.put(REVIEW.replace("- [ ] 同意\n- [ ] 需修改\n- [ ] 暂缓\n修改意见：\n\n<!-- decision: D2",
                                "- [x] 同意\n- [ ] 需修改\n- [ ] 暂缓\n修改意见：评审人自己写的\n\n<!-- decision: D2"))
        before = self.review.read_bytes()
        with self.assertRaises(SystemExit) as stopped:
            self.deliver(self.GOOD)
        self.assertIn("投递冲突", str(stopped.exception))
        self.assertEqual(before, self.review.read_bytes())


class AllUpdateInputsAreCheckedBeforeWriting(unittest.TestCase):
    """resume-update：Case 的全部更新输入与额外补料先成完整计划再写——同目标不同内容整批拒绝、同字节合并；
    执行中途失败分已投、失败（带目标现状）、未执行，不排话。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "doc" / "features" / "AR90006").mkdir(parents=True)

    def run_delivery(self, supplements: list[str], env: dict) -> list:
        with mock.patch.object(rc, "REPO_ROOT", self.root), mock.patch.dict("os.environ", env, clear=False):
            return rc.deliver_update_inputs("auto-topup", "AR90006", self.root / "run", None, supplements)


    def supplement_named(self, name: str, data: bytes) -> Path:
        extra = self.root / "extra" / name
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_bytes(data)
        return extra

    def test_different_bytes_for_one_target_stop_the_whole_batch(self) -> None:
        """F3：Case 更新输入与额外补料同名不同内容，都要写 inbox 同一份：整批拒绝，收件箱与需求系统都没写。"""
        system = self.root / "system"
        clash = self.supplement_named("交通卡自动充值-v2.docx", b"another version")
        with mock.patch.object(rc, "supplement_sources", return_value=[clash]), self.assertRaises(SystemExit) as stopped:
            self.run_delivery(["交通卡自动充值-v2.docx"], {"STORY_REQUIREMENT_SYSTEM_DIR": str(system)})
        self.assertIn("内容不同", str(stopped.exception))
        self.assertFalse((self.root / "doc" / "features" / "AR90006" / "inbox").exists())
        self.assertFalse(system.exists())


    def test_a_failure_midway_is_told_apart_from_what_never_ran(self) -> None:
        """F5：第二项写到一半失败：第一项已投，第二项失败并报目标现状（这里写了一部分），之后的未执行；不说成零写入。"""
        real = Path.write_bytes
        calls = []

        def flaky(path, data):
            calls.append(path)
            if len(calls) == 2:
                real(path, data[:3])
                raise OSError("磁盘写不进")
            return real(path, data)

        with mock.patch.object(rc.Path, "write_bytes", flaky), self.assertRaises(rc.UpdateDeliveryError) as failed:
            self.run_delivery([], {"STORY_REQUIREMENT_SYSTEM_DIR": str(self.root / "system")})
        err = failed.exception
        self.assertEqual(["local_material"], [d["kind"] for d in err.done])
        self.assertEqual("system", err.failed["kind"])
        self.assertEqual((True, 3), (err.failed["target_now"]["exists"], err.failed["target_now"]["size"]), "部分写入被说成没写")
        self.assertEqual([], err.pending)


class TheModelTempIsInsideTheCaseWorkspace(unittest.TestCase):
    """TV02：模型子进程的 TMP/TEMP 与溢出输出根在**本 Case 工作区内**的独立工具输出目录，
    宿主结果目录与跨 Case 原件仍在外；Windows 上该目录要能继承完全控制项（DSH 沙箱 mkdtemp 改属主）。"""

    def make_workspace(self, root: Path) -> Path:
        workspace = root / "case-workspace"
        (workspace / "doc" / "features").mkdir(parents=True)
        return workspace

    def test_the_private_tmp_is_the_case_workspace_tool_output_not_the_host_run_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "run"
            out_dir.mkdir(parents=True)
            workspace = self.make_workspace(root)
            env = rc.build_cli_env(out_dir, "dsh", workspace=workspace)
            expected = rc.case_tmp_root(workspace)
            self.assertEqual(str(expected), env["TMP"])
            self.assertEqual(env["TMP"], env["TEMP"])
            self.assertTrue(expected.is_dir(), "私有临时目录 .tmp 没建")
            self.assertTrue((workspace / rc.TOOL_OUTPUT_DIR).is_dir(), "工具输出目录没建")
            self.assertFalse(expected.is_relative_to(out_dir.resolve()), "模型临时目录落回了宿主结果目录")
            self.assertTrue(expected.is_relative_to(workspace.resolve()))
            self.assertFalse((out_dir / "cli-tmp").exists())
            self.assertEqual((workspace / rc.TOOL_OUTPUT_DIR).resolve(), rc.tool_output_root(workspace))
            outside = root / "not-the-workspace"
            outside.mkdir()
            self.assertNotEqual(outside.resolve(), rc.tool_output_root(workspace).parent)


    def test_the_case_git_status_does_not_show_tool_output(self) -> None:
        """工具输出目录是运行态：写进 Case 自己的 .git/info/exclude，模型 `git status` 不被污染。"""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = self.make_workspace(Path(tmp))
            info = workspace / ".git" / "info"
            info.mkdir(parents=True)
            (info / "exclude").write_text("*.log\n", encoding="utf-8")
            rc.build_cli_env(Path(tmp) / "run", "dsh", workspace=workspace)
            rc.build_cli_env(Path(tmp) / "run", "dsh", workspace=workspace)
            lines = (info / "exclude").read_text(encoding="utf-8").splitlines()
            self.assertEqual(1, lines.count(f"{rc.TOOL_OUTPUT_DIR}/"), "重复追加或没写排除项")
            self.assertIn("*.log", lines, "原有排除项被覆盖")





class TheUpdateDeliveryRecordTellsReceiptFromDelivery(unittest.TestCase):
    """B（S21/R3 返修）+ S26/R2：投放记录逐件保投放时刻与原件字节；**收到**按两种现有来源分别核——
    本地件（投进 inbox）看 importer 导入记录的时间与原件字节，系统件（投进需求系统、由模型 fetch 取回）
    看本次取材回执的状态/时间/原件字节与批次回执。逐件复用三份记录的原生身份（投放目标所在需求单、总回执
    `reqNo`、同名条目 `ticket`、已有字节数），同次同件相互矛盾时保留两边原值并记 unknown——不优先 fetched、
    不取第一个同名条目，也不为本来没有落盘文件的合法否定回执虚设文件义务。系统评审件的三处落点（总回执
    saved、批次条目 saved、存在的 review_out）归一后对不上同样记 unknown 并留两边原值；相对/绝对等价写法
    与普通非评审件各守原合同。身份不矛盾后再给精度与结论：
    投放本身不得写成实际收到；批次回执缺失或对不上、时刻不可比都记 unknown；同字节记录早于投放只有先后
    关系并注明粒度；只有可归入本次投放且未被同次批次推翻的否定回执才记 not_received；没有事件记 unknown；
    旧格式的统一 received_at_source 不是逐件依据。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.feature = self.root / "doc" / "features" / "AR90006"
        self.feature.mkdir(parents=True)
        self.run = self.root / "run"

    def reset(self) -> None:
        """同一用例里的下一组对照：清掉上一组写下的需求目录与投放记录。"""
        shutil.rmtree(self.root / "doc", ignore_errors=True)
        shutil.rmtree(self.root / "system", ignore_errors=True)
        shutil.rmtree(self.run, ignore_errors=True)
        self.feature.mkdir(parents=True)

    def deliver(self) -> dict:
        with mock.patch.object(rc, "REPO_ROOT", self.root), \
                mock.patch.dict("os.environ", {"STORY_REQUIREMENT_SYSTEM_DIR": str(self.root / "system")}, clear=False):
            rc.deliver_update_inputs("auto-topup", "AR90006", self.run, None, [])
        return self.record()

    def record(self) -> dict:
        return json.loads((self.run / rc.UPDATE_DELIVERY_RECORD).read_text(encoding="utf-8"))

    def rewrite(self, payload: dict) -> None:
        (self.run / rc.UPDATE_DELIVERY_RECORD).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def delivered(self, payload: dict) -> dict:
        return {item["kind"]: item for item in payload["delivered"]}

    def assert_summary_matches_items(self, payload: dict) -> None:
        """最终记录能反查：汇总里每个状态的数量等于逐件明细里该状态的件数。"""
        for status in ("received", "unknown", "not_received", "ordered_only"):
            self.assertEqual(sum(1 for item in payload["delivered"] if item["receipt"]["status"] == status),
                             payload["receipt_check"]["counts"][status], f"汇总里的 {status} 与逐件明细对不上")

    def assert_delivery_kept(self, before: dict, after: dict) -> None:
        """原始投放记录逐件保留：逐件归账只加 `receipt`，不改写投出的字节与时刻。"""
        for old, new in zip(before["delivered"], after["delivered"], strict=True):
            for key in ("file", "kind", "destination", "sha256", "bytes", "delivered_at"):
                self.assertEqual(old.get(key), new.get(key), f"{key} 被逐件归账改写了")

    def write_import(self, delivered: dict, *, acquired_at: str, sha: str | None = None) -> None:
        """本地件的 importer 导入记录：`AR/story-src/materials.json` 的来源版本（inbox_path 与原件字节）。"""
        src = self.feature / "AR" / "story-src"
        src.mkdir(parents=True, exist_ok=True)
        name = Path(delivered["destination"]).name
        (src / "materials.json").write_text(json.dumps({"schema": 5, "sources": [{
            "source_id": "local:AR:交通卡自动充值", "kind": "local", "class": "AR",
            "label": "交通卡自动充值", "versions": [{
                "version": 1, "dir": "交通卡自动充值-v1", "acquired_at": acquired_at,
                "inbox_path": name,
                "original": {"path": f".backups/local/AR/{name}", "sha256": sha or delivered["sha256"]},
                "readable": None, "images": []}]}]}, ensure_ascii=False), encoding="utf-8")

    def write_fetch(self, delivered: dict, *, fetched_at: str, status: str = "fetched",
                    sha: str | None = None, batch: bool = True) -> dict:
        """系统件的本次取材回执：`AR/story-src/fetched.json` 与它的批次 `.receipt.json`。"""
        src = self.feature / "AR" / "story-src"
        src.mkdir(parents=True, exist_ok=True)
        name = Path(delivered["destination"]).name
        saved = f"inbox/review/fetch-20261119-180000/{name}"
        item = {"name": name, "label": "评审人留下的回稿", "ticket": "AR90006", "status": status,
                "saved": saved, "sha256": sha or delivered["sha256"], "bytes": delivered["bytes"]}
        receipt = {"mode": "fetch", "reqNo": "AR90006", "fetchedAt": fetched_at, "items": [item],
                   "review_out": str(Path(saved).parent.as_posix())}
        (src / "fetched.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
        batch_file = self.feature / saved
        batch_file.parent.mkdir(parents=True, exist_ok=True)
        batch_file.write_bytes((self.root / "system" / "AR90006" / name).read_bytes())
        if batch:
            (batch_file.parent / ".receipt.json").write_text(
                json.dumps({**receipt, "items": [item]}, ensure_ascii=False), encoding="utf-8")
        return item

    def test_delivery_alone_is_not_written_as_receipt(self) -> None:
        """投放记录只证明写了什么字节：没有收到事件时逐件记 unknown 并写明去哪类记录核，
        不再整文件写一个 `received_at_source` 把两种来源混成一种。"""
        payload = self.deliver()
        self.assertEqual(2, payload["schema_version"])
        self.assertNotIn("received_at_source", payload)
        self.assertEqual("not_checked", payload["receipt_check"]["status"])
        for item in payload["delivered"]:
            self.assertRegex(item["delivered_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
            self.assertEqual("unknown", item["receipt"]["status"], "投放本身被写成了实际收到")
            self.assertTrue(item["receipt"]["source"], "没写明这一件的收到去哪类记录核")

    def test_only_fetched_without_import_links_each_source_separately(self) -> None:
        """对照①：系统件取回了、本地件没导入——系统件按本次取材回执记 received（时间/字节/批次可核），
        本地件没有导入记录记 unknown；两者不共用一个取材时刻。"""
        payload = self.deliver()
        items = self.delivered(payload)
        fetched_at = "2099-01-01T00:00:00+08:00"
        self.write_fetch(items["system"], fetched_at=fetched_at)
        summary = rc.reconcile_update_receipts(self.run, self.feature)
        payload = self.record()
        items = self.delivered(payload)
        system = items["system"]["receipt"]
        self.assertEqual(("received", fetched_at, items["system"]["sha256"]),
                         (system["status"], system["at"], system["sha256"]))
        self.assertEqual(("verified", "inbox/review/fetch-20261119-180000/.receipt.json"),
                         (system["batch"], system["batch_receipt"]), "批次回执没被核")
        local = items["local_material"]["receipt"]
        self.assertEqual("unknown", local["status"])
        self.assertIn("没有导入记录", local["why"])
        self.assertIsNone(local["at"], "没有导入事件却记了一个收到时刻")
        self.assertEqual((1, 1), (summary["received"], summary["unknown"]))
        self.assertEqual("checked", payload["receipt_check"]["status"])

    def test_imported_local_material_without_the_system_fetch_links_the_import_record(self) -> None:
        """对照②：本地件导入了、系统件没取回——本地件按导入记录记 received（导入时刻/原件字节/版本），
        系统件按取材回执的 absent 记 not_received；没有拿投放时刻当导入时刻。"""
        payload = self.deliver()
        items = self.delivered(payload)
        self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:00+08:00")
        self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00", status="absent")
        summary = rc.reconcile_update_receipts(self.run, self.feature)
        payload = self.record()
        items = self.delivered(payload)
        local = items["local_material"]["receipt"]
        self.assertEqual(("received", "2099-01-01T00:00:00+08:00", items["local_material"]["sha256"],
                          "交通卡自动充值-v1"),
                         (local["status"], local["at"], local["sha256"], local["version"]))
        self.assertNotEqual(items["local_material"]["delivered_at"], local["at"], "导入时刻被换成了投放时刻")
        system = items["system"]["receipt"]
        self.assertEqual(("not_received", "本次取材回执记 review-feedback.md 为 absent"),
                         (system["status"], system["why"]))
        self.assertEqual((1, 1), (summary["received"], summary["not_received"]))

    def test_an_earlier_receipt_only_gives_the_order_not_this_delivery(self) -> None:
        """同字节导入早于投放记 ordered_only；早于投放或缺时刻的 absent 均不记本次 not_received，记 unknown。"""
        before = self.deliver()
        items = self.delivered(before)
        self.write_import(items["local_material"], acquired_at="2020-01-01T00:00:00+08:00")
        self.write_fetch(items["system"], fetched_at="2020-01-01T00:00:00+08:00", status="absent")
        summary = rc.reconcile_update_receipts(self.run, self.feature)
        after = self.record()
        reconciled = self.delivered(after)
        local = reconciled["local_material"]["receipt"]
        self.assertEqual(("ordered_only", "sequence_only"), (local["status"], local["granularity"]))
        self.assertIn("早于本次投放", local["why"])
        system = reconciled["system"]["receipt"]
        self.assertEqual("unknown", system["status"], "早于投放的否定回执被判成本次没收到")
        self.assertIn("早于本次投放", system["why"])
        self.assertEqual((1, 0), (summary["ordered_only"], summary["not_received"]))
        self.assert_summary_matches_items(after)
        self.assert_delivery_kept(before, after)

        # 同一投放，否定回执没有时刻同样不可判，不把「读不到时刻」当成「投放之后」
        self.write_fetch(items["system"], fetched_at="", status="absent")
        summary2 = rc.reconcile_update_receipts(self.run, self.feature)
        after2 = self.record()
        system2 = self.delivered(after2)["system"]["receipt"]
        self.assertEqual("unknown", system2["status"])
        self.assertIn("没有可比的时刻", system2["why"])
        self.assertEqual(0, summary2["not_received"])
        self.assert_summary_matches_items(after2)
        self.assert_delivery_kept(before, after2)

    def test_a_missing_or_conflicting_batch_receipt_is_unknown_not_received(self) -> None:
        """同一投放、总回执 SHA 与时间不变，只移走批次回执或把其中 SHA 改成另一版：
        证据不闭合，系统件记 unknown 并写明批次，不再判 received；原始投放记录不动，汇总可反查。"""
        for name, batch, conflict in (("移走批次回执", False, False), ("批次回执 SHA 是另一版", True, True)):
            with self.subTest(name):
                self.reset()
                before = self.deliver()
                items = self.delivered(before)
                self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00", batch=batch)
                if conflict:
                    path = self.feature / "inbox" / "review" / "fetch-20261119-180000" / ".receipt.json"
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    doc["items"][0]["sha256"] = "0" * 64
                    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                summary = rc.reconcile_update_receipts(self.run, self.feature)
                after = self.record()
                system = self.delivered(after)["system"]["receipt"]
                self.assertEqual("unknown", system["status"], f"{name}：批次证据不闭合却被判成收到")
                self.assertIn("批次回执", system["why"])
                self.assertEqual("missing" if not conflict else "mismatch", system["batch"])
                self.assertEqual(0, summary["received"])
                self.assert_summary_matches_items(after)
                self.assert_delivery_kept(before, after)

    def test_batch_identity_or_bytes_conflicts_are_unknown_not_received(self) -> None:
        """同一投放、总回执时间/SHA/字节不变，只改批次回执的需求单号、条目主人、字节数或 saved 落点：
        两边的原值都保留并记 unknown，不再按「批次可核」判 received；原始投放字段逐件不变；
        同轮存在合法本地导入时，坏系统条目不影响合法本地收件（received == 1 且 unknown == 1）。"""
        for name, change, import_local in (
            ("批次 reqNo 指向另一需求", lambda doc, item: doc.__setitem__("reqNo", "AR-other"), False),
            ("批次条目 ticket 指向另一需求", lambda doc, item: doc["items"][0].__setitem__("ticket", "AR-other"), False),
            ("批次字节数与总回执冲突", lambda doc, item: doc["items"][0].__setitem__("bytes", item["bytes"] + 9), False),
            ("批次条目 saved 指另一批目录", lambda doc, item: doc["items"][0].__setitem__("saved", "inbox/review/different-batch/review-feedback.md"), True),
        ):
            with self.subTest(name):
                self.reset()
                before = self.deliver()
                items = self.delivered(before)
                if import_local:
                    self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
                self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00")
                path = self.feature / "inbox" / "review" / "fetch-20261119-180000" / ".receipt.json"
                doc = json.loads(path.read_text(encoding="utf-8"))
                change(doc, items["system"])
                path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                summary = rc.reconcile_update_receipts(self.run, self.feature)
                after = self.record()
                reconciled = self.delivered(after)
                system = reconciled["system"]["receipt"]
                self.assertEqual("unknown", system["status"], f"{name}：冲突身份或字节仍被判 received")
                self.assertEqual("mismatch", system["batch"])
                self.assertTrue(system.get("conflicts"), "冲突两边的原值没有留下")
                self.assertIn("field", system["conflicts"][0])
                if "saved" in name:
                    conflict = next(c for c in system["conflicts"] if c["field"] == "saved")
                    self.assertEqual(("inbox/review/fetch-20261119-180000/review-feedback.md",
                                      "inbox/review/different-batch/review-feedback.md"),
                                     (conflict["total"]["value"], conflict["batch"]["value"]))
                    self.assertIn("fetched.json", conflict["total"]["source"])
                    self.assertIn(".receipt.json", conflict["batch"]["source"])
                expected_summary = (1, 1) if import_local else (0, 2)
                self.assertEqual(expected_summary, (summary["received"], summary["unknown"]))
                if import_local:
                    self.assertEqual("received", reconciled["local_material"]["receipt"]["status"])
                self.assert_summary_matches_items(after)
                self.assert_delivery_kept(before, after)




    def test_role_contradictions_never_exempt_review_batch_or_pass_as_ordinary(self) -> None:
        """S31（R4）：先比较同一件的原生 role 与两份实际落点，再决定是否适用评审批次。
        ① 底稿双边移出至普通目录、review_out 仍指原评审批次时，只给总回执或只给批次条目加 role="SR"，
           不得豁免评审批次核对：保留两边 role 原值与来源，系统件归 unknown/mismatch；
        ② 两边明确角色相异（SR vs AR）同样记 role 冲突归 unknown/mismatch；
        ③ 普通 role 落在 inbox/review/<批次>/ 评审子树与位置抵触，同样归 unknown/mismatch；
        ④ 旧格式双方缺可选字段（无 role 且无 review_out，落普通目录）不凭空增加义务，仍 received。"""
        # ① 单边 role（分别试总回执加 SR、批次条目加 SR）
        for label, side in (("仅总回执加 role=SR", "total"), ("仅批次条目加 role=SR", "batch")):
            with self.subTest(label):
                self.reset()
                before = self.deliver()
                items = self.delivered(before)
                self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
                self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00")
                alt_dir = self.feature / "inbox" / "fetch-alt"
                alt_dir.mkdir(parents=True, exist_ok=True)
                alt_saved = "inbox/fetch-alt/review-feedback.md"
                orig_batch = self.feature / "inbox" / "review" / "fetch-20261119-180000" / ".receipt.json"
                batch_doc = json.loads(orig_batch.read_text(encoding="utf-8"))
                batch_doc["items"][0]["saved"] = alt_saved
                total_path = self.feature / "AR" / "story-src" / "fetched.json"
                total_doc = json.loads(total_path.read_text(encoding="utf-8"))
                total_doc["items"][0]["saved"] = alt_saved
                if side == "total":
                    total_doc["items"][0]["role"] = "SR"
                else:
                    batch_doc["items"][0]["role"] = "SR"
                (alt_dir / ".receipt.json").write_text(json.dumps(batch_doc, ensure_ascii=False), encoding="utf-8")
                total_path.write_text(json.dumps(total_doc, ensure_ascii=False), encoding="utf-8")
                summary = rc.reconcile_update_receipts(self.run, self.feature)
                after = self.record()
                system = self.delivered(after)["system"]["receipt"]
                self.assertEqual(("unknown", "mismatch"), (system["status"], system["batch"]),
                                 f"{label}：单边 role 豁免了评审批次核对")
                role_c = next(c for c in system["conflicts"] if c["field"] == "role")
                expected_pair = ("SR", None) if side == "total" else (None, "SR")
                self.assertEqual(expected_pair, (role_c["total"]["value"], role_c["batch"]["value"]))
                self.assertTrue(any(c["field"] == "review_out" for c in system["conflicts"]))
                self.assertEqual((1, 1), (summary["received"], summary["unknown"]))
                self.assert_summary_matches_items(after)
                self.assert_delivery_kept(before, after)

        # ② 两边明确角色相异（总 SR vs 批 AR）
        with self.subTest("两边明确角色相异 SR vs AR"):
            self.reset()
            self.deliver()
            sys_file = self.root / "system" / "AR90006" / "SR-design.md"
            sys_file.write_text("# SR90006 修订\n", encoding="utf-8")
            before = self.record()
            data = sys_file.read_bytes()
            for item in before["delivered"]:
                if item["kind"] == "system":
                    item.update(file="SR-design.md", destination="AR90006/SR-design.md",
                                bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            self.rewrite(before)
            items = self.delivered(before)
            self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
            src = self.feature / "AR" / "story-src"
            src.mkdir(parents=True, exist_ok=True)
            saved = "inbox/fetch-20261119-180000/SR-design.md"
            total_row = {"name": "SR-design.md", "role": "SR", "label": "系统设计正文", "ticket": "AR90006",
                         "status": "fetched", "saved": saved, "sha256": items["system"]["sha256"],
                         "bytes": items["system"]["bytes"]}
            batch_row = {**total_row, "role": "AR"}
            base_doc = {"mode": "fetch", "reqNo": "AR90006", "fetchedAt": "2099-01-01T00:00:00+08:00",
                        "review_out": "inbox/review/fetch-20261119-180000"}
            (src / "fetched.json").write_text(json.dumps({**base_doc, "items": [total_row]}, ensure_ascii=False), encoding="utf-8")
            bfile = self.feature / saved
            bfile.parent.mkdir(parents=True, exist_ok=True)
            bfile.write_bytes(data)
            (bfile.parent / ".receipt.json").write_text(json.dumps({**base_doc, "items": [batch_row]}, ensure_ascii=False), encoding="utf-8")
            summary = rc.reconcile_update_receipts(self.run, self.feature)
            after = self.record()
            system = self.delivered(after)["system"]["receipt"]
            self.assertEqual(("unknown", "mismatch"), (system["status"], system["batch"]))
            role_c = next(c for c in system["conflicts"] if c["field"] == "role")
            self.assertEqual(("SR", "AR"), (role_c["total"]["value"], role_c["batch"]["value"]))
            self.assertEqual((1, 1), (summary["received"], summary["unknown"]))
            self.assert_summary_matches_items(after)
            self.assert_delivery_kept(before, after)

        # ③ 普通 role 落在评审子树（身份与位置抵触）
        with self.subTest("带 role 的条目落评审子树"):
            self.reset()
            before = self.deliver()
            items = self.delivered(before)
            self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
            self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00")
            for p in (self.feature / "AR" / "story-src" / "fetched.json",
                      self.feature / "inbox" / "review" / "fetch-20261119-180000" / ".receipt.json"):
                doc = json.loads(p.read_text(encoding="utf-8"))
                doc["items"][0]["role"] = "SR"
                p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            summary = rc.reconcile_update_receipts(self.run, self.feature)
            after = self.record()
            system = self.delivered(after)["system"]["receipt"]
            self.assertEqual(("unknown", "mismatch"), (system["status"], system["batch"]))
            self.assertTrue(any(c["field"] == "role" for c in system["conflicts"]))
            self.assertEqual((1, 1), (summary["received"], summary["unknown"]))

        # ④ 旧格式双方缺可选字段（无 role 且无 review_out，落普通批次）→ 不凭空增义务，仍 received
        with self.subTest("旧格式双方无 role 无 review_out 落普通批次"):
            self.reset()
            before = self.deliver()
            items = self.delivered(before)
            self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
            src = self.feature / "AR" / "story-src"
            src.mkdir(parents=True, exist_ok=True)
            name = Path(items["system"]["destination"]).name
            saved = f"inbox/fetch-legacy/{name}"
            row = {"name": name, "ticket": "AR90006", "status": "fetched", "saved": saved,
                   "sha256": items["system"]["sha256"], "bytes": items["system"]["bytes"]}
            doc = {"mode": "fetch", "reqNo": "AR90006", "fetchedAt": "2099-01-01T00:00:00+08:00", "items": [row]}
            (src / "fetched.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            bfile = self.feature / saved
            bfile.parent.mkdir(parents=True, exist_ok=True)
            bfile.write_bytes((self.root / "system" / "AR90006" / name).read_bytes())
            (bfile.parent / ".receipt.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            summary = rc.reconcile_update_receipts(self.run, self.feature)
            after = self.record()
            system = self.delivered(after)["system"]["receipt"]
            self.assertEqual(("received", "verified"), (system["status"], system["batch"]))
            self.assertEqual(2, summary["received"])
            self.assert_summary_matches_items(after)
            self.assert_delivery_kept(before, after)

    def test_ordinary_item_requires_bilateral_saved_across_keep_delete_empty_restore(self) -> None:
        """S33（发现 B）：当前生产者写出双边 saved 的普通 SR 回执，仅保留/删除/置空/还原批条目 saved，
        票号、字节、SHA、时间、role、独立本地件均不变：依次得到 received、unknown/mismatch、unknown/mismatch、received；
        冲突保留字段、双方原值与来源，counts 与逐件一致；同时核无 review_out 与有 review_out 两种场景，
        以及无 role/无 review_out 的旧格式不新增协议外必填字段。"""
        for mode, review_out in (("含并发 review_out", "inbox/review/fetch-20261119-180000"),
                                 ("无 review_out", None)):
            with self.subTest(mode):
                self.reset()
                self.deliver()
                sys_file = self.root / "system" / "AR90006" / "SR-design.md"
                sys_file.write_text("# SR90006 原生普通上游\n", encoding="utf-8")
                before = self.record()
                data = sys_file.read_bytes()
                for item in before["delivered"]:
                    if item["kind"] == "system":
                        item.update(file="SR-design.md", destination="AR90006/SR-design.md",
                                    bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
                self.rewrite(before)
                items = self.delivered(before)
                self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")

                src = self.feature / "AR" / "story-src"
                src.mkdir(parents=True, exist_ok=True)
                saved = "inbox/fetch-20261119-180000/SR-design.md"
                row = {"name": "SR-design.md", "role": "SR", "label": "系统设计正文", "ticket": "AR90006",
                       "status": "fetched", "saved": saved, "sha256": items["system"]["sha256"],
                       "bytes": items["system"]["bytes"]}
                base_doc = {"mode": "fetch", "reqNo": "AR90006", "fetchedAt": "2099-01-01T00:00:00+08:00"}
                if review_out:
                    base_doc["review_out"] = review_out
                (src / "fetched.json").write_text(json.dumps({**base_doc, "items": [row]}, ensure_ascii=False), encoding="utf-8")
                bfile = self.feature / saved
                bfile.parent.mkdir(parents=True, exist_ok=True)
                bfile.write_bytes(data)
                batch_receipt = bfile.parent / ".receipt.json"

                steps = (
                    ("保留", dict(row), "received", "verified", (2, 0), None),
                    ("删除", {k: v for k, v in row.items() if k != "saved"}, "unknown", "mismatch", (1, 1), None),
                    ("置空", {**row, "saved": ""}, "unknown", "mismatch", (1, 1), ""),
                    ("还原", dict(row), "received", "verified", (2, 0), None),
                )
                for step_label, batch_row, want_status, want_batch, want_counts, want_batch_val in steps:
                    batch_receipt.write_text(
                        json.dumps({**base_doc, "items": [batch_row]}, ensure_ascii=False), encoding="utf-8")
                    summary = rc.reconcile_update_receipts(self.run, self.feature)
                    after = self.record()
                    system = self.delivered(after)["system"]["receipt"]
                    self.assertEqual((want_status, want_batch), (system["status"], system["batch"]),
                                     f"{mode}/{step_label} 判定不符：{system}")
                    self.assertEqual(want_counts, (summary["received"], summary["unknown"]),
                                     f"{mode}/{step_label} 汇总计数不符：{summary}")
                    self.assert_summary_matches_items(after)
                    self.assert_delivery_kept(before, after)
                    if want_status == "unknown":
                        saved_c = next(c for c in system["conflicts"] if c["field"] == "saved")
                        self.assertEqual(saved, saved_c["total"]["value"])
                        self.assertEqual("AR/story-src/fetched.json 的条目 saved", saved_c["total"]["source"])
                        self.assertEqual(want_batch_val, saved_c["batch"]["value"])
                        self.assertIn(".receipt.json 的条目 saved", saved_c["batch"]["source"])
                        if review_out:
                            self.assertTrue(any(c["field"] == "review_out" for c in system["conflicts"]))

        # 旧格式保护：双方均无 role、无 review_out、不在评审子树且批条目缺可选 saved → 不新增协议外必填字段
        with self.subTest("旧格式无 role 无 review_out 且批条目无 saved 保持兼容"):
            self.reset()
            before = self.deliver()
            items = self.delivered(before)
            self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
            src = self.feature / "AR" / "story-src"
            src.mkdir(parents=True, exist_ok=True)
            name = Path(items["system"]["destination"]).name
            saved = f"inbox/fetch-legacy/{name}"
            total_row = {"name": name, "ticket": "AR90006", "status": "fetched", "saved": saved,
                         "sha256": items["system"]["sha256"], "bytes": items["system"]["bytes"]}
            batch_row = {k: v for k, v in total_row.items() if k != "saved"}
            base_doc = {"mode": "fetch", "reqNo": "AR90006", "fetchedAt": "2099-01-01T00:00:00+08:00"}
            (src / "fetched.json").write_text(json.dumps({**base_doc, "items": [total_row]}, ensure_ascii=False), encoding="utf-8")
            bfile = self.feature / saved
            bfile.parent.mkdir(parents=True, exist_ok=True)
            bfile.write_bytes((self.root / "system" / "AR90006" / name).read_bytes())
            (bfile.parent / ".receipt.json").write_text(
                json.dumps({**base_doc, "items": [batch_row]}, ensure_ascii=False), encoding="utf-8")
            summary = rc.reconcile_update_receipts(self.run, self.feature)
            after = self.record()
            system = self.delivered(after)["system"]["receipt"]
            self.assertEqual(("received", "verified"), (system["status"], system["batch"]))
            self.assertEqual(2, summary["received"])
            self.assert_summary_matches_items(after)
            self.assert_delivery_kept(before, after)


    def test_review_locations_escaping_the_feature_root_are_unknown(self) -> None:
        """落点指别处或逃出需求根按规则不认：保留两边原值记 unknown，并保持原始投放记录不变。"""
        for name, mutate in (("批次条目 saved 逃出需求根", "batch_saved"),
                             ("review_out 逃出需求根", "review_out"),
                             ("review_out 指向另一目录", "review_out_other")):
            with self.subTest(name):
                self.reset()
                before = self.deliver()
                items = self.delivered(before)
                self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
                self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00")
                if mutate == "batch_saved":
                    path = self.feature / "inbox" / "review" / "fetch-20261119-180000" / ".receipt.json"
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    doc["items"][0]["saved"] = "../outside/review-feedback.md"
                else:
                    path = self.feature / "AR" / "story-src" / "fetched.json"
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    doc["review_out"] = "../outside" if mutate == "review_out" else "inbox/review/different-batch"
                path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
                summary = rc.reconcile_update_receipts(self.run, self.feature)
                after = self.record()
                system = self.delivered(after)["system"]["receipt"]
                self.assertEqual("unknown", system["status"], f"{name}：冲突落点仍被判 received")
                conflict = system["conflicts"][-1]
                self.assertEqual("saved" if mutate == "batch_saved" else "review_out", conflict["field"])
                if mutate == "review_out_other":
                    self.assertEqual("mismatch", system["batch"])
                    self.assertEqual(("inbox/review/different-batch", "inbox/review/fetch-20261119-180000"),
                                     (conflict["total"]["value"], conflict["batch"]["value"]))
                else:
                    self.assertIn("../outside", str(conflict["got"]))
                self.assertEqual(1, summary["unknown"])
                self.assert_summary_matches_items(after)
                self.assert_delivery_kept(before, after)


    def test_contradictory_same_name_or_batch_receipts_are_unknown(self) -> None:
        """同一件同时有 fetched 与 absent，或总回执 absent 而批次 fetched：均不任取其一，保留矛盾记 unknown。"""
        before = self.deliver()
        items = self.delivered(before)
        self.write_import(items["local_material"], acquired_at="2099-01-01T00:00:01+08:00")
        self.write_fetch(items["system"], fetched_at="2099-01-01T00:00:00+08:00")
        path = self.feature / "AR" / "story-src" / "fetched.json"
        orig_total = path.read_bytes()
        doc = json.loads(orig_total)
        doc["items"].append({**doc["items"][0], "status": "absent"})
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        summary = rc.reconcile_update_receipts(self.run, self.feature)
        after = self.record()
        system = self.delivered(after)["system"]["receipt"]
        self.assertEqual("unknown", system["status"], "按有利的那一条给出了确定结论")
        self.assertEqual(["fetched", "absent"], [i["status"] for i in system["items"]])
        self.assertIn("互相矛盾", system["why"])
        self.assertEqual((1, 1), (summary["received"], summary["unknown"]))
        self.assert_summary_matches_items(after)
        self.assert_delivery_kept(before, after)

        self.reset()
        before2 = self.deliver()
        items2 = self.delivered(before2)
        self.write_fetch(items2["system"], fetched_at="2099-01-01T00:00:00+08:00")
        path2 = self.feature / "AR" / "story-src" / "fetched.json"
        doc2 = json.loads(path2.read_text(encoding="utf-8"))
        doc2["items"][0]["status"] = "absent"
        path2.write_text(json.dumps(doc2, ensure_ascii=False), encoding="utf-8")
        summary2 = rc.reconcile_update_receipts(self.run, self.feature)
        after2 = self.record()
        system2 = self.delivered(after2)["system"]["receipt"]
        self.assertEqual(("unknown", "absent"), (system2["status"], system2["total_status"]))
        self.assertEqual(("fetched", items2["system"]["sha256"]),
                         (system2["conflict_batch"]["status"], system2["conflict_batch"]["sha256"]))
        self.assertIn("同次同件相互矛盾", system2["why"])
        self.assertEqual(0, summary2["not_received"])
        self.assert_summary_matches_items(after2)
        self.assert_delivery_kept(before2, after2)






class S09HostPreflightSubshellProbeTests(unittest.TestCase):
    """S09 静态配置解析器与 S23 DSH adapter-model.ts:404 工具子壳自动捕获链探针。"""

    def test_s09_dsh_static_config_parser_freeze_replay_and_seed_agent_adapter(self) -> None:
        """静态配置解析器测试：显式传入 --adapter-model/--adapter-provider/--adapter-model-config（p-static/m-static），
        与 S23 adapter-model.ts:404 工具子壳自动捕获链独立分开。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415
        from ext_workspace import link_framework  # noqa: PLC0415

        harness = REPO_ROOT / "demo" / "framework" / "harness"
        reg_ts = harness / "node_modules" / "ts-node" / "register" / "transpile-only"
        adapter_model_ts = harness / "scripts" / "utils" / "adapter-model.ts"
        self.assertTrue(adapter_model_ts.is_file())

        with tempfile.TemporaryDirectory(prefix="s09-probe-") as td:
            root = Path(td)
            dsh_home = root / "dsh-home"
            profile_dir = dsh_home / "profiles" / "default"
            profile_dir.mkdir(parents=True)
            patch_file = profile_dir / "cordis.patch.yml"
            patch_file.write_text(
                "- id: llm-pi-ai\n"
                "  config:\n"
                "    providers:\n"
                "      p-static:\n"
                "        api: openai-responses\n"
                "        baseURL: https://example.invalid/v1\n"
                "        apiKeyEnv: DSH_STATIC_TEST_KEY\n"
                "        models:\n"
                "          - id: m-static\n"
                "            contextWindow: 128000\n"
                "            input:\n"
                "              - text\n",
                encoding="utf-8",
            )

            ws = root / "ws"
            ws.mkdir(parents=True)
            link_framework(ws)
            shutil.copy2(REPO_ROOT / "demo" / "AGENTS.md", ws / "AGENTS.md")
            shutil.copytree(REPO_ROOT / "demo" / ".dsh", ws / ".dsh")

            probe_js = (
                "const am = require(process.argv[1]);"
                "const projectRoot = process.argv[2];"
                "const patchPath = process.argv[3];"
                "const noArg = am.launchStageVerifierModelPin({}, 'deepseek-harness', projectRoot);"
                "let missingPinErr = null;"
                "try { am.assertModelReplay(undefined, projectRoot, process.env); } catch (e) { missingPinErr = String(e.message || e); }"
                "const frozen = am.launchStageVerifierModelPin({"
                "  'adapter-model': 'm-static', 'adapter-provider': 'p-static', 'adapter-model-config': patchPath"
                "}, 'deepseek-harness', projectRoot);"
                "am.assertModelReplay(frozen, projectRoot, process.env);"
                "const reused = am.launchStageVerifierModelPin({}, 'deepseek-harness', projectRoot, frozen);"
                "let tamperedErr = null;"
                "try { am.assertModelReplay({ ...frozen, route_identity: '0'.repeat(64) }, projectRoot, process.env); }"
                "catch (e) { tamperedErr = String(e.message || e); }"
                "process.stdout.write(JSON.stringify({"
                "  noArg: noArg ?? null, missingPinErr, frozen, reused, tamperedErr"
                "}));"
            )
            clean_env = {k: v for k, v in os.environ.items()
                         if k not in ("DSH_SESSION_ID", "NODE_OPTIONS", "DSH_HOME", "DSH_PROFILE_DIR")}
            clean_env["DSH_HOME"] = str(dsh_home)
            clean_env["DSH_PROFILE_DIR"] = str(profile_dir)
            proc = subprocess.run(
                ["node", "-r", str(reg_ts), "-e", probe_js,
                 str(adapter_model_ts), str(ws), str(patch_file)],
                cwd=str(harness), env=clean_env, capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            got = json.loads(proc.stdout)
            self.assertIsNone(got["noArg"])
            self.assertTrue(got["missingPinErr"])
            self.assertEqual("deepseek-harness", got["frozen"]["adapter"])
            self.assertEqual("p-static", got["frozen"]["provider"])
            self.assertEqual("m-static", got["frozen"]["value"])
            self.assertEqual(str(patch_file.resolve()), got["frozen"]["config_source"])
            self.assertRegex(got["frozen"]["route_identity"], r"^[0-9a-f]{64}$")
            self.assertEqual(got["frozen"], got["reused"])
            self.assertTrue(got["tamperedErr"])
            self.assertIn("来源路由", got["tamperedErr"])

            bundle = root / "suite"
            bundle.mkdir()
            run_multi_case.write_json(bundle / "workspace-boundary.json", {"schema_version": 4, "adapter_seed": {}})
            suite = {"suite_id": "s09-probe", "bundle_root": str(bundle)}
            case = {"case": "c-dsh", "workspace": str(ws)}
            seed = run_multi_case.seed_agent_adapter(suite, case, "dsh")
            self.assertEqual("seeded", seed["status"], seed)
            self.assertEqual("deepseek-harness", seed["adapter"], seed)
            local_cfg = json.loads((ws / "framework.local.json").read_text(encoding="utf-8"))
            self.assertEqual("deepseek-harness", local_cfg.get("agent_adapter"))
            boundary = json.loads((bundle / "workspace-boundary.json").read_text(encoding="utf-8"))
            self.assertEqual("seeded", boundary["adapter_seed"]["c-dsh"]["status"])
            self.assertEqual("deepseek-harness", boundary["adapter_seed"]["c-dsh"]["adapter"])

    def test_s23_dsh_adapter_model_404_auto_capture_replay_and_config_consistency(self) -> None:
        """S23 DSH adapter-model.ts:404 工具子壳自动捕获链探针：
        真实无 apiKeyEnv 的 agent-default-model + llm-pi-ai cordis.patch.yml、合法 DSH_SESSION_ID/DSH_HOME/DSH_PROFILE_DIR、
        多帧 .jsonl.zstd 会话文件（不传 --adapter-model 等显式参数、不剥离 DSH_SESSION_ID），
        验证命中 :404 自动捕获与 64 位 hex route_identity、frozen 续调、assertModelReplay PASS/篡改拒收，
        及 test/config/test.yaml dsh-deepseek-4.1-flash-1017 与 seed_agent_adapter 一致性。"""
        if shutil.which("node") is None:
            self.skipTest("环境里没有 node")
        import os  # noqa: PLC0415
        import yaml  # noqa: PLC0415
        from ext_workspace import link_framework  # noqa: PLC0415

        cfg = yaml.safe_load((REPO_ROOT / "test" / "config" / "test.yaml").read_text(encoding="utf-8"))
        dsh_cfg = next(
            c for c in ((cfg.get("cli") or {}).get("configurations") or [])
            if c.get("id") == "dsh-deepseek-4.1-flash-1017"
        )
        self.assertEqual("dsh", dsh_cfg.get("name"))
        self.assertEqual("build", dsh_cfg.get("profile"))
        expected_provider, expected_model = str(dsh_cfg.get("model")).split("/", 1)
        self.assertEqual(("bailian", "deepseek-v4.1-flash-1017"), (expected_provider, expected_model))

        harness = REPO_ROOT / "demo" / "framework" / "harness"
        reg_ts = harness / "node_modules" / "ts-node" / "register" / "transpile-only"
        adapter_model_ts = harness / "scripts" / "utils" / "adapter-model.ts"
        self.assertTrue(adapter_model_ts.is_file())

        with tempfile.TemporaryDirectory(prefix="s23-dsh404-") as td:
            root = Path(td)
            dsh_home = root / "dsh-home"
            profile_dir = dsh_home / "profiles" / str(dsh_cfg["profile"])
            profile_dir.mkdir(parents=True)
            patch_file = profile_dir / "cordis.patch.yml"
            patch_file.write_text(
                "- id: agent-default-model\n"
                "  config:\n"
                f"    provider: {expected_provider}\n"
                f"    model: {expected_model}\n"
                "- id: llm-pi-ai\n"
                "  config:\n"
                "    providers:\n"
                f"      {expected_provider}:\n"
                "        api: openai-completions\n"
                "        baseURL: https://example.invalid/v1\n"
                "        models:\n"
                f"          - id: {expected_model}\n"
                "            contextWindow: 128000\n"
                "            input:\n"
                "              - text\n",
                encoding="utf-8",
            )

            ws = root / "ws"
            ws.mkdir(parents=True)
            link_framework(ws)
            shutil.copy2(REPO_ROOT / "demo" / "AGENTS.md", ws / "AGENTS.md")
            shutil.copytree(REPO_ROOT / "demo" / ".dsh", ws / ".dsh")

            session_id = "session-s23-404-probe"
            session_file = dsh_home / "sessions" / "default" / session_id / "session.v4.jsonl.zstd"
            session_file.parent.mkdir(parents=True)

            # 使用 Node 原生 zlib.zstdCompressSync 写入多帧（3 独立 Zstd 帧）session.v4.jsonl.zstd
            write_zstd_js = (
                "const fs = require('fs'); const zlib = require('zlib');"
                "const [outPath, sid, cwd, provider, model] = process.argv.slice(1);"
                "const frames = ["
                "  JSON.stringify({ type: 'session/header', seq: 0, data: { header: { id: sid, cwd } } }) + '\\n',"
                "  JSON.stringify({ type: 'turn/start', seq: 1, data: { turn: 1 } }) + '\\n',"
                "  JSON.stringify({ type: 'request/header', seq: 2, data: { header: { config: { model, provider } } } }) + '\\n',"
                "].map(line => zlib.zstdCompressSync(Buffer.from(line, 'utf8')));"
                "fs.writeFileSync(outPath, Buffer.concat(frames));"
            )
            mk_ses = subprocess.run(
                ["node", "-e", write_zstd_js, str(session_file), session_id, str(ws), expected_provider, expected_model],
                capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(0, mk_ses.returncode, mk_ses.stdout + mk_ses.stderr)

            probe_js = (
                "const am = require(process.argv[1]);"
                "const projectRoot = process.argv[2];"
                "const captured = am.launchStageVerifierModelPin({}, 'deepseek-harness', projectRoot);"
                "am.assertModelReplay(captured, projectRoot, process.env);"
                "const reused = am.launchStageVerifierModelPin({}, 'deepseek-harness', projectRoot, captured);"
                "let tamperedErr = null;"
                "try { am.assertModelReplay({ ...captured, route_identity: '0'.repeat(64) }, projectRoot, process.env); }"
                "catch (e) { tamperedErr = String(e.message || e); }"
                "let wrongCwdErr = null;"
                "try { am.launchStageVerifierModelPin({}, 'deepseek-harness', projectRoot + '-other'); }"
                "catch (e) { wrongCwdErr = String(e.message || e); }"
                "process.stdout.write(JSON.stringify({ captured, reused, tamperedErr, wrongCwdErr }));"
            )
            env_404 = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
            env_404["DSH_SESSION_ID"] = session_id
            env_404["DSH_HOME"] = str(dsh_home)
            env_404["DSH_PROFILE_DIR"] = str(profile_dir)
            proc = subprocess.run(
                ["node", "-r", str(reg_ts), "-e", probe_js, str(adapter_model_ts), str(ws)],
                cwd=str(harness), env=env_404, capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
            got = json.loads(proc.stdout)
            cap = got["captured"]
            self.assertEqual("deepseek-harness", cap["adapter"])
            self.assertEqual(expected_provider, cap["provider"])
            self.assertEqual(expected_model, cap["value"])
            self.assertEqual("frontend", cap["source"])
            self.assertEqual(str(patch_file.resolve()), cap["config_source"])
            self.assertRegex(cap["route_identity"], r"^[0-9a-f]{64}$")
            self.assertEqual(cap, got["reused"])
            self.assertTrue(got["tamperedErr"])
            self.assertIn("来源路由", got["tamperedErr"])
            self.assertTrue(got["wrongCwdErr"])
            self.assertIn("session", got["wrongCwdErr"])

            # 核对 test.yaml 配置与 seed_agent_adapter 一致性
            bundle = root / "suite"
            bundle.mkdir()
            run_multi_case.write_json(bundle / "workspace-boundary.json", {"schema_version": 4, "adapter_seed": {}})
            suite = {"suite_id": "s23-probe", "bundle_root": str(bundle)}
            case = {"case": "c-dsh-404", "workspace": str(ws)}
            seed = run_multi_case.seed_agent_adapter(suite, case, dsh_cfg["name"])
            self.assertEqual("seeded", seed["status"], seed)
            self.assertEqual("deepseek-harness", seed["adapter"], seed)
            local_cfg = json.loads((ws / "framework.local.json").read_text(encoding="utf-8"))
            self.assertEqual("deepseek-harness", local_cfg.get("agent_adapter"))
            boundary = json.loads((bundle / "workspace-boundary.json").read_text(encoding="utf-8"))
            self.assertEqual("deepseek-harness", boundary["adapter_seed"]["c-dsh-404"]["adapter"])


if __name__ == "__main__":
    unittest.main()
