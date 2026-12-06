"""「现在走到哪、下一步干什么」：材料事实、人的原话记录与阶段定位。

只读不写。材料按磁盘现状取，路由据此回答位置——同一次命令里读到的是同一份事实。

只依赖 state、inputs、meetings、asks 与 materials.registry，不导入 decisions/rounds/lifecycle：
命令问路由，路由不问命令。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from materials import answers, importer, meeting, registry

from flow.state import CORE_DIR, FENCE_RE, FlowError, STORY, STORY_CONTRACT, blueprint_exists, closed, file_sha256, last_gate, load, registration_drift, round_gates, stage_of, system_requirement
from flow.phase_facts import UPDATES, moment, update_records
from flow.inputs import GAPS, POSITIONING, POSITIONING_FIELDS, read_gaps
from flow.meetings import meeting_basis, refresh_problems
from flow import asks, native

def closed_inbox_note(feature_root: Path, contract: dict, manifest: dict | None = None) -> str:
    """收口及之后，收件箱里还躺着没导入的原件——**把它说出来**，没有就返回空串。

    出口按位置给：已归档的走 `/story update`，其余导入、`round` 登记到本轮、改完重跑 `story` 重新登记。

    不提它，那份文件从此没有任何人知道——`round` 只看已导入的指纹说「材料未变」，
    `status` 只说下一步走 spec 那条路。**下游没有动作时要说明为什么不适用，
    缺席不代表不适用。**
    """
    if not contract.get("rounds") or not closed(feature_root, contract):
        return ""
    pending = material_state(feature_root, contract["rounds"][-1], manifest)["pending"]
    if not pending:
        return ""
    more = f" 等 {len(pending)} 份" if len(pending) > 3 else ""
    head = f"收件箱里有 {len(pending)} 份还没导入的原件（{'、'.join(pending[:3])}{more}）："
    if contract.get("archived") and not (contract.get("update") or {}).get("open"):
        return head + ("本单已归档送审，新材料走 `/story update` 承接；"
                       "不纳入就留在收件箱，本轮不受影响")
    return head + ("先导入、再重跑 `round` 登记到本轮（收口之后它不开新轮）；"
                   "story 已登记的，据新料改完重跑 `story` 重新登记")


def live_materials(feature_root: Path) -> dict:
    """按磁盘现状取一份材料清单 —— **同一个时点只取一次**，由调用链向内传。

    同一条命令里重复 build，是把同一批文件再哈希一遍，
    而两次之间什么也没发生。写入前后是两个不同的时点，那时各取各的。
    """
    try:
        return registry.build(feature_root)
    except registry.MaterialError as exc:
        raise FlowError(str(exc)) from exc


def material_state(feature_root: Path, current: dict, manifest: dict | None = None) -> dict:
    """料现在什么样——**两个事实，一次问完**：谁还没导入、材料变没变。

    ``pending`` 是来源收件箱里还没导入的件；``changed`` 是材料指纹与本轮登记的
    对不上（新版本已经导进来了，本轮还没重新登记）。两者都走磁盘不走账本：材料索引
    按盘上的材料版本与收件箱现状算。

    **两件事互不替代**：`round` 登记新基准之后 `changed` 归假，而那份原件仍躺在
    收件箱里没导入——只看 `changed` 的消费者从此再也不会提到它。

    `manifest` 是调用方在这个时点已经取到的清单：传了就按它派生，不再读盘；
    显式判 ``None``，合法的空清单不会被当成「没传」偷偷改回重读。
    不写盘：`status` 只回答现在是什么样，落盘归 `round`。
    """
    if manifest is None:
        manifest = live_materials(feature_root)
    return {"pending": registry.pending(manifest),
            "changed": manifest["digest"] != (current.get("materials") or {}).get("digest")}


def _shell_arg(value) -> str:
    posix = bool(os.environ.get("SHELL")) or sys.platform != "win32"
    text = str(value)
    return "'" + (text.replace("'", "'\\''") if posix else text.replace("'", "''")) + "'"


def _core_rel(feature_root: Path | None, script: str) -> str:
    target = (CORE_DIR / script).resolve()
    if feature_root is not None:
        root = importer.project_root_of(feature_root).resolve()
        try:
            rel = target.relative_to(root).as_posix()
            return _shell_arg(rel) if re.search(r"[\s'\"$&|;()<>]", rel) else rel
        except ValueError:
            pass
    text = target.as_posix()
    return _shell_arg(text) if re.search(r"[\s'\"$&|;()<>]", text) else text


def pending_import_step(state: dict, feature_root: Path | None = None) -> tuple[str, str] | None:
    """收件箱里还躺着原件时的下一步 —— **收口前后同一句**：先导入。

    登记新基准不等于原件已经导入：`round` 刷新之后「材料变了」这条判据不再响，
    而那份文件仍在收件箱里。两处各写一句的话，其中一句迟早只说「材料没变」。
    """
    if not state["pending"]:
        return None
    more = f" 等 {len(state['pending'])} 件" if len(state["pending"]) > 3 else ""
    return ("import_materials",
            "收件箱里有还没导入的件（或直接改过的当前阅读稿），先导入："
            f"`python {_core_rel(feature_root, 'import_sources.py')} --feature <名>`"
            f"（{'、'.join(state['pending'][:3])}{more}），导完重跑 `round` 盘点")


#: 成文这一段的顺序，几个分支共用一句。
STORY_STAGE_ORDER = (
    "顺序：story-build skeleton → 写映射卡 → 直接在 AR/story.md 替换待写章 → 随时 story-build project 同步与 check --draft 增量检查 → "
    "回看（交正式 Mermaid，不预选 SVG） → `story-build review --action prepare --reader task|unavailable` 定稿并派审 → "
    "核齐后重跑 prepare 接收 → `review --action check`（若报告点名 `enhance_figures` 则按 `reference/svg.md` 单图制图与图审就绪） → `story_flow.py story` 登记 → 交付门 → 交付选择")


def register_command(feature_root: Path, mode: str = "story") -> str:
    """这张单的登记命令（成文 story / 归档 archived），复制即可运行：参数包法与 story-build 的 `shellArg` 同一规则。"""
    return (f"python {_core_rel(feature_root, 'story_flow.py')} {mode}"
            f" --feature {_shell_arg(feature_root.name)} --project-root {_shell_arg(importer.project_root_of(feature_root))}")


def pending_chapters(feature_root: Path) -> int:
    """story 里还带着待写记号的章数 —— **只读**，不在这里重做章级检查。

    记号的真源是章节合同的 ``pending_mark``；合同读不到是包坏了，照实报错。
    """
    try:
        text = (feature_root / "AR" / "story.md").read_text(encoding="utf-8")
    except OSError as exc:
        raise FlowError(f"AR/story.md 读不出来（{exc}）") from exc
    mark = str(json.loads(STORY_CONTRACT.read_text(encoding="utf-8"))["pending_mark"])
    return len(re.findall(r"<!--\s*" + re.escape(mark) + r"(?:\s*[:：]|\s*-->)", FENCE_RE.sub("", text)))

def design_stage_step(feature_root: Path, contract: dict) -> tuple[str, str]:
    """本轮范围定了之后：按原生蓝图的真实状态回答等设计还是可以成文。flow 不存准入与 revision 的副本。"""
    return design_gate(feature_root, contract) or story_stage_step(feature_root)


def design_gate(feature_root: Path, contract: dict) -> tuple[str, str] | None:
    """设计这一侧还差什么：蓝图没建、读不过、没有采用本需求的来源或投影不对时给下一步；都成立返回 None。

    蓝图与需求同根，蓝图标识就是需求标识。成文读的是原生草稿：没准入不挡成文与业务送审，原生 issues 与未决由成文、
    独审与交付说明如实带出；准入只决定施工单位能不能开工，由交付门之后的施工路径消费。
    """
    blueprint = feature_root.name
    if not blueprint_exists(feature_root):
        return ("design_blueprint", f"本轮范围已定。按 `phases/design.md`「二、交给设计」「三、设计」进原生 component-design 建立同根蓝图 `{blueprint}`（在 `{blueprint}/blueprint/`），按材料索引与必读人答原件用 `import_sources.py --scope` 同步需求条目、取知识并完成独立质询与评审投影。本轮授权：`/story <AR>` 的启动语义是「做到交付门；已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择」（framework 原请求授权，见 SKILL 推进契约），直接进，不问")
    read = native.call(native.project_root_of(feature_root), "blueprint", "--blueprint", blueprint, "--purpose", "draft", "--consume", blueprint)
    if read["status"] != "ok":
        return ("fix_blueprint", f"蓝图 `{blueprint}` 原生读不过（{read['status']}）：{native.issues_text(read)}——设计职责按原生报错修正")
    consumption = read.get("consumption") or {}
    if consumption.get("status") != "ok":
        return ("design_blueprint", f"蓝图 `{blueprint}` 没有采用本需求的来源：{native.issues_text(consumption)}——设计职责按登记材料同步需求条目与设计依据并重渲评审投影")
    projection = read.get("projection") or {}
    if projection.get("status") != "valid":
        return ("design_projection", f"评审投影 `{projection.get('path')}` {'还没生成' if projection.get('status') == 'missing' else '与当前 revision 对不上'}：由设计职责按原生 renderer 生成，Extension 不手改")
    if read.get("story_gaps"):
        return ("question_blueprint", f"蓝图 `{blueprint}` 尚未满足成文前置（{'；'.join(read['story_gaps'])}）——按 `phases/design.md`「三、设计」完成原生独立质询、清零本端 blocker 并重渲投影后再成文")
    return None


def story_stage_step(feature_root: Path) -> tuple[str, str]:
    """蓝图可读、投影有效之后，成文做到哪儿了——按磁盘上有什么说清。"""
    if not (feature_root / "AR" / "story.md").is_file():
        return ("story_skeleton",
                "蓝图可读、评审投影有效。跑 `story-build skeleton` 建映射卡空壳与固定十章 `AR/story.md`（含附录机器区）并取当前输入。" + STORY_STAGE_ORDER)
    left = pending_chapters(feature_root)
    if left:
        return ("story_chapters",
                f"AR/story.md 还有 {left} 章带待写标记。跑 `story-build skeleton` 取当前输入，写好映射卡后直接在 `AR/story.md` 替换待写标记，"
                "中途用 `story-build project` 同步并用 `story-build check --draft` 检查已写章节。" + STORY_STAGE_ORDER)
    rev = current_review(feature_root) if (feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file() else None
    if fig := _figure_pending_step(feature_root, rev):
        return fig
    if str((rev or {}).get("result") or "") in ("pass", "warn", "unreviewed") and (rev or {}).get("material_key"):
        return ("register_story",
                f"十章均已写完，当前正式稿已获可消费审查结论（{rev['result']}）且点名图已就绪：直接跑 `{register_command(feature_root)}` 登记成文，无需重跑全文独审。")
    return ("register_story",
            "十章均已写完。跑 `story-build skeleton` 取回看清单处置回真源，再用 `story-build review --action prepare --reader task|unavailable` 定稿并交正式 Mermaid 独审"
            "（若首审报告点名 `enhance_figures` 再按 `reference/svg.md` 制作并单图审就绪），核齐后跑 "
            f"`{register_command(feature_root)}` 登记成文。" + STORY_STAGE_ORDER)


#: 材料关卡的回话方式：问法由 `status` 的 `ask` 给出，人回话后按它记。
DECIDE_USAGE = ("把 `status` 输出里 `ask.block` 原样摆给人（前面一句结论与缺口），停等。"
                "人回话后跑 `story_flow.py decide --feature <名> --gate material_scope --ask <ask_id> "
                "--reply \"<人的原话>\"`。只认整句选择：完整的编号或完整选项标签；复合选择按整句语法核，"
                "每分句都完整且只有一个肯定才算。疑问、条件、保留、引用别人的选择与编号后的附言都不签认——"
                "同一项又肯定又否定、只否定或多项肯定同样不签认，不把肯定与否定相减后签成另一个选项；这些情况都保留原话请人只澄清这一个选择；使用说明与格式见 SKILL「停等真值表」材料关卡。"
                "说明材料尚缺时保留那个缺口，不在缺口的话里签认选择")
#: 设计后必要问答的回话方式：问题与选项从已落盘的问法取，记录不重填问法。
QUESTIONS_USAGE = (
    "把返回的 `ask.block` 作为本次消息；还没答的题才摆出来，全部答完就回原生设计续行。人回话后跑 "
    "`story_flow.py decide --feature <名> --ask <ask_id> --item <题号> --reply \"<人的原话>\"`，"
    "多题同一答复用 `--replies-file <{\"items\":[{\"item_id\",\"reply\"}]}>`。"
    "记录时只按盘上问法取问题与选项，不重填；`--item` 取 `ask.items` 里的 `item_id`——展示块里的「第 N 题」是这次给人的稳定序号，不拿它当记录身份")
#: 设计问答文件的形状：这一次动作的输入，不是第二份机器真源。
QUESTIONS_SHAPE = {
    "path": "<工程内 JSON，只作本次动作输入>",
    "shape": {"items": [{"item_id": "本组题号，不是新议题编号",
                         "question": "要人定什么；写完整问法",
                         "options": ["候选做法与其后果，可为空数组"],
                         "recommend": "建议的一项候选（可为空）",
                         "reason": "为何符合必要问人的三条件、当前用户有权回答",
                         "source_ref": "已取得原件或本轮原生质询报告的相对路径"}]},
    "note": "只有必要问人条件内（完整定义见 `phases/design.md`「首次质询后的集中问答与初始反馈」）、当前用户有权回答的才放进来；选项与建议来自原件与质询后分析，"
            "已有答案直接复用、第三方才能定的保 gap，不强问当前用户",
}


def sidecar_shape(step: str) -> dict | None:
    """这一步要写的侧车长什么样：字段、合法值、为什么要它。

    形状是确定的，该在需要它的那一步就摆出来，而不是等作者去读源码或撞报错。
    """
    if step == "run_analysis":
        return {"写这份": [{"path": "/".join(POSITIONING), "shape": dict(POSITIONING_FIELDS)}]}
    if step in ("inventory_materials", "fix_material_gaps"):
        return {"path": "/".join(GAPS),
                "shape": {"missing": ["还缺的材料：名称与在哪句话里提到"], "why": "一句缺口判断"},
                "note": "missing 没有就给空数组；材料关卡的推荐由脚本按它算"}
    if step == "await_gate:material_scope":
        return {"回话": DECIDE_USAGE}
    if step == "await_questions":
        return {"回话": QUESTIONS_USAGE}
    if step in ("design_blueprint", "question_blueprint"):
        return {"首次原生质询回复到达后确有必须人定的问题": {"命令": "`status --questions-file <文件>`", **QUESTIONS_SHAPE}}
    return None


def material_step(feature_root: Path, always: bool) -> tuple[str, str] | None:
    """第一级停不停、停之前缺什么——**一次问完**。

    第一轮与 update 输入阶段必停：还没有人对这批材料表过态。此后每一轮是材料变了才开出来的，
    只在你拿新材料重新盘出缺口、写了缺口文件时再停；不缺就不停，直接进需求分析。
    推荐由脚本按缺口算：还缺料就推荐请人放料，不缺就推荐开始分析。
    """
    try:
        gaps = read_gaps(feature_root)
    except FlowError as exc:
        return "fix_material_gaps", f"缺口文件还立不住，先改好再问人：{exc}"
    if gaps is None:
        if not always:
            return None
        return ("inventory_materials",
                "盘点材料：清单与一句缺口判断写进 `AR/story-src/init-analysis.md` 第 ⑤ 节 1–2，"
                f"缺口写进 `{'/'.join(GAPS)}`，再跑 `status` 取问法")
    if not always and not gaps["missing"]:
        return ("fix_material_gaps", "第 2 轮起只在还缺料时停：缺口文件的 missing 是空的，"
                "删掉它直接进需求分析")
    return "await_gate:material_scope", "第一级材料关卡。" + DECIDE_USAGE


def closed_tail(feature_root: Path, contract: dict, manifest: dict | None = None) -> str:
    """收口之后下一步末尾那一句：收件箱里有没有没人管的原件。`next` 本身不变。"""
    note = closed_inbox_note(feature_root, contract, manifest)
    return f"。**另外**：{note}" if note else ""


def inputs_answer(contract: dict) -> dict | None:
    """update 的输入阶段开始之后，人在第一级留下的最后一笔；还没答过返回 None。

    与 init 同一个关卡、记在当前轮：update 不开新轮（开了，已成文的 story 据以成文的那批料
    就对不上了）。「这一次答没答」按位置分：输入阶段开始时本轮已有几笔记在 `inputs_from`，
    只认它之后追加的。**不按时刻比**——时刻只精确到秒，同一秒里的上一次回答会被当成这一次。
    """
    since = int((contract.get("update") or {}).get("inputs_from") or 0)
    for gate in reversed(round_gates(contract)[since:]):
        if gate.get("gate") == "material_scope":
            return gate
    return None


def update_inputs_step(feature_root: Path, contract: dict,
                       manifest: dict | None = None) -> tuple[str, str]:
    """update 的输入阶段：**先问要不要补料，人答了再比**。

    问法、缺口文件、人签、登记全是 init 第一级那一套；差别只在它每次 update 都停一次——
    上游变没变、手上还缺什么，只有人说了才算定。
    """
    answer = inputs_answer(contract)
    if answer is None or answer.get("outcome") != "accepted":
        return material_step(feature_root, always=True)
    state = material_state(feature_root, contract["rounds"][-1], manifest)
    pending = pending_import_step(state, feature_root)
    if pending:
        return pending
    if state["changed"]:
        return ("refresh_round", "新料已导入：跑 `story_flow.py round` 登记到本轮（它不开新轮），"
                "再 `story_flow.py update --action prepare --result <materials|documents>`")
    return ("update_prepare", "输入已定：跑 `story_flow.py update --feature <名> --action prepare --result <materials|documents>`"
            "（按人这次的请求记终点），它比较六项并开这一轮")


def update_open_step(feature_root: Path, contract: dict,
                     manifest: dict | None = None) -> tuple[str, str]:
    """更新正在进行：去向是「按修订清单改」，**不重走材料关卡**。

    新材料 `round` 登记进当前轮，范围沿用本单已定的；设计按新来源同步，story 改了就重跑 `story` 重新登记。
    """
    rid = contract["update"]["open"]
    state = material_state(feature_root, contract["rounds"][-1], manifest)
    pending = pending_import_step(state, feature_root)
    if pending:
        return pending
    if state["changed"]:
        return ("refresh_round", "这一轮新到的料已导入：跑 `story_flow.py round` 登记到本轮"
                "（update 期间它不开新轮）")
    # 新会议照常读会、写当前会议结果；会上有要人定的话题进蓝图 gap，不再生成会议裁决关卡
    meeting_now = meeting_step(feature_root, contract) or meeting_result_step(feature_root, contract)
    if meeting_now:
        return meeting_now
    records = update_records(feature_root)
    rec = dict(records).get(rid) or {}
    reregister = (design_gate(feature_root, contract) or update_documents_step(feature_root, contract, rec, records=records, manifest=manifest)[0]
                  if rec.get("requested_result") == "documents" else registration_step(feature_root, contract))
    if reregister:
        return reregister
    return ("update_in_progress",
            f"更新 {rid} 正在进行：按 `AR/story-src/updates/{rid}/update-notes.md` 的修订清单改，"
            "改法与收口见 `phases/update.md`「二、一条线」"
            + closed_tail(feature_root, contract, manifest))


def _story_build_json(feature_root: Path, *args: str, allow_rc1: bool = False,
                      project_root: Path | None = None, strict: bool = False) -> dict | None:
    node = shutil.which("node")
    if node is None:
        raise FlowError(f"找不到 node：跑 story-build {args[0]} 需要 node")
    proc = subprocess.run([node, str(CORE_DIR / "story-build.mjs"), *args, "--feature", feature_root.name,
                           "--project-root", str(project_root or native.project_root_of(feature_root))],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    out = None
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        rows = [line for line in (proc.stdout or "").splitlines() if line.startswith("{")]
        try:
            out = json.loads(rows[-1]) if rows else None
        except ValueError:
            out = None
    if proc.returncode not in ((0, 1) if (allow_rc1 or strict) else (0,)) or not isinstance(out, dict):
        if allow_rc1 and not strict:
            return None
        raw = "\n".join(x.strip() for x in (proc.stdout, proc.stderr) if x and x.strip())
        raise FlowError(f"核当前 Story 的审查结果没有正常返回（退出码 {proc.returncode}）：{raw}" if strict else f"story-build {args[0]} 读不出来：{raw[:600]}")
    return out


def current_review(feature_root: Path, project_root: Path | None = None,
                   previous_valid: bool = False, strict: bool = False) -> dict:
    """读取当前 Story 独立审查结果；`strict=True` 时执行异常直接抛出 FlowError。"""
    return _story_build_json(feature_root, "review", "--action", "check", *(["--previous-valid"] if previous_valid else []),
                             allow_rc1=True, project_root=project_root, strict=strict) or {}


def _figure_pending_step(feature_root: Path, rev: dict | None = None) -> tuple[str, str] | None:
    if rev is None and (feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file():
        rev = current_review(feature_root)
    if (rev or {}).get("result") != "figure_pending":
        return None
    return ("finish_reading", f"全文已过独立审查，但点名同图增强尚未全部图审就绪：{rev.get('detail', '')}"
            f"——仅完成点名图 SVG 与独立图审并 `view --mode svg`，不重审全文，再跑 `{register_command(feature_root)}` 登记")


def basis_drift(feature_root: Path, contract: dict) -> list[str]:
    """登记之后蓝图或激活知识换了没有：按 `story-build basis` 给出的这一刻的依据比。读不出来照实报。"""
    if contract.get("status") != "story_written":
        return []
    now = _story_build_json(feature_root, "basis")
    was = (contract.get("story_basis") or {})
    ref, cur = was.get("blueprint_ref") or {}, now.get("blueprint_ref") or {}
    out = []
    if (ref.get("artifact_sha256"), ref.get("revision")) != (cur.get("artifact_sha256"), cur.get("revision")):
        out.append(f"蓝图（登记时 r{ref.get('revision')}，现在 r{cur.get('revision')}）")
    if was.get("sources_sha256") != now.get("sources_sha256"):
        out.append("设计采用的来源")
    if was.get("knowledge_sha256") != now.get("knowledge_sha256"):
        out.append("激活知识")
    return out


_SHA64 = re.compile(r"^(?:sha256:)?([0-9a-fA-F]{64})$")
#: 逐件发布基线取自主体的本地件：系统交付项 → 需求目录相对路径
PUBLISHED_LOCAL = {"AR-design.md": "/".join(STORY), "design-review.md": "blueprint/component-blueprint.review.md"}


def _norm_sha64(value) -> str:
    if not isinstance(value, str):
        return ""
    m = _SHA64.match(value.strip())
    return m.group(1).lower() if m else ""


def _current_review(feature_root: Path, project_root: Path, previous_valid: bool = False) -> dict:
    """当前 Story 的审查结果（只读）：`previous_valid` 仅用于只读预览开轮前有效比较轮。"""
    return current_review(feature_root, project_root, previous_valid=previous_valid, strict=True)


def _strict_cred(d: dict) -> tuple[bool, str | None]:
    """严格提取回稿凭据：任一凭据键出现非字符串即拒收，与 review-object.mjs 同口径。"""
    val = None
    for k in ("review_credential", "return_id", "revision_id", "version_id"):
        v = d.get(k)
        if v is None:
            continue
        if not isinstance(v, str):
            return False, None
        if val is None and v.strip():
            val = v.strip()
    return True, val


def _before_evidence_detail(feature_root: Path, rec: dict, entry: dict, *, original_sha: str | None = None) -> tuple[bool, str]:
    """以本轮 before/ 的原件与固定批次回执核同一系统件、严格 UTF-8、完整 64 位摘要、字段类型与回稿凭据（与 review-object.mjs 同口径）。"""
    mirror, path, item = str((rec.get("mirror") or {}).get("path") or ""), entry.get("path"), entry.get("system_item")
    sha, r_want = _norm_sha64(entry.get("sha256")), _norm_sha64(entry.get("receipt_sha256"))
    want_ok, want_cred = _strict_cred(entry)
    if not mirror or not isinstance(path, str) or not path or not isinstance(item, str) or not item or not sha or not r_want or not want_ok:
        return False, "批次回执字段或摘要不完整"
    before = feature_root / Path(*mirror.split("/"))
    r_rel = str(entry.get("receipt") or f"{entry.get('batch') or Path(*path.split('/')).parent.as_posix()}/.receipt.json")
    receipt = before / Path(*r_rel.split("/"))
    orig_sha = original_sha if original_sha is not None else file_sha256(before / Path(*path.split("/")))
    if not before.is_dir() or orig_sha != sha or file_sha256(receipt) != r_want:
        return False, "批次回执缺失或与固定摘要不一致"
    try:
        doc = json.loads(receipt.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return False, f"批次回执解析失败（{exc}）"
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return False, "批次回执结构无效（缺少 items 列表）"
    for i in doc["items"]:
        if (isinstance(i, dict) and isinstance(i.get("saved"), str) and i["saved"] == path
                and isinstance(i.get("name"), str) and i["name"] == item and _norm_sha64(i.get("sha256")) == sha):
            ic_ok, ic_val = _strict_cred(i)
            if ic_ok and ic_val == want_cred:
                return True, ""
    return False, "批次回执中未匹配到同一系统件、完整摘要与回稿凭据"


def _before_evidence(feature_root: Path, rec: dict, entry: dict) -> bool:
    return _before_evidence_detail(feature_root, rec, entry)[0]


def _before_evidence_problem(feature_root: Path, rec: dict, entry: dict) -> str | None:
    """本轮 before/ 的原件（系统件另加批次回执）能否证出这一件：核过 None。"""
    mirror, path = str((rec.get("mirror") or {}).get("path") or ""), str(entry.get("path") or "")
    orig_sha = file_sha256(feature_root / Path(*mirror.split("/")) / Path(*path.split("/"))) if mirror else None
    if not mirror or orig_sha != _norm_sha64(entry.get("sha256")):
        return f"本轮 before/ 里找不到与 prepare 固定摘要一致的这一件原件（{mirror or '没有快照'}/{path}）：prepare 时就缺了原件，或随后把快照移走/改动了，评审输入的身份核不了"
    if entry.get("system_item"):
        ok, detail = _before_evidence_detail(feature_root, rec, entry, original_sha=orig_sha)
        if not ok:
            return f"本轮 before/ 里这一件的原件在，但{detail}（{mirror}/{path}）：系统件的身份核不了"
    return None


def _carried_proof(feature_root: Path, name: str, allow_open: bool = False) -> tuple[str, str, dict] | None:
    """最近有效 documents 承接轮（跳过无变化复用与成文基准，不让较新 materials 轮顶替）的逐件证明。"""
    contract, local_rel = load(feature_root) or {}, PUBLISHED_LOCAL.get(name)
    if (not allow_open and (contract.get("update") or {}).get("open")) or local_rel is None:
        return None
    current_sha = file_sha256(feature_root / Path(*local_rel.split("/")))
    closed_rounds = [(rid, rec) for rid, rec in update_records(feature_root)
                     if rec.get("status") == "closed" and rec.get("requested_result") == "documents"
                     and rec.get("kind") != "story_baseline" and rec.get("no_change_reused") is not True]
    if current_sha is None or not closed_rounds:
        return None
    rid, rec = closed_rounds[-1]
    reviewed = rec.get("registered_review") or {}
    events = [at for at in (moment((contract.get("archived") or {}).get("at")),
                            moment((contract.get("archived") or {}).get("restored_at")),
                            moment((contract.get("restored") or {}).get("at"))) if at]
    closed_at = moment(rec.get("closed_at"))
    entry = next((e for e in rec.get("review_inputs") or []
                  if e.get("system_item") == name and e.get("status") in ("fetched", "same")
                  and e.get("digest") and e.get("path")), None)
    if (not str(rec.get("registered_material_key") or "") or str(reviewed.get("result") or "") not in ("pass", "warn")
            or closed_at is None or (events and closed_at <= max(events)) or not entry
            or ((rec.get("owned_after") or {}).get(local_rel) != current_sha and name != "design-review.md")
            or not _before_evidence(feature_root, rec, entry)
            or file_sha256(feature_root / Path(*str(entry["path"]).split("/"))) != _norm_sha64(entry.get("sha256"))):
        return None
    if name == "design-review.md":
        proj = entry.get("projection") or {}
        if not proj.get("sha256") or proj.get("path") != str(local_rel) or current_sha != proj["sha256"]:
            return None
    return str(entry["digest"]), f"update {rid} 已承接受件（{entry.get('path')}）", entry


def carried_external(feature_root: Path, name: str) -> tuple[str, str] | None:
    """最近有效 documents 承接轮的逐件外部摘要与来源。"""
    proof = _carried_proof(feature_root, name, allow_open=False)
    return (proof[0], proof[1]) if proof is not None else None


def _pending_carries(feature_root: Path, rec: dict) -> list[dict]:
    """prepare 快照里待承接的系统交付件：已由前轮有效 documents 承接且同摘要/同凭据的不重复列待承接。"""
    def _unsettled(e: dict) -> bool:
        if not (e.get("system_item") in PUBLISHED_LOCAL and e.get("path") and e.get("status") in ("fetched", "same") and e.get("sha256")):
            return False
        proof = _carried_proof(feature_root, str(e["system_item"]), allow_open=True)
        return not (proof and proof[2].get("sha256") == e["sha256"] and str(proof[2].get("review_credential") or "") == str(e.get("review_credential") or ""))
    return [e for e in rec.get("review_inputs") or [] if _unsettled(e)]


def _review_ready_step(feature_root: Path, contract: dict, rev: dict | None, *, drift: tuple | list = (),
                       reg_key: str = "", require_reg: bool = False, check_review: bool = True, extra_reg_why: str = "") -> tuple[str, str] | None:
    if fig := _figure_pending_step(feature_root, rev): return fig
    res, rev_key = str((rev or {}).get("result") or ""), str((rev or {}).get("material_key") or "")
    if res in ("pass", "warn", "unreviewed") and rev_key:
        if not (drift or extra_reg_why or (require_reg and not reg_key) or ((check_review or require_reg) and reg_key and rev_key != reg_key)):
            return None
        why = extra_reg_why or (f"成文登记之后改过 {'、'.join(drift)}" if drift else "当前审查材料键与已登记键不一致" if (reg_key and rev_key != reg_key) else "本轮尚未登记当前 Story")
        return ("register_story", f"{why}，当前正式稿已获可消费审查结论（{res}）且点名图已就绪：直接跑 `{register_command(feature_root)}` 登记，无需重跑全文独审")
    if drift:
        return ("register_story", f"成文登记之后改过 {'、'.join(drift)}：按当前蓝图与来源同步 Story 里受影响的章节，再 `story-build review --action prepare` 定稿（重投附录、编号、全篇 check）并交独立读者按当前正式全文复核（同父会话优先续接原读者），审查通过后跑 `{register_command(feature_root)}` 重新登记")
    if extra_reg_why or (check_review and rev is not None) or require_reg:
        why = extra_reg_why or (f"独立审查结果 {res or 'unknown'}：{rev.get('detail') or '不可消费'}" if rev is not None else "本轮尚未完成当前 Story 的独立审查与登记")
        return ("register_story", f"当前独立审查或登记已失效（{why}）：按当前依据重新 `story-build review --action prepare` 复核，审查结果可消费后跑 `{register_command(feature_root)}` 重新登记")
    return None


def update_documents_step(feature_root: Path, contract: dict, rec: dict, records: list[tuple[str, dict]] | None = None,
                          manifest: dict | None = None, project_root: Path | None = None,
                          strict: bool = False, closing: bool = False) -> tuple[tuple[str, str] | None, bool, str | None]:
    """documents 更新轮的统一审查/登记/复用判定，供 status 与 close 共用。"""
    story_path, story_rel = feature_root / Path(*STORY), "/".join(STORY)
    if not story_path.is_file(): return (None if closing else story_stage_step(feature_root)), False, None
    rid, touched = str(rec.get("id") or (contract.get("update") or {}).get("open") or ""), file_sha256(story_path) != (rec.get("owned_before") or {}).get(story_rel)
    has_prepared = (feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file()
    if contract.get("status") != "story_written":
        if not closing: return story_stage_step(feature_root), False, None
        if not (touched or (rid and (load(feature_root / Path(*UPDATES) / rid / "before") or {}).get("status") == "story_written")): return None, False, None
        rev = current_review(feature_root, project_root, strict=strict) if has_prepared else None
        return _review_ready_step(feature_root, contract, rev, require_reg=True, extra_reg_why="story 这一轮改过或登记作废了，还没按当前内容重新登记，不收口"), False, None
    records = records if records is not None else update_records(feature_root)
    manifest = manifest if manifest is not None else live_materials(feature_root)
    mat_stale = "成文登记之后材料又变了，登记的还是变化之前的那一版" if manifest.get("digest") != (contract.get("story_basis") or {}).get("materials_digest") else ""
    drift, pending_carries = registration_drift(feature_root, contract) + basis_drift(feature_root, contract), _pending_carries(feature_root, rec)
    comp, mats = rec.get("comparison") or {}, rec.get("materials") or {}
    prev_key = str(contract.get("review_material_key") or "") or next(
        (str(r.get("registered_material_key") or r.get("reused_material_key") or "") for _, r in reversed(records)
         if r.get("status") == "closed" and r.get("kind") != "story_baseline" and (r.get("registered_material_key") or r.get("reused_material_key"))), "")
    if (not mat_stale and not drift and not touched and not pending_carries and not rec.get("registered_material_key")
            and not rec.get("review_new_count") and not rec.get("answers") and comp.get("complete") is True
            and not any(comp.get(k) for k in ("added", "modified", "removed")) and not mats.get("imported")
            and not mats.get("changed") and not rec.get("unreadable") and (prev_key or has_prepared or rec.get("review_inputs"))):
        if not prev_key: return ("register_story", "前轮审查未绑定有效成文登记键，不能无变化复用：按当前依据运行 `story_flow.py story` 完成登记后再收口"), False, None
        step = _review_ready_step(feature_root, contract, current_review(feature_root, project_root, previous_valid=True, strict=strict), reg_key=prev_key, require_reg=True)
        return (step, False, None) if step else (None, True, prev_key)
    if not (pending_carries or mat_stale or drift or has_prepared or contract.get("review_material_key")): return None, False, None
    key = str(rec.get("registered_material_key") or "")
    reg_key = key if pending_carries else str(key or contract.get("review_material_key") or "")
    carry_why = ("" if not pending_carries or (key and (rec.get("owned_after") or {}).get(story_rel) == file_sha256(story_path))
                 else "这份评审输入还没随当前 Story 登记（" + ("本轮没有成文登记记下的登记键" if not key else "当前 Story 不是本轮登记的那一版") + "）")
    rev = current_review(feature_root, project_root, strict=strict) if (pending_carries or has_prepared or contract.get("review_material_key")) else None
    return _review_ready_step(feature_root, contract, rev, drift=drift, reg_key=reg_key, require_reg=bool(pending_carries or mat_stale or drift), extra_reg_why=mat_stale or carry_why), False, None


def registration_step(feature_root: Path, contract: dict, check_review: bool = False) -> tuple[str, str] | None:
    """story 已写出来之后要不要重新登记：核成文指纹、依据与（交付/归档态的）当前独立审查有效性。"""
    if waiting := design_gate(feature_root, contract): return waiting
    if contract.get("status") != "story_written": return story_stage_step(feature_root)
    rev = current_review(feature_root) if ((feature_root / "AR" / "story-src" / "review" / "prepared.json").is_file() or (check_review and contract.get("review_material_key"))) else None
    drift = registration_drift(feature_root, contract) + basis_drift(feature_root, contract)
    return _review_ready_step(feature_root, contract, rev, drift=drift, reg_key=str(contract.get("review_material_key") or ""), require_reg=bool(drift), check_review=check_review)


def next_step(feature_root: Path, contract: dict | None,
              manifest: dict | None = None, reading: dict | None = None) -> tuple[str, str]:
    """流程位置的唯一判据：读契约，回答下一步该干什么。

    位置由数据回答而不由记忆回答——skill 正文因此不必维护成篇的「如果……那么……」，
    恢复一个中断的 feature 也不用靠翻对话。每个返回值都对应 SKILL.md 里的一个具体动作。

    `manifest` 是调用方这个时点已经取到的材料清单，`reading` 是已经取到的本地阅读工作集合：
    路由与它给出的动作要跟同一份事实，消费者（`status` 的 JSON、起手预检）读的也是这一份，不在下游再各判一次。
    """
    if contract is None or not contract.get("rounds"):
        return "run_round", "初析已生成的话，跑 `story_flow.py round` 登记本轮"
    if manifest is not None and (err := answers.unregistered_problem(feature_root, manifest.get("sources", []))):
        return "fix_material_gaps", err
    stage = stage_of(contract)
    if stage == "update_inputs":
        return update_inputs_step(feature_root, contract, manifest)
    # 收口之后才导进来的会议：还没有会议判断的版本。收口前读过的会都已写进判断（材料确认之后必经）
    late = (sorted(set(meeting.versions(feature_root)) - set(meeting.read_notes(feature_root, [])))
            if closed(feature_root, contract) and stage != "update_open" else [])
    if late:
        return ("late_meeting", f"收口之后到了会议转写（{'、'.join(late)}）：按 `phases/meeting-read.md` 读会、"
                "把当前会议结果补进 `doc-refresh.md`；会上的结论进蓝图，没定的进 gap，"
                "不再另设会议裁决关卡。只是补充事实就读会后照常改、重跑 `story` 重新登记"
                + closed_tail(feature_root, contract, manifest))
    if stage == "update_open":
        return update_open_step(feature_root, contract, manifest)
    if stage in ("archived", "story_written"):
        reregister = registration_step(feature_root, contract, check_review=True)
        if reregister:
            return reregister
    local_reading = (reading_todo(reading if reading is not None else reading_work(feature_root)) if stage in ("archived", "story_written") else None)
    reading_note = f" 阅读提示：另有未点名本地同图增强未收尾（{local_reading}）；不阻断当前交付，可按需补齐或切回 Mermaid。" if local_reading else ""
    if stage == "archived":
        # 归档之后收口过一轮 update：本地已按它更新，回写需求系统等人确认（`phases/update.md`「已归档」一行）
        last_closed = str((contract.get("update") or {}).get("last_closed") or "")
        archived = contract.get("archived") or {}
        at = str(archived.get("at") or "")
        updated = last_closed[:15] > at.replace("-", "").replace(":", "").replace("T", "-")[:15]
        restored = archived.get("restored_at") and archived.get("external_digest") != archived.get("story_digest")
        return ("done", ("本地已按 update 更新；回写需求系统等人确认，确认后走 `/story archive`。" if updated
                         else "需求系统上的正文已恢复到旧版，两个附件仍是最近一次发布的版本，三件分属不同版本；"
                              "要再送审走 `/story archive`，按逐件基线重新核。" if restored
                         else "本轮已归档送审。")
                + "评审意见、上游新材料与改稿走 `/story update`；真实范围变化也由 update 承接、回蓝图修订"
                + reading_note + closed_tail(feature_root, contract, manifest))
    if stage == "story_written":
        # 交付选择按这张单的真实来源给：挂在需求系统上的单能送审，本地需求没有系统可送
        choices = ("（本单挂在需求系统上：送审 / 完整设计交接 / 实现方案 / 完整实现 / 暂不推进）"
                   if system_requirement(feature_root.name)
                   else "（本单是本地需求：完整设计交接 / 实现方案 / 完整实现 / 暂不推进）")
        return ("run_delivery_gate",
                "Story 已按当前蓝图写成、经独立审查并登记。按 `phases/design.md`「五、独立审查、登记与交付」走完："
                "`story-build check --deliver` 交付门；通过后已有明确授权就按其范围继续，还没指定后续目标时问一次交付选择"
                + choices + reading_note + closed_tail(feature_root, contract, manifest))
    if closed(feature_root, contract):
        # 设计开始之后材料又变了，也要先说出来。收口那一刻登记的材料指纹是这一轮的依据，
        # 而设计与叙事件都按那批料写：两份落盘记录（清单与轮次）在文件被改之后
        # 仍然彼此相等，只有按磁盘现状重算才看得见。处置是 `round`——它把这次变化
        # 记到本轮（不开新轮）。**没有登记过基准不算「变了」**：
        # 那是轮次自己缺了材料指纹，由流程契约的判据报，处置也不是同一个。
        current = contract["rounds"][-1] if contract.get("rounds") else {}
        state = material_state(feature_root, current, manifest)
        # 未导入的原件先导入：它不会因为登记了新基准就并进正文，而此后没有任何
        # 判据会再提到它——那份材料从此没人知道。这一句与收口前共用同一处。
        pending = pending_import_step(state, feature_root)
        if pending:
            return pending          # 尾巴说的就是同一件事，不再追加一遍
        base = (current.get("materials") or {}).get("digest")
        if base and state["changed"]:
            return ("refresh_round",
                    "材料在收口之后又变了：先跑 `story_flow.py round` 把这次变化登记到本轮"
                    "（它不开新轮），再继续——设计与叙事件都按本轮登记的那批料写；"
                    "材料带来的真实范围变化由 update 承接、回蓝图负责方修订"
                    + closed_tail(feature_root, contract, manifest))
        questions = questions_step(feature_root, contract)
        if questions:
            return questions
        step, action = design_stage_step(feature_root, contract)
        return step, action + closed_tail(feature_root, contract, manifest)

    current = contract["rounds"][-1]

    # **已到的材料先处理完，再谈别的**——人回答没回答都一样。
    #
    # 收件箱里躺着原件而流程往下走的话，那份料要到成文登记时才被发现，
    # 在那之前的每一个判断都建立在一份不全的材料上。文件已经在盘上，
    # 导入是脚本的活，不用问人「放好了吗」。
    # 表态与导入互不挡路：第一级的 `decide` 看的是「这一级定没定」，不看这里给的是什么。
    # 设计开始之后不走这条——那时材料再变登记到本轮，见上面 `closed` 那支。
    state = material_state(feature_root, current, manifest)
    pending = pending_import_step(state, feature_root)
    if pending:
        return pending
    if state["changed"]:
        return ("run_round",
                "材料已经变了：重跑 `story_flow.py round` 登记新一轮，再拿新材料重新盘点")
    return after_material_step(feature_root, contract)


def meeting_step(feature_root: Path, contract: dict) -> tuple[str, str] | None:
    """材料确认之后、需求分析之前：读会、出阅读件、自检。

    会议是需求材料的一种，没有自己的材料步骤：它随其它材料一起交进来、一起导入。
    没有要做的返回 None——没有会议的需求走原来的路，这一段整段不出现。
    会上有 `question` 的话题不再生成裁决关卡：结论进蓝图，没定的进 gap，当前会议结果照原话写。
    """
    seen = meeting.inspect(feature_root)
    if seen["problems"]:
        return ("fix_meeting", "会议产物自检没过，先修再读：" + "；".join(seen["problems"][:6]))
    if seen["stale"]:
        return ("refresh_meeting",
                f"纠偏差异还没出成阅读件（{'、'.join(seen['stale'])}）：逐版跑 `story_flow.py "
                "meeting-refresh --feature <名> --meeting <主名>@<sha8>`，"
                "它按差异生成 evidence.md，问题一次报全；evidence.md 不手写")
    if seen["missing"]:
        return ("read_meeting", f"会议材料已按版本留下、还没读完（{'、'.join(seen['missing'])}）："
                "按 `phases/meeting-read.md` 读 raw.md，写逐行纠偏差异 → `meeting-refresh` 出阅读件 → "
                "一份 `meeting-notes.json` 逐话题写判断（归属、原话、finding；要人定的事写成 question，"
                "由作者在质询后按必要问人条件并入集中问答或蓝图 gap），写完跑 `status`")
    return None


def meeting_result_step(feature_root: Path, contract: dict) -> tuple[str, str] | None:
    """会议判断写完、议题还没形成 doc-refresh.md：把当前的会议结果写出来。没有会议或已经写好返回 None。

    **由模型写，不由脚本合成**：哪条采纳了、影响到哪、还有什么没定，要读原话才说得清。
    脚本只核它声明的输入是不是这版 notes、每个话题有没有去向、引的原文行在不在。
    """
    notes = meeting.read_notes(feature_root, [])
    problems = refresh_problems(feature_root, notes)
    if not problems:
        return None
    return ("read_meeting",
            "会议判断已写、现在形成当前的会议结果：读 `AR/story-src/meeting-notes.json`，"
            "按原话写 `AR/story-src/doc-refresh.md`——每个话题一个 "
            "`### <版本>/<话题 id> <标题>`，说清本需求实际采纳什么、影响到哪、还有什么没定、归谁定；"
            "不属于本单或已被后续决定替代的也写一句去向。已由有效依据定下的不进 gap，未定的落蓝图 gap。"
            f"开头抄一行 `<!-- meeting-basis:{meeting_basis(notes)} -->`。"
            "要给原话就写 `<版本目录>/raw.md:L起-L止`。当前缺口："
            + "；".join(problems[:4]))


def questions_step(feature_root: Path, contract: dict) -> tuple[str, str] | None:
    """有还没答完的设计问答时停在这一步：同一组问法原样续问，不重新生成更宽的问法。

    待答与展示块由 `asks.pending_view` 的同一次读取给出：续行消息里的块就是本次要交人的那条。
    """
    ask = asks.current_design(feature_root)
    if ask is None:
        return None
    shown = asks.pending_view(feature_root, ask, contract)
    if not shown["pending"]:
        return None
    return ("await_questions",
            f"设计后必要问答还有 {len(shown['pending'])} 题没答（{shown['ask_id']}）。"
            "把返回的 ask.block 作为本次消息；只摆还没答的问题，全部答完即回原生设计续行：\n"
            + shown["block"] + "\n" + QUESTIONS_USAGE)


def after_material_step(feature_root: Path, contract: dict) -> tuple[str, str]:
    """材料已确认之后：会议 → 需求分析 →（设计后问答）→ 交给原生设计这一段。

    **不看材料新鲜度**：那是 `next_step` 在这之前判的。
    """
    current = contract["rounds"][-1]
    gates = round_gates(contract)

    # 材料。**先于任何需求分析**——材料不全时做的分析注定作废，
    # 每次补料都要重做一遍。这一级只需要材料盘点（清单 + 一句缺口判断）。
    material = last_gate(gates, "material_scope")
    if material is None or material["outcome"] == "rejected":
        step = material_step(feature_root,
                             always=len(contract.get("rounds") or []) <= 1 or material is not None)
        if step:
            return step

    # 材料已确认 → 有会议就先读会、形成当前会议结果；不做会议裁决关卡。
    meeting_now = meeting_step(feature_root, contract) or meeting_result_step(feature_root, contract)
    if meeting_now:
        return meeting_now

    # 材料已确认 → 做需求粒度分析；定位是整条范围链的起点，不再要求选项集/份表。
    if not current.get("positioning"):
        return ("run_analysis",
                "S2b 需求粒度分析（材料已确认）：需求概览 → 本部件视角 → 本 AR 定位 → "
                "待实现功能清单 → 来源初筛；定位落 `AR/story-src/.positioning.json` 后重跑 `round`。"
                "本部件的职责范围与交互方在激活知识里自述回答它的那一份，按各知识的 applies_when 找。"
                "待补：" + f"本 AR 定位 → {'/'.join(POSITIONING)}")

    # 设计后必要问答：有未答的就停在这一组问法上，全部答完即回原生设计续行。
    questions = questions_step(feature_root, contract)
    if questions:
        return questions

    # 交给设计这一段按原生蓝图的真实状态往下走；不能凭本地定位存在伪造原生准入。
    return design_stage_step(feature_root, contract)


def reading_work(feature_root: Path) -> dict:
    """本地阅读的工作集合：由 `story-build view --mode status` 从 Story 实际内容派生，不另存状态。读不出返回带 error 的结果。"""
    try:
        return _story_build_json(feature_root, "view", "--mode", "status", allow_rc1=True) or {"error": "本地阅读状态读不出"}
    except FlowError as exc:
        return {"error": str(exc)}


def reading_todo(work: dict) -> str | None:
    """本地阅读还没完成时要做什么（产品状态给的 `next`）；完成（含没有正式图）返回 None。

    先认读取错误与状态自洽，再接受完成：读不出、缺字段、带着问题说完成，都按未知说，不当完成。
    """
    problems = work.get("problems")
    if (work.get("error") or not isinstance(work.get("complete"), bool) or not isinstance(work.get("applicable"), bool)
            or not isinstance(problems, list)):
        return (f"本地阅读状态读不出（{work.get('error') or '状态缺 applicable、complete 或 problems'}），没有确认阅读图是否完成"
                "——跑 `story-build view --mode status` 查")
    if work["complete"] and not problems:
        return None
    if work["complete"]:
        return f"本地阅读状态自相矛盾（说完成却列了问题：{'；'.join(map(str, problems))}）——跑 `story-build view --mode status` 查"
    return work.get("next") or f"本地阅读没有完成：{'；'.join(map(str, problems)) or '状态没给原因'}"
