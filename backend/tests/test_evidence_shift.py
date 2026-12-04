"""证据换档回执与濒危评估证据版本联动的领域测试。

覆盖需求：
- 调查员提交修订时可查到原件、新件和仍在办理的评定；
- 只有经确认的新调查可进入生效证据，草稿不得让旧证据突然失效；
- 可定位的原件编号和更正原因保留；
- 评定回执不能把旧结论与新版调查混在一次确认里；
- 已结束的评定仍能按原证据版本核对；
- 重复换档不开两份同轮待复评事项，恢复查询回到首次申请；
- 待复评评定等级时登记实际采用的证据版本；
- 待复评的状态变更不能被记成已废止的原评定。
"""
from __future__ import annotations

import pytest


@pytest.fixture
def scenario():
    """构造同一调查报告两个内容相反版本、以及在办与已结束两份评定的场景。"""
    from app.services.heritage_item import HeritageItemService
    from app.services.survey import SurveyService
    from app.services.endangerment import EndangermentService

    HeritageItemService().create_entry({
        "项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省",
    })
    HeritageItemService().run_action(1, "录入项目")

    survey_svc = SurveyService()
    old_survey, _ = survey_svc.create_entry({
        "调查地点": "渭南", "调查对象": "皮影戏",
        "发现内容": "传承活动正常，未发现濒危迹象",
        "调查日期": "2026-01-01", "登记编号": "SURV-OLD-1",
    })
    survey_svc.run_action(old_survey["id"], "提交报告")

    new_survey, _ = survey_svc.create_entry({
        "调查地点": "渭南", "调查对象": "皮影戏",
        "发现内容": "传承人相继离世，技艺濒临失传（与旧版结论相反）",
        "调查日期": "2026-03-01", "登记编号": "SURV-NEW-1",
    })
    # 新件尚未确认时，旧证据必须保持生效
    assert survey_svc.get_entry(old_survey["id"])["生效版本"] == "v1"

    end_svc = EndangermentService()
    finished, _ = end_svc.create_entry({
        "评估项目": "皮影戏", "濒危等级": "安全", "评估依据": "依据旧版调查 SURV-OLD-1",
        "评估日期": "2026-02-01",
    })
    end_svc.run_action(finished["id"], "评定等级")  # 专家已打开旧版并提交评定（已结束）

    in_progress, _ = end_svc.create_entry({
        "评估项目": "皮影戏", "濒危等级": "关注", "评估依据": "办理中的评定",
        "评估日期": "2026-03-10",
    })  # 保持草稿，即仍在办理
    return {
        "survey": survey_svc,
        "endangerment": end_svc,
        "old_survey_id": old_survey["id"],
        "new_survey_id": new_survey["id"],
        "finished_id": finished["id"],
        "in_progress_id": in_progress["id"],
    }


def _create_shift(reason: str = "现场复核更正发现内容"):
    from app.services.evidence_shift import EvidenceShiftService
    svc = EvidenceShiftService()
    entry, missing = svc.create_entry({
        "原件编号": "SURV-OLD-1",
        "新件编号": "SURV-NEW-1",
        "更正原因": reason,
    })
    return svc, entry, missing


def test_draft_shift_keeps_old_evidence_in_force(scenario):
    """草稿/待确认换档不得让旧证据突然失去效力。"""
    from app.business import get_effective_survey
    svc, entry, missing = _create_shift()
    assert missing == []
    assert entry["status"] == "草稿"

    effective = get_effective_survey("皮影戏")
    assert effective["id"] == scenario["old_survey_id"]
    assert effective["生效版本"] == "v1"

    svc.run_action(entry["id"], "提交换档")
    effective = get_effective_survey("皮影戏")
    assert effective["id"] == scenario["old_survey_id"]


def test_shift_requires_locatable_codes_and_reason(scenario):
    """可定位的原件编号、新件编号和更正原因必须保留，无法定位即拒收。"""
    from app.services.evidence_shift import EvidenceShiftService
    svc = EvidenceShiftService()

    entry, missing = svc.create_entry({
        "原件编号": "NOT-EXIST", "新件编号": "SURV-NEW-1", "更正原因": "更正",
    })
    assert entry is None and "原件编号" in missing

    entry, missing = svc.create_entry({
        "原件编号": "SURV-OLD-1", "新件编号": "SURV-NEW-1", "更正原因": "   ",
    })
    assert entry is None and "更正原因" in missing


def test_shift_rejects_different_report_pair(scenario):
    """新件与原件不属于同一份调查报告（调查对象不同）时拒收。"""
    from app.services.survey import SurveyService
    from app.services.evidence_shift import EvidenceShiftService
    other, _ = SurveyService().create_entry({
        "调查地点": "苏州", "调查对象": "苏绣",
        "发现内容": "另一个项目的调查", "登记编号": "SURV-OTHER-1",
    })
    SurveyService().run_action(other["id"], "提交报告")

    svc = EvidenceShiftService()
    entry, missing = svc.create_entry({
        "原件编号": "SURV-OLD-1", "新件编号": "SURV-OTHER-1", "更正原因": "更正",
    })
    assert entry is None and "新件编号" in missing


def test_confirm_shift_rejects_unconfirmed_revision(scenario):
    """只有经确认的新调查可进入生效证据。"""
    svc, entry, _ = _create_shift()
    result, message = svc.run_action(entry["id"], "确认换档")
    assert result is None
    assert "新调查尚未确认" in message


def test_full_shift_flow_swaps_evidence_and_opens_one_review(scenario):
    """确认换档：切换生效证据、保留原件编号与更正原因、只开一份待复评。"""
    from app.business import get_effective_survey
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")

    svc, entry, _ = _create_shift("复核确认传承人锐减")
    confirmed, message = svc.run_action(entry["id"], "确认换档")
    assert confirmed is not None and confirmed["status"] == "已确认"
    assert confirmed["原件编号"] == "SURV-OLD-1"
    assert "复核确认传承人锐减" in confirmed["更正原因"]

    # 旧件退出生效版本但记录保留，新件成为 v1 生效证据
    old_row = scenario["survey"].get_entry(scenario["old_survey_id"])
    new_row = scenario["survey"].get_entry(scenario["new_survey_id"])
    assert old_row["生效版本"] != "v1" and old_row["发现内容"]
    assert new_row["生效版本"] == "v1"
    assert get_effective_survey("皮影戏")["id"] == scenario["new_survey_id"]

    # 仅在办评定产生一份待复评，已结束评定不参与
    reviews = [r for r in scenario["endangerment"].list_entries()[0]
               if r.get("status") == "待复评"]
    assert len(reviews) == 1
    review = reviews[0]
    assert review["换档回执"] == entry["id"]
    assert review["复评来源评定"] == scenario["in_progress_id"]
    assert confirmed["待复评事项"] == review["id"]

    # 原在办评定没有被改成废止状态
    source = scenario["endangerment"].get_entry(scenario["in_progress_id"])
    assert source["status"] == "草稿"


def test_duplicate_shift_returns_first_application(scenario):
    """重复换档不会为同一份报告开第二份在途回执。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, first, _ = _create_shift("第一次更正原因")

    again, _ = svc.create_entry({
        "原件编号": "SURV-OLD-1", "新件编号": "SURV-NEW-1", "更正原因": "第二次更正原因",
    })
    assert again["id"] == first["id"]
    same_report = [r for r in svc.list_entries()[0] if r.get("原件编号") == "SURV-OLD-1"]
    assert len(same_report) == 1
    assert "第二次更正原因" in again["备注说明"]

    # 恢复查询回到首次申请
    from app.business import first_shift_for_survey
    assert first_shift_for_survey("SURV-OLD-1")["id"] == first["id"]


def test_repeat_confirm_does_not_open_second_review(scenario):
    """同轮换档只开一份待复评事项。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()
    svc.run_action(entry["id"], "确认换档")

    # 再次确认同一回执应被拒绝，而不是再开一份待复评
    again, message = svc.run_action(entry["id"], "确认换档")
    assert again is None and "不能重复确认" in message
    reviews = [r for r in scenario["endangerment"].list_entries()[0]
               if r.get("status") == "待复评"]
    assert len(reviews) == 1


def test_old_conclusion_cannot_mix_with_new_survey(scenario):
    """换档在途时原评定不能直接确认；换档后也不能把旧结论与新版调查混认。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()

    # 在途换档：在办评定直接评定等级被拒
    blocked, message = scenario["endangerment"].run_action(
        scenario["in_progress_id"], "评定等级")
    assert blocked is None and "在途证据换档" in message

    svc.run_action(entry["id"], "确认换档")
    # 换档完成后原评定仍不能按旧结论确认，须走待复评
    blocked, message = scenario["endangerment"].run_action(
        scenario["in_progress_id"], "评定等级")
    assert blocked is None and "混合确认" in message


def test_finished_assessment_keeps_original_evidence_version(scenario):
    """已结束的评定仍能按原证据版本核对，且不被换档改动。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()
    svc.run_action(entry["id"], "确认换档")

    finished = scenario["endangerment"].get_entry(scenario["finished_id"])
    assert finished["status"] == "已确认"
    assert finished["证据编号"] == "SURV-OLD-1"
    assert finished["采用证据版本"] == "v1"


def test_review_grading_registers_adopted_evidence_version(scenario):
    """待复评事项评定等级时登记实际采用的（新版）证据版本。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()
    svc.run_action(entry["id"], "确认换档")

    review = next(r for r in scenario["endangerment"].list_entries()[0]
                  if r.get("status") == "待复评")
    assert review["采用证据版本"] == ""  # 复评前尚未登记采用版本

    graded, message = scenario["endangerment"].run_action(review["id"], "评定等级")
    assert graded is not None and graded["status"] == "已确认"
    assert graded["证据编号"] == "SURV-NEW-1"
    assert graded["采用证据版本"] == "v1"
    assert "复评确认" in graded["备注说明"]

    # 原评定依旧独立保留，没有被记成废止
    source = scenario["endangerment"].get_entry(scenario["in_progress_id"])
    assert source["status"] == "草稿"


def test_review_withdrawal_does_not_repeal_original(scenario):
    """待复评的状态变更（撤回）不能被记成已经废止的原评定。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()
    svc.run_action(entry["id"], "确认换档")

    review = next(r for r in scenario["endangerment"].list_entries()[0]
                  if r.get("status") == "待复评")
    withdrawn, _ = scenario["endangerment"].run_action(review["id"], "撤回记录")
    assert withdrawn["status"] == "已撤回"
    assert "不废止原评定" in withdrawn["备注说明"]

    source = scenario["endangerment"].get_entry(scenario["in_progress_id"])
    assert source["status"] == "草稿"


def test_review_cannot_go_back_to_pending(scenario):
    """待复评事项不能回到普通待确认流程。"""
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")
    svc, entry, _ = _create_shift()
    svc.run_action(entry["id"], "确认换档")

    review = next(r for r in scenario["endangerment"].list_entries()[0]
                  if r.get("status") == "待复评")
    result, message = scenario["endangerment"].run_action(review["id"], "提交确认")
    assert result is None and "待复评" in message


def test_shift_without_pending_assessment_leaves_finished_intact(scenario):
    """没有在办评定时换档不开启待复评，已结束评定按原证据版本留存。"""
    scenario["endangerment"].run_action(scenario["in_progress_id"], "撤回记录")
    scenario["survey"].run_action(scenario["new_survey_id"], "提交报告")

    svc, entry, _ = _create_shift()
    confirmed, _ = svc.run_action(entry["id"], "确认换档")
    assert confirmed["待复评事项"] is None
    assert "无在办评定" in confirmed["备注说明"]
    assert scenario["endangerment"].get_entry(scenario["finished_id"])["status"] == "已确认"


def test_shift_context_lists_original_revision_and_pending(scenario):
    """调查员提交修订时能查到原件、新件和仍在办理的评定。"""
    svc, entry, _ = _create_shift()
    context = svc.shift_context(entry["id"])
    assert context["original_survey"]["登记编号"] == "SURV-OLD-1"
    assert context["revision_survey"]["登记编号"] == "SURV-NEW-1"
    pending_ids = [r["id"] for r in context["pending_assessments"]]
    assert scenario["in_progress_id"] in pending_ids
    assert scenario["finished_id"] not in pending_ids
    assert context["first_application"]["id"] == entry["id"]
