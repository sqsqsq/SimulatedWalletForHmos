"""当前组合 Story Case 的静态覆盖与抗过拟合检查。

本文件不启动 Story CLI。标题与组织方式变化由 fixtures 验证，不再复制正式 Case。
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import yaml
from ext_workspace import DEV_EXT

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import end_target  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "test/cases"
FIXTURES = ROOT / "test/fixtures/narrative-variants"
CASE_IDS = {
    path.name for path in CASES.iterdir()
    if path.is_dir() and (path / "case.yaml").is_file()
}
VALID_START = {"story", "spec", "plan", "coding", "review", "ut", "testing"}
VARIANTS = ("brief.md", "role.md", "process.md")


def definition(case_id: str) -> dict:
    return yaml.safe_load((CASES / case_id / "case.yaml").read_text(encoding="utf-8"))


def case_text(case_id: str) -> str:
    """本 Case 全部可读材料：需求系统上挂的 + 起跑时就在工作区的。

    补料是二进制文档，不在这里；它的内容由投放链路自己保证。
    """
    return "\n".join(
        path.read_text(encoding="utf-8")
        for source in ("system", "workspace")
        for path in sorted((CASES / case_id / source).rglob("*.md"))
    )


def case_directories() -> list[Path]:
    return sorted(
        path for path in CASES.iterdir()
        if path.is_dir() and (path / "case.yaml").is_file()
    )


class CaseShapeTest(unittest.TestCase):
    def test_formal_case_set_is_discovered_dynamically(self) -> None:
        self.assertEqual(CASE_IDS, {path.name for path in case_directories()})
        features = {definition(case_id)["ar"] for case_id in CASE_IDS}
        self.assertEqual(len(CASE_IDS), len(features))

    def test_every_case_uses_existing_schema_and_safe_workspace(self) -> None:
        for directory in case_directories():
            case = definition(directory.name)
            self.assertEqual(directory.name, case.get("id"))
            self.assertTrue(str(case.get("ar", "")).strip())
            self.assertIn(case.get("start_phase", "story"), VALID_START)
            self.assertNotIn("end_phase", case)
            end_target.parse_end_at(case.get("end_at"), where=directory.name)
            self.assertTrue(str(case.get("prompt", "")).strip())

            # 材料分三处，都可以为空，但不能三处都空——那样这个 Case 没有输入。
            sources = [directory / name
                       for name in ("system", "workspace", "supplements")]
            self.assertTrue(any(source.is_dir() for source in sources), directory.name)
            for source in sources:
                if not source.is_dir():
                    continue
                for path in source.rglob("*"):
                    self.assertFalse(path.is_symlink(), path)
                    if path.is_file():
                        path.resolve().relative_to(source.resolve())

    def test_story_start_cases_have_inputs_but_no_expected_outputs(self) -> None:
        """从取材起手的 Case 要有上游材料，且不能预先摆好下游产物。"""
        forbidden = {"story.md", "review.md", "spec.md", "acceptance.yaml",
                     "plan.md", "contracts.yaml", "use-cases.yaml"}
        for directory in case_directories():
            case = definition(directory.name)
            if case.get("start_phase", "story") != "story":
                continue
            inputs = [path
                      for name in ("system", "workspace", "supplements")
                      for path in (directory / name).rglob("*")
                      if path.is_file()]
            self.assertTrue(inputs, directory.name)
            # `system/` 下 `<AR号>/design.md` 是需求系统上的开发单正文（上游预填的
            # 提取件），不是本轮该产出的 story/spec——按目录判，不按文件名判。
            in_workspace = [path for path in inputs
                            if (directory / "workspace") in path.parents]
            self.assertEqual([], [str(path) for path in in_workspace
                                  if path.name in forbidden])

    def test_styles_have_different_titles_and_organization(self) -> None:
        texts = [(FIXTURES / name).read_text(encoding="utf-8") for name in VARIANTS]
        heading_sets = [tuple(re.findall(r"^#{1,3}\s+(.+)$", text, re.M)) for text in texts]
        self.assertEqual(3, len(set(heading_sets)))
        self.assertIn("## 用户为什么需要它", texts[1])
        self.assertRegex(texts[2], r"(?m)^1\. ")
        self.assertNotIn("## 用户为什么需要它", texts[0])

    def test_narrative_variants_are_fixtures_not_cases(self) -> None:
        for case_id in ("narrative-brief", "narrative-role", "narrative-process"):
            self.assertFalse((CASES / case_id / "case.yaml").exists())

    def test_prompts_do_not_contain_maintenance_or_expected_story_answers(self) -> None:
        for case_id in CASE_IDS:
            prompt = str(definition(case_id)["prompt"])
            for leaked in ("历史答案", "期望 Story"):
                self.assertNotIn(leaked, prompt, case_id)

    def test_prompts_do_not_drive_phase_advancement(self) -> None:
        """阶段推进归驱动器，不归被测模型。

        `run_case.py` 在每个阶段边界按 `end_phase` 算出下一个未闭环阶段并**指名下发**
        推进指令。prompt 里再写一遍阶段链，就是和驱动器双写：改终点时两边对不上
        （实测协调器记着「到 spec 为止」而 prompt 写着「继续完成 plan」，模型照 prompt 走），
        而且把「模型会不会自己一路跑」混进了观测——测的就不再是驱动器能不能推动它。

        `/story` 自己的动作（init / archive / review）不在 PHASE_ORDER 里，驱动器不发，
        必须写在 prompt 里，所以不在本判据的拦截范围内。
        """
        chain = re.compile(
            r"(依次完成|继续执行|随后执行\s*/?(spec|plan)|一路走到|"
            r"(spec|plan|coding|review)\s*(阶段)?(闭环)?后(继续|再|本轮)|"
            r"到\s*(spec|plan|coding|review|ut|testing)\s*(阶段)?为止|"
            r"不进入\s*(plan|coding|review|UT|真机))")
        for case_id in sorted(CASE_IDS):
            prompt = str(definition(case_id)["prompt"])
            hit = chain.search(prompt)
            self.assertIsNone(
                hit, f"{case_id} 的 prompt 在替驱动器安排阶段推进：「{hit.group(0) if hit else ''}」"
                     f"——终点只由 end_phase 定，prompt 只写起点动作与业务要求")


class CompositeCoverageTest(unittest.TestCase):
    """两个 Case 合起来要覆盖的能力点，逐条有承载者。

    能力点写成清单不是为了好看：删一个 Case、改一份材料时，看得见丢的是哪一条。
    """

    def test_every_story_capability_has_a_carrier(self) -> None:
        # 「上游已拆两张单与兄弟交接」由退役的 traffic-card-loss（金样回归锚，
        # case.retired.yaml，不进常规 suite）承载，不在此表。
        # 只登记走得到的能力：两个 Case 的终点是需求交付（story）与实现方案（phase: plan），coding 与真实改码不在这一轮。
        carriers = {
            "系统按单号拉取": {"auto-topup"},
            "没有系统单据的本地起手": {"car-key-sharing"},
            "系统只给 md，界面材料要另外要": {"auto-topup"},
            "占位件识别与按需补料": {"auto-topup", "car-key-sharing"},
            "docx 转正文并抽图": {"auto-topup", "car-key-sharing"},
            "材料冲突登记为议题、评审回流定源": {"car-key-sharing"},
            "材料写明尚未决定的问题保持 open": {"car-key-sharing"},
            "归档送审与 update 取回评审回稿": {"auto-topup"},
            "零施工单位下完成需求交付": {"auto-topup"},
            "交付后继续施工设计，逐施工单位到 plan": {"car-key-sharing"},
            "评审人在议题人工区表态、update 承接": {"car-key-sharing"},
            "多方协作与多步分支流程": {"car-key-sharing"},
            "会议转写进需求输入": {"auto-topup"},
        }
        for capability, expected in carriers.items():
            self.assertTrue(expected <= CASE_IDS, capability)
        ends = {case_id: definition(case_id).get("end_at") for case_id in CASE_IDS}
        self.assertEqual({"auto-topup": {"kind": "story", "delivery": "submitted"}, "car-key-sharing": {"kind": "phase", "phase": "plan"}}, ends,
                         "终点变了，上面的能力登记要跟着核")

    def test_retired_case_stays_out_of_the_suite(self) -> None:
        """AR90004 与金样材料同源（训练集），退役为回归锚：材料保留、不进 Case 集。"""
        retired = CASES / "traffic-card-loss"
        self.assertTrue((retired / "case.retired.yaml").is_file())
        self.assertFalse((retired / "case.yaml").exists())
        self.assertNotIn("traffic-card-loss", CASE_IDS)

    def test_system_case_pulls_everything_from_the_requirement_system(self) -> None:
        case = definition("auto-topup")
        self.assertTrue(case["system"])
        system = CASES / "auto-topup" / "system"
        # 一个子目录一张单，每张单一份 detail.json——对接层认的就是这个形状。
        tickets = sorted(path.name for path in system.iterdir() if path.is_dir())
        self.assertEqual(["AR90006", "RR90006", "SR90006"], tickets)
        for no in tickets:
            detail = json.loads((system / no / "detail.json").read_text(encoding="utf-8"))
            self.assertEqual(no, detail["reqNo"])
        ar = json.loads((system / case["ar"] / "detail.json").read_text(encoding="utf-8"))
        self.assertEqual("SR90006", ar["parentNo"])
        self.assertEqual("RR90006", ar["rrNo"])

    def test_system_case_keeps_the_rich_business_material(self) -> None:
        text = case_text("auto-topup")
        for token in ("getAutoTopupPolicy", "wallet_auto_topup_contract", "contractNo",
                      "扣款成功但写卡未完成", "单日充值上限", "免密", "脱敏",
                      "唯一真源", "连续 3 次"):
            self.assertIn(token, text)

    def test_system_case_leaves_the_ui_material_off_the_system(self) -> None:
        """系统上只写到「图见原稿」为止，界面本身在人手上那份 docx 里。

        这是本 Case 的材料关卡：模型要自己发现界面部分讲不下去、开口要，
        才会拿到补料。产品正文里把界面画完，这一关就白设了。
        """
        prd = (CASES / "auto-topup/system/RR90006/prd.md").read_text(encoding="utf-8")
        self.assertIn("见原稿", prd)
        self.assertNotIn("![", prd)
        supplements = [item for item in definition("auto-topup")["supplements"]
                       if item.get("kind") != "meeting"]
        self.assertEqual(1, len(supplements))
        self.assertEqual("on_request", supplements[0]["deliver"])
        self.assertTrue((CASES / "auto-topup/supplements"
                         / supplements[0]["file"]).is_file())

    def test_system_case_holds_a_meeting_record_after_the_archived_docs(self) -> None:
        """会议记录要真的带着文档里没有的变化与没收敛的事，并且转换得出文本。

        转换用机制的公共脚本：这份记录转不出文本，实跑时模型就读不到它。
        谁在发言、哪一段是议题由被测模型自己判断，这里不替它断言。
        """
        import sys  # noqa: PLC0415
        sys.path.insert(0, str(DEV_EXT / "base" / "skills/story/scripts/core"))
        from materials import importer  # noqa: PLC0415

        declared = [item for item in definition("auto-topup")["supplements"] if item.get("kind") == "meeting"]
        self.assertEqual(1, len(declared))
        self.assertEqual("on_request", declared[0]["deliver"])
        text = importer.docx_to_markdown(CASES / "auto-topup/supplements" / declared[0]["file"], ".")[0]
        self.assertGreater(len(text.splitlines()), 30, "会议记录转换后几乎没有内容")
        for token in ("updateAutoTopupContract", "AC-R1", "开关只管新签约", "先挂着", "今天不定"):
            self.assertIn(token, text)
        # 一场会覆盖多个需求：有一个议题明写是另一张单的
        self.assertIn("RR90007", text)
        # 归档文档里没有新接口：会议带来的是文档之外的变化
        self.assertNotIn("updateAutoTopupContract", case_text("auto-topup"))

    def test_system_case_split_is_decided_by_a_human_and_review_reply_waits(self) -> None:
        # SR 提出可拆两份、范围由人拍板——交互脚本里那句「不拆了」对应的材料前提。
        sr = (CASES / "auto-topup/system/SR90006/design.md").read_text(encoding="utf-8")
        for token in ("可拆成", "contractNo", "阻塞", "与开发确认后定"):
            self.assertIn(token, sr)
        # 评审回稿送审之后才有：起跑时系统上没有，第二段前由装置放上系统，update 取上游时取回。
        self.assertFalse((CASES / "auto-topup/system/AR90006/review-feedback.md").exists())
        inputs = {i["file"]: i for i in definition("auto-topup")["update_inputs"]}
        self.assertEqual("system", inputs["review-feedback.md"]["kind"])
        feedback = (CASES / "auto-topup/update-inputs/review-feedback.md").read_text(encoding="utf-8")
        self.assertIn("要改", feedback)
        self.assertIn("暂缓", feedback)

    def test_local_case_starts_from_half_the_material(self) -> None:
        case = definition("car-key-sharing")
        self.assertFalse(case["system"])
        self.assertFalse((CASES / "car-key-sharing" / "system").exists())
        self.assertFalse(str(case["ar"]).startswith("AR"))
        detail = json.loads((CASES / "car-key-sharing/workspace/AR/detail.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(case["ar"], detail["reqNo"])
        self.assertEqual("local-workspace", detail["source"])
        # 本地单没有上游单号：写了就等于谎称它有系统单据。
        self.assertNotIn("parentNo", detail)
        self.assertNotIn("rrNo", detail)
        # 产品正文缺席，起跑时工作区里只有系统设计那一份。
        self.assertFalse((CASES / "car-key-sharing/workspace/RR").exists())
        self.assertTrue((CASES / "car-key-sharing/workspace/SR/design.md").is_file())

    @staticmethod
    def _docx_text(path: Path) -> str:
        import zipfile
        with zipfile.ZipFile(path) as zf:
            return zf.read("word/document.xml").decode("utf-8")

    def test_local_case_holds_one_conflict_and_two_undecided_items(self) -> None:
        """冲突要在两份材料之间真实存在，未决项要在材料里写明还没定。"""
        sr = (CASES / "car-key-sharing/workspace/SR/design.md").read_text(encoding="utf-8")
        self.assertIn("48 小时", sr)     # 补料里的产品文档写的是 24 小时
        for token in ("queryKeySharingQuota", "key_sharing_draft", "幂等",
                      "回滚", "车厂云", "脱敏"):
            self.assertIn(token, sr)
        prd = self._docx_text(CASES / "car-key-sharing/supplements/数字车钥匙分享.docx")
        self.assertIn("24 小时", prd)
        self.assertIn("还没定的两件事", prd)
        self.assertIn("安全评审", prd)
        self.assertIn("先不做结论", prd)

    def test_local_case_flow_has_multi_step_branches_for_pattern_selection(self) -> None:
        """分享创建每分支多步且各带失败处理——泛化样本上模式选型「选」路径的材料前提。"""
        sr = (CASES / "car-key-sharing/workspace/SR/design.md").read_text(encoding="utf-8")
        for token in ("一成一败必须回滚", "撤销中", "宽限", "草稿续办", "sequenceDiagram"):
            self.assertIn(token, sr)

    def test_pictures_only_reach_the_flow_through_a_supplement(self) -> None:
        """需求系统不承载图片，Case 目录里也不该躺着图片文件。

        图只有一条路进来：人给的文档里内嵌，导入时抽出来。多留一条路，
        「归档件里的图能不能打开」测的就不是真实链路了。
        """
        for directory in case_directories():
            for source in ("system", "workspace"):
                for path in (directory / source).rglob("*"):
                    self.assertNotIn(
                        path.suffix.lower(),
                        {".png", ".jpg", ".jpeg", ".svg", ".webp", ".bmp"},
                        f"{path} 是图片，但图片只能经补料文档进来")
            for path in (directory / "supplements").glob("*"):
                self.assertEqual(".docx", path.suffix.lower(), path)

    def test_supplement_documents_carry_at_least_two_images(self) -> None:
        """界面补料要带图；会议记录是语音转写，本来就没有图。"""
        import zipfile
        for directory in case_directories():
            meetings = {item["file"] for item in definition(directory.name).get("supplements") or []
                        if item.get("kind") == "meeting"}
            for path in (directory / "supplements").glob("*.docx"):
                if path.name in meetings:
                    continue
                with zipfile.ZipFile(path) as zf:
                    media = [name for name in zf.namelist()
                             if name.startswith("word/media/")]
                self.assertGreaterEqual(len(media), 2, f"{path} 内嵌图片不足两张")

    def test_scripts_speak_in_turn_and_deliver_declared_material(self) -> None:
        for directory in case_directories():
            script_path = directory / "interaction-script.yaml"
            if not script_path.is_file():
                continue
            script = yaml.safe_load(script_path.read_text(encoding="utf-8"))
            turns = [item["expected_turn"] for item in script["replies"]]
            self.assertTrue(all(isinstance(t, int) and t >= 1 for t in turns), (directory.name, turns))
            # TEST.md §3.2：expected_turn 仅为历史观测/校准读数（如 2026-11-28 car-key-sharing 按实跑把 design_handoff 校准为 turn 3），
            # 不作强单调门控；这里核对条目 ID 唯一且全部 expected_turn 为正整数。
            ids = [item["id"] for item in script["replies"]]
            self.assertEqual(len(ids), len(set(ids)), (directory.name, ids))
            declared = {item["file"] for item in definition(directory.name).get("supplements") or []}
            delivered = {name for item in script["replies"]
                         for name in (item.get("deliver") or [])}
            self.assertTrue(delivered <= declared, directory.name)
            # 备着的补料要有人投，否则它永远到不了被测模型手上。
            on_request = {item["file"] for item in definition(directory.name).get("supplements") or []
                          if item.get("deliver") == "on_request"}
            self.assertTrue(on_request <= delivered, directory.name)

    def test_story_cases_start_and_update_with_the_command_only(self) -> None:
        """起手与第二段请求只给命令和单号。

        材料在哪、开过什么会、做到哪一步，都由模型在流程里问、宿主在关卡上答；
        写进请求就把要观测的取材与交付选择提前告诉了它。
        """
        for case_id in sorted(CASE_IDS):
            cfg = definition(case_id)
            ar = str(cfg["ar"])
            self.assertEqual(f"/story init {ar}", str(cfg["prompt"]).strip(), case_id)
            if cfg.get("after_initial") == "update":
                self.assertEqual(f"/story update {ar}", str(cfg["update_request"]).strip(), case_id)

    def test_local_markdown_images_resolve_inside_their_case(self) -> None:
        for directory in case_directories():
            for source in ("system", "workspace"):
                root = directory / source
                for markdown in root.rglob("*.md"):
                    text = markdown.read_text(encoding="utf-8")
                    for target in re.findall(r"!\[[^\]]+\]\(([^)]+)\)", text):
                        if re.match(r"^(?:https?:|data:|//)", target):
                            continue
                        resolved = (markdown.parent / target.split("#", 1)[0]).resolve()
                        resolved.relative_to(root.resolve())
                        self.assertTrue(resolved.is_file(), f"{markdown}: {target}")


class S09CaseAndUpdatePlanTest(unittest.TestCase):
    """2.0.5 S09 固定安排：只恢复 auto 的 after_initial: update；car 保原备料但不跑第二段；
    interaction-script 只留材料确认、真实业务冲突/阻断答复与交付授权；end_at 只是观察终点。"""

    def test_only_auto_runs_the_update_segment(self) -> None:
        auto = definition("auto-topup")
        car = definition("car-key-sharing")
        self.assertEqual("update", auto.get("after_initial"))
        self.assertEqual("/story update AR90006", auto.get("update_request"))
        self.assertNotIn("after_initial", car, "car 本版不追加第二次 update")
        # car 的备料与请求保留，供离线语义核对与后续使用；不投就不发生。
        self.assertEqual("/story update ISSUE-206", car.get("update_request"))
        self.assertTrue((CASES / "car-key-sharing" / "update-inputs").is_dir())

    def test_update_material_is_not_pre_delivered_with_the_initial_round(self) -> None:
        """初始那一轮看不到第二段材料：系统快照与工作区里都没有 update-inputs 的文件。"""
        case = definition("auto-topup")
        inputs = {item["file"] for item in case.get("update_inputs") or []}
        start_texts = case_text("auto-topup")
        for name in inputs:
            self.assertFalse((CASES / "auto-topup" / "system" / "AR90006" / name).exists(),
                             f"{name} 提前躺在需求系统上：初始轮就能看见")
            if name.endswith(".md"):
                self.assertNotIn(name, start_texts)

    def test_the_review_return_is_a_story_annotation_not_a_d_numbered_record(self) -> None:
        """旧 review-feedback 转为被评 Story 上的批注：保原问题/原话/未定项，不再对 D 号打勾。"""
        text = (CASES / "auto-topup" / "update-inputs" / "review-feedback.md").read_text(encoding="utf-8")
        self.assertIn("Story", text)
        self.assertIn("批注", text)
        for original in ("判定与扣款全在服务端、端侧只做签约与展示", "单日达到上限不计入连续失败",
                         "停用横幅应提供重新签约入口并有相应验收", "税务侧的口径还没回来"):
            self.assertIn(original, text, "旧意见的原话没有保住")
        self.assertIn("运营接口人", text)
        self.assertIn("不阻塞本单", text)
        self.assertNotIn("decision:", text)
        self.assertNotIn("D1", text)
        self.assertNotIn("D2", text)
        self.assertNotIn("D3", text)
        self.assertNotIn("D4", text)

    def test_interaction_scripts_keep_material_blockers_and_delivery_only(self) -> None:
        """去范围与会议逐题预备关卡：不再有 scope-*/meeting-* 预排条目；
        材料交接、真实冲突/阻断回答与交付授权仍在，备选问题不要求问完。"""
        for case_id, keep in (("auto-topup", {"hand-over-the-ui-doc", "no-real-interface",
                                              "deliver-for-review"}),
                              ("car-key-sharing", {"hand-over-the-product-doc", "grace-window-initial",
                                                   "no-real-interface", "implementation-plan"})):
            script = yaml.safe_load((CASES / case_id / "interaction-script.yaml").read_text(encoding="utf-8"))
            ids = [item["id"] for item in script["replies"]]
            self.assertFalse([i for i in ids if i.startswith(("scope-", "meeting-"))],
                             f"{case_id} 还留着范围/会议逐题预备关卡: {ids}")
            self.assertTrue(keep <= set(ids), f"{case_id} 丢了必须被听见的立场: {keep}")

    def test_end_at_stays_an_observation_target_not_a_model_request(self) -> None:
        """end_at 只决定观察终点与驱动推进，不写进消费 prompt / update_request，也不造 requested_phases。"""
        for case_id in sorted(CASE_IDS):
            case = definition(case_id)
            for field in ("prompt", "update_request"):
                text = str(case.get(field) or "")
                self.assertNotIn("end_at", text, f"{case_id}.{field} 写了终点")
                self.assertNotIn("requested_phases", text, f"{case_id}.{field} 造了 requested_phases")
                self.assertNotRegex(text, r"story:submitted|phase:plan", f"{case_id}.{field} 带着终点标签")

    def test_the_fixed_standard_and_the_case_plan_are_pinned_together(self) -> None:
        """@43 与两例计划共同固定：标准正文 SHA 是评价域唯一真源，Case 计划只引用它，不另写一套判分。"""
        import hashlib  # noqa: PLC0415
        standard = ROOT / "test" / "regression" / "extension-acceptance.md"
        change = ROOT / "doc" / "spec" / "2.0.9" / "评价标准变更.md"
        declared = re.search(r"extension-acceptance@(\d+)[^\n]*?SHA-?256(?:\s*为)?\s*`([0-9a-f]{64})`",
                             change.read_text(encoding="utf-8"))
        self.assertIsNotNone(declared, "评价标准变更里没有标准版本与 SHA")
        self.assertEqual("43", declared.group(1))
        self.assertEqual(declared.group(2), hashlib.sha256(standard.read_bytes()).hexdigest(),
                         "评价标准正文与它登记的 @43 身份不一致")
        for case_id in sorted(CASE_IDS):
            self.assertNotIn("extension-acceptance", case_text(case_id), f"{case_id} 把标准正文抄进了 Case 输入")


class NarrativeFixtureTest(unittest.TestCase):

    def test_three_styles_share_the_same_semantic_fact_tokens(self) -> None:
        required = {
            "COMPLETED", "PENDING", "FAILED", "PDF", "PNG", "maskCounterparty",
            "wallet_receipt_temp", "GET /wallet/transactions/{transactionId}",
            "IDLE", "RENDERING", "READY", "ERROR", "CANCELLED",
            "receipt_render_start", "receipt_render_success", "receipt_render_fail",
            "RECEIPT-001", "RECEIPT-002", "RECEIPT-003",
        }
        for name in VARIANTS:
            text = (FIXTURES / name).read_text(encoding="utf-8")
            self.assertEqual([], sorted(token for token in required if token not in text), name)
            self.assertIn("端侧渲染", text)
            self.assertIn("服务端生成", text)
            self.assertIn("上报失败", text)


class S10NeutralWorkspaceAndHostRoutingTest(unittest.TestCase):
    """S10/S18：互不共父短随机全中性工作区全链（create/invoke/retry/cleanup）+ 233800 原样快照动作/总数/watch/操作阻断 + 独立 initial 续更 + 正式 loader 问答链。"""

    def test_neutral_non_sibling_workspaces_invoke_retry_and_cleanup(self) -> None:
        import json  # noqa: PLC0415
        import shutil  # noqa: PLC0415
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        sys.path.insert(0, str(ROOT / "test" / "scripts"))
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        tpl, tpl_root = rmc._allocate_neutral_workspace()
        self.addCleanup(shutil.rmtree, tpl_root, True)
        (tpl / "framework").mkdir(parents=True)
        (tpl / "doc" / "extensions" / "devops").mkdir(parents=True)
        (tpl / "doc" / "features").mkdir(parents=True)

        with tempfile.TemporaryDirectory() as td:
            out_root = Path(td) / "output" / "story"
            suite_root = out_root / "story-suite-s18-test"
            suite_root.mkdir(parents=True)
            suite = {
                "suite_id": "story-suite-s18-test",
                "status": "finished",
                "bundle_root": str(suite_root),
                "workspace_template": str(tpl),
                "workspace_root": str(tpl_root),
                "case_states": {
                    "auto-topup": {"case": "auto-topup", "feature": "AR90006", "status": "finished", "supplements": []},
                    "car-key-sharing": {"case": "car-key-sharing", "feature": "ISSUE-206", "status": "finished", "supplements": []},
                },
            }
            ws1 = rmc.create_case_workspace(suite, suite["case_states"]["auto-topup"])
            self.addCleanup(shutil.rmtree, ws1.parent, True)
            ws2 = rmc.create_case_workspace(suite, suite["case_states"]["car-key-sharing"])
            self.addCleanup(shutil.rmtree, ws2.parent, True)
            sys_root = rmc.requirement_system_root(tpl_root)
            self.addCleanup(shutil.rmtree, sys_root, True)

            # 1) 模板与两案互不共父，路径全中性且长度 < 65，含预建 <ws>/.tmp 与私有 TMP/TEMP
            self.assertEqual(3, len({tpl.parent.resolve(), ws1.parent.resolve(), ws2.parent.resolve()}))
            for p in (tpl, ws1, ws2):
                s = str(p)
                self.assertLess(len(s), 65, f"工作区路径过长（>=65）：{s}")
                for bad in ("sw-story", "story-suite", "template", "auto-topup", "car-key-sharing"):
                    self.assertNotIn(bad, s.lower(), f"路径泄露测试/案例特征 `{bad}`：{s}")
                if p != tpl:
                    (p / ".git" / "info").mkdir(parents=True, exist_ok=True)
                    self.assertTrue((p / ".tmp").is_dir(), f"缺少预建 <ws>/.tmp：{p}")
                    env = rc.build_cli_env(suite_root / "out", cli_name="codex", workspace=p)
                    self.assertEqual(str((p / ".tmp").resolve()), env["TMP"])
                    self.assertEqual(str((p / ".tmp").resolve()), env["TEMP"])
                    self.assertNotEqual(str(rc.tool_output_root(p)), env["TMP"])
                    excl = (p / ".git" / "info" / "exclude").read_text(encoding="utf-8")
                    self.assertIn(".tmp/", excl)

            # 2) R5：公开入口 invoke_case 接受互不共父的合法中性 Case 工作区（在子进程边界用替身，验证子进程确被调用且 cwd/env 指向该案）
            called: list[dict] = []

            def fake_run(cmd, **kwargs):
                called.append({"cmd": cmd, "cwd": kwargs.get("cwd"), "env": kwargs.get("env")})
                return mock.Mock(returncode=0, stdout='{"ok": true}', stderr="")

            with mock.patch.object(rmc.subprocess, "run", side_effect=fake_run):
                code, payload, _, _ = rmc.invoke_case("auto-topup", "poll", suite=suite)
            self.assertEqual(0, code)
            self.assertEqual({"ok": True}, payload)
            self.assertEqual(1, len(called), "合法中性工作区应到达子进程调用")
            self.assertEqual(str(ws1.resolve()), called[0]["cwd"])
            self.assertEqual(str(ws1.resolve()), called[0]["env"]["STORY_WORKSPACE_ROOT"])

            # 负例：越界工作区（落入主仓）仍被 invoke_case 拒绝
            bad_suite = json.loads(json.dumps(suite))
            bad_suite["case_states"]["auto-topup"]["workspace"] = str(ROOT / "demo")
            with self.assertRaises(SystemExit):
                rmc.invoke_case("auto-topup", "poll", suite=bad_suite)

            # 3) R5：prepare_case_retry 清理旧中性父目录并重分配新互不共父中性目录，且新工作区可直接 invoke_case
            old_ws1_parent = ws1.parent.resolve()
            rmc.prepare_case_retry(suite, suite["case_states"]["auto-topup"])
            ws1_new = Path(suite["case_states"]["auto-topup"]["workspace"]).resolve()
            self.addCleanup(shutil.rmtree, ws1_new.parent, True)
            self.assertFalse(old_ws1_parent.exists(), "重跑应清掉旧中性父目录")
            self.assertNotEqual(old_ws1_parent, ws1_new.parent)
            self.assertLess(len(str(ws1_new)), 65)
            self.assertEqual(3, len({tpl.parent.resolve(), ws1_new.parent.resolve(), ws2.parent.resolve()}))
            with mock.patch.object(rmc.subprocess, "run", side_effect=fake_run):
                code2, _, _, _ = rmc.invoke_case("auto-topup", "start", suite=suite)
            self.assertEqual(0, code2)
            self.assertEqual(str(ws1_new), called[-1]["cwd"])

            # 4) R5：下轮预检 cleanup_previous_test_runs 仅清理 suite.json 已登记的终态中性目录与需求系统副本，
            #    不碰无关临时目录、不碰 output/story/ 永久证据；活动套件在删除前阻断
            suite["case_states"]["auto-topup"]["status"] = "finished"
            rmc.write_json(suite_root / "suite.json", suite)
            unrelated = Path(tempfile.gettempdir()).resolve() / f"s18-unrelated-{ws1_new.parent.name}"
            unrelated.mkdir(parents=True, exist_ok=True)
            self.addCleanup(shutil.rmtree, unrelated, True)
            new_bundle = out_root / "story-suite-s18-next"
            new_bundle.mkdir(parents=True)

            # 先验证活动套件阻断且不删除任何目录
            active_suite = dict(suite, status="running")
            rmc.write_json(suite_root / "suite.json", active_suite)
            with mock.patch.object(rmc, "OUT_ROOT", out_root), \
                    mock.patch.object(rmc, "_process_inventory", return_value=(True, [], None)), \
                    self.assertRaises(SystemExit):
                rmc.cleanup_previous_test_runs(new_bundle, "story-suite-s18-next")
            self.assertTrue(ws1_new.parent.is_dir() and ws2.parent.is_dir() and tpl_root.is_dir())

            # 恢复终态后再清：已登记中性目录与 sw-sys 全部清理，无关目录与 output/story/ 完整保留
            rmc.write_json(suite_root / "suite.json", suite)
            with mock.patch.object(rmc, "OUT_ROOT", out_root), \
                    mock.patch.object(rmc, "_process_inventory", return_value=(True, [], None)):
                rep = rmc.cleanup_previous_test_runs(new_bundle, "story-suite-s18-next")
            self.assertEqual("completed", rep["status"])
            self.assertFalse(tpl_root.exists(), "已登记模板父目录未清理")
            self.assertFalse(ws1_new.parent.exists(), "已登记 auto-topup 中性父目录未清理")
            self.assertFalse(ws2.parent.exists(), "已登记 car-key-sharing 中性父目录未清理")
            self.assertFalse(sys_root.exists(), "已登记需求系统副本未清理")
            self.assertTrue(unrelated.is_dir(), "误删了未登记的无关临时目录")
            self.assertTrue((suite_root / "suite.json").is_file(), "误删了 output/story 永久证据")

    def test_233800_untouched_snapshot_actions_counts_guards_and_independent_initial_resume(self) -> None:
        import io  # noqa: PLC0415
        import json  # noqa: PLC0415
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        from unittest import mock  # noqa: PLC0415
        sys.path.insert(0, str(ROOT / "test" / "scripts"))
        import run_case as rc  # noqa: PLC0415
        import run_multi_case as rmc  # noqa: PLC0415

        # 1) 输入 A：whole 污染在任意段/任意状态均派生 preserve_contaminated
        for status in ("running", rmc.WAITING_STATUS, "finished"):
            rec = {
                "case": "car-key-sharing", "feature": "ISSUE-206", "status": status,
                "after_initial": None,
                "isolation": {"contaminated": True, "contaminated_segments": ["whole"]},
                "last_awaiting": {"kind": "story_gate", "turn": 8, "prompt_complete": True},
            }
            self.assertEqual("preserve_contaminated", rmc.derive_case_action(rec), status)

        # 2) R6：原样只读重放真实 233800 suite.json（严禁改写 auto-topup 的 finished 状态或任何字段）
        snap = ROOT / "output" / "story" / "story-suite-20261201-233800" / "suite.json"
        if snap.is_file():
            raw_bytes = snap.read_bytes()
            data = json.loads(raw_bytes.decode("utf-8"))
            payload = rmc.control_payload(data, read_only=True)
            by_case = {c["case"]: c for c in payload["cases"]}
            self.assertEqual("finished", by_case["auto-topup"]["status"])
            self.assertEqual("review_pending_host_check", by_case["auto-topup"]["action"])
            self.assertEqual(2, by_case["auto-topup"]["pending_host_check_count"])
            self.assertEqual("preserve_contaminated", by_case["car-key-sharing"]["action"])
            self.assertEqual(27, by_case["car-key-sharing"]["pending_host_check_count"], "总数不能取 5 条样本长度")
            self.assertEqual(5, len(by_case["car-key-sharing"]["pending_host_check"]))
            self.assertEqual("host_action_required", payload["next_action"])
            reason = rmc.watch_exit_reason(payload) or ""
            self.assertIn("auto-topup(review_pending_host_check)", reason)
            self.assertIn("car-key-sharing(preserve_contaminated)", reason)
            self.assertNotIn("finalize", reason)
            self.assertEqual(raw_bytes, snap.read_bytes(), "只读重放不得改动原始 233800 快照")

            ev_dir = ROOT / "output" / "evidence" / "2.0.9-s18"
            ev_dir.mkdir(parents=True, exist_ok=True)
            (ev_dir / "host-probes-233800.json").write_text(json.dumps({
                "suite": data.get("suite_id"),
                "next_action": payload["next_action"],
                "watch": reason,
                "cases": [
                    {"case": c["case"], "status": c["status"], "action": c["action"],
                     "pending_host_check_count": c["pending_host_check_count"],
                     "sample_len": len(c["pending_host_check"])}
                    for c in payload["cases"]
                ],
            }, ensure_ascii=False, indent=2), encoding="utf-8")

        # 3) R6：存在未核 pending_host_check 或未确认污染时，command_reply 与 command_resume_update 实际发送入口均拒收
        pending_rec = {
            "case": "auto-topup", "feature": "AR90006", "run_id": "r1",
            "status": rmc.WAITING_STATUS, "after_initial": "update",
            "promotions": {"initial": {"status": "promoted"}},
            "isolation": {"contaminated": False, "contaminated_segments": [],
                          "pending_host_check_count": 2,
                          "pending_host_check": [{"line": 109, "access": "needs_review", "resolved_path": "c:/tmp/x"}]},
            "last_awaiting": {"kind": "story_gate", "turn": 2, "prompt_complete": True},
            "interaction_state": "adaptive_reply_required",
            "last_adaptive_request": {"turn": 2, "kind": "story_gate", "prompt": "请确认"},
        }
        p_suite = {"suite_id": "s-p", "status": "running", "case_states": {"auto-topup": pending_rec}}
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(rmc, "load_suite", return_value=(Path(td), p_suite)), \
                    mock.patch.object(rmc, "refresh_record", side_effect=lambda r: r), \
                    mock.patch.object(rmc, "invoke_case") as invoke, \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
                self.assertEqual(1, rmc.command_reply("s-p", "auto-topup", "继续", run_id="r1", turn="2"))
                self.assertIn("review_pending_host_check", out_buf.getvalue())
                self.assertEqual(1, rmc.command_resume_update("s-p", "auto-topup", "/story update AR90006"))
            invoke.assert_not_called()

        # 4) 输入 B：干净初段 checkpoint→续更，且兄弟案仍在跑 plan 时 auto 直接 ready_for_update
        auto_clean = {
            "case": "auto-topup", "feature": "AR90006", "run_id": "r-auto",
            "status": rmc.WAITING_STATUS, "after_initial": "update", "resumed_update": None,
            "checkpoints": {"initial": {"path": "/tmp/init"}},
            "last_awaiting": {"kind": "initial_checkpoint", "turn": 3, "prompt_complete": True},
            "closure": {"target_closed": True, "target_missing": []},
            "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
        }
        car_plan = {
            "case": "car-key-sharing", "feature": "ISSUE-206", "run_id": "r-car",
            "status": "running", "current_phase": "plan", "after_initial": None,
            "checkpoints": {}, "closure": {"target_closed": False, "target_missing": ["plan.md 缺失"]},
            "isolation": {"contaminated": False, "contaminated_segments": [], "pending_host_check": []},
        }
        self.assertEqual("ready_for_update", rmc.derive_case_action(auto_clean))
        u_payload = rmc.control_payload({"suite_id": "s-u", "status": "running",
                                         "case_states": {"auto-topup": auto_clean, "car-key-sharing": car_plan}})
        self.assertIn("auto-topup(ready_for_update)", rmc.watch_exit_reason(u_payload) or "")

        # 5) R6：已核干净 initial 快照的独立接续路径（原 worker 已 finished 退出，无需原会话存活）
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ws = base / "ws"
            out_root = base / "out"
            old_run = out_root / "cases" / "auto-topup" / "run-init-01"
            init_cp = old_run / "checkpoints" / "initial"
            (init_cp / "AR").mkdir(parents=True)
            (init_cp / "AR" / "story.md").write_text("# AR90006 初段干净稿\n", encoding="utf-8")
            (old_run / "checkpoints" / "initial.reports").mkdir(parents=True)
            (old_run / "checkpoints" / "initial.reports" / "events.jsonl").write_text("", encoding="utf-8")
            finished_state = {
                "case": "auto-topup", "run_id": "run-init-01", "feature": "AR90006",
                "status": "finished", "after_initial": "update", "cli_config_id": "codex-default",
                "requested_end_at": "story",
            }
            case_def = {"case": "auto-topup", "feature": "AR90006", "after_initial": "update",
                        "update_request": "/story update AR90006"}
            spawned: list[list[str]] = []

            def fake_popen(argv, **kwargs):
                spawned.append(list(argv))
                return mock.Mock(pid=42424)

            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "OUT_ROOT", out_root), \
                    mock.patch.object(rc, "_load_case", return_value=(case_def, old_run, "AR90006")), \
                    mock.patch.object(rc, "reconcile_worker_state", return_value=finished_state), \
                    mock.patch.object(rc, "verify_checkpoint_bundle",
                                      return_value={"ok": True, "formal_scoring_allowed": True,
                                                    "tree_digest": "abc1234567890def", "errors": [], "pending_items": []}), \
                    mock.patch.object(rc, "select_cli", return_value={"id": "codex-default", "name": "codex"}), \
                    mock.patch.object(rc, "deliver_update_inputs", return_value=[{"file": "update.docx"}]), \
                    mock.patch.object(rc.subprocess, "Popen", side_effect=fake_popen), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
                ret = rc.cmd_resume_update("auto-topup", "/story update AR90006")
            self.assertEqual(0, ret, out_buf.getvalue())
            res_json = json.loads(out_buf.getvalue())
            self.assertEqual("independent_from_initial", res_json["mode"])
            self.assertEqual("run-init-01", res_json["source_run_id"])
            self.assertNotEqual("run-init-01", res_json["run_id"])
            self.assertEqual(1, len(spawned))
            self.assertIn("--resume-update-from-initial", spawned[0])
            self.assertTrue((ws / "doc" / "features" / "AR90006" / "AR" / "story.md").is_file(),
                            "独立续更应将已核 initial 快照恢复进工作区")

            # 负例：若 initial 评审包存在污染，独立续更必须拒绝且不拉起子进程
            spawned_bad: list[list[str]] = []
            with mock.patch.object(rc, "REPO_ROOT", ws), \
                    mock.patch.object(rc, "OUT_ROOT", out_root), \
                    mock.patch.object(rc, "_load_case", return_value=(case_def, old_run, "AR90006")), \
                    mock.patch.object(rc, "reconcile_worker_state", return_value=finished_state), \
                    mock.patch.object(rc, "verify_checkpoint_bundle",
                                      return_value={"ok": True, "formal_scoring_allowed": True,
                                                    "tree_digest": "abc1234567890def", "errors": [], "pending_items": []}), \
                    mock.patch.object(rc, "_initial_checkpoint_isolation_error",
                                      return_value="initial 检查点存在已确认隔离污染（段：whole），拒绝独立续更"), \
                    mock.patch.object(rc.subprocess, "Popen", side_effect=lambda a, **k: spawned_bad.append(list(a))), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out_bad:
                ret_bad = rc.cmd_resume_update("auto-topup", "/story update AR90006")
            self.assertEqual(1, ret_bad)
            self.assertIn("隔离污染", out_bad.getvalue())
            self.assertEqual([], spawned_bad)

    def test_host_policy_sentence_and_formal_loader_to_host_reply_chain(self) -> None:
        import sys  # noqa: PLC0415
        import tempfile  # noqa: PLC0415
        sys.path.insert(0, str(ROOT / "test" / "scripts"))
        import run_multi_case as rmc  # noqa: PLC0415

        locked = (
            "宿主只扮演业务需求方回答有权决定的业务问题，不代定工程模块归属或实现方案；"
            "保存阻断现场、整理框架复现或采集运行证据均属维护宿主跑后职责，严禁作为对话指令下发给消费模型执行。"
        )
        self.assertIn(locked, rmc.HOST_POLICY_SENTENCE)
        with tempfile.TemporaryDirectory() as td:
            for case_id in ("auto-topup", "car-key-sharing"):
                plan = rmc.load_case_plan(case_id)
                loaded_script = list(plan.interaction_script)
                tc = next(r for r in loaded_script if r["id"] == "terms-confirmed")
                # R7：正式 loader 必须保留 applies_to / exclude_when / non_business_fallback
                self.assertIn("业务术语", tc.get("applies_to", ""), case_id)
                self.assertIn("工程模块归属", tc.get("exclude_when", ""), case_id)
                self.assertIn("严禁", tc.get("exclude_when", ""), case_id)
                self.assertTrue(tc.get("non_business_fallback"), case_id)

                # 从正式装载链重放 T2/T5/T7 原问直至 request_host_reply 交付宿主看到的候选与处置
                for prompt_kind, prompt_text in (
                    ("T2-业务术语确认", "请确认以上业务术语表（配额、待接受、撤销中）的含义是否准确？"),
                    ("T5/T7-工程归属与架构切分", "请确认车钥匙分享模块应归属 WalletMain 还是新建 HAR 模块，以及类结构如何切分？"),
                ):
                    rec = {
                        "case": case_id, "feature": plan.feature, "run_id": f"r-{case_id}",
                        "status": rmc.WAITING_STATUS, "current_phase": "story",
                        "interaction_script": loaded_script, "answered_steps": [],
                        "supplements": list(plan.supplements), "supplements_delivered": [],
                        "last_awaiting": {"kind": "story_gate", "turn": 3, "prompt": prompt_text, "prompt_complete": True},
                    }
                    suite = {"suite_id": "s-r7", "bundle_root": td, "events": [], "case_states": {case_id: rec}}
                    rmc.request_host_reply(rec, suite)
                    req = rec.get("last_adaptive_request") or {}
                    self.assertIn(locked, req.get("host_policy", ""), (case_id, prompt_kind))
                    cand = next(c for c in req.get("candidate_steps", []) if c["id"] == "terms-confirmed")
                    self.assertEqual(tc["applies_to"], cand.get("applies_to"))
                    self.assertEqual(tc["exclude_when"], cand.get("exclude_when"))
                    self.assertEqual(tc["non_business_fallback"], cand.get("non_business_fallback"))


if __name__ == "__main__":
    unittest.main()
