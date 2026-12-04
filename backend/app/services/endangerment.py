"""濒危评估领域服务：评定非遗项目濒危等级，联动经费优先级。

证据版本规则：
- 评定等级时登记实际采用的证据版本（证据编号 + 采用证据版本快照）；
- 依据的调查报告存在在途/已确认换档时，原评定不得与新版调查混合确认；
- 证据换档开启的待复评事项是独立记录，状态变更不会被记成已废止的原评定；
- 已结束的评定保留确认时的证据版本快照，仍可按原证据版本核对。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    ENDANGER_LEVELS,
    ENDANGER_FUNDING_MULTIPLIER,
    get_heritage_item_names,
    get_effective_survey,
    open_shift_for_survey,
    confirmed_shift_for_survey,
)

REVIEW_STATUS = "待复评"


class EndangermentService(BaseModuleService):
    MODULE = "endangerment"
    ENTITY = "评估档案"
    OPERATION_TERM = "评定等级"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "评估项目", "濒危等级", "评估依据", "评估日期",
        "证据编号", "采用证据版本", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["评估项目", "濒危等级", "评估依据"]
    STATUS_ORDER = ["草稿", "待确认", "待复评", "已确认", "已撤回"]
    ACTION_RULES = {"评定等级": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 校验濒危等级
        level = values.get("濒危等级", "")
        if level not in ENDANGER_LEVELS:
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   f"[提醒：濒危等级「{level}」不在标准等级列表中]").strip()
            if level:
                values["濒危等级"] = "关注"

        # 关联项目校验
        project = values.get("评估项目", "")
        if project and project not in get_heritage_item_names():
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   f"[提醒：「{project}」未在已确认非遗项目中找到]").strip()

        # 建立时登记当前可采用的生效证据（换档确认前旧证据仍为生效版本）
        evidence = self._effective_evidence_for(project)
        if evidence and not values.get("证据编号"):
            values["证据编号"] = evidence.get("登记编号", "")
            values["生效版本"] = evidence.get("生效版本", "")

        # 附加经费优先级信息
        if level in ENDANGER_FUNDING_MULTIPLIER:
            multiplier = ENDANGER_FUNDING_MULTIPLIER[level]
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   f"[经费优先级：{level}档，拨款倍率{multiplier}x]").strip()

        return super()._create_entry(values)

    @staticmethod
    def _effective_evidence_for(project: str) -> dict[str, Any] | None:
        """按评估项目找到当前生效证据版本的田野调查报告。"""
        survey = next(
            (row for row in store.rows("survey")
             if row.get("调查对象") == project and row.get("status") == "已确认"),
            None,
        )
        if survey is None:
            return None
        return get_effective_survey(project) or survey

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "评定等级":
            return self._confirm_grading(entry)
        if action == "提交确认":
            if entry.get("status") == REVIEW_STATUS:
                return None, "该档案是待复评事项，须按新版证据执行评定等级，不能回到待确认"
            entry["status"] = "待确认"
            entry["pending"] = True
            return entry, "评估档案已提交确认"

        # 撤回记录：待复评事项撤回只关闭复评，原评定仍按原证据版本留存
        is_review = entry.get("status") == REVIEW_STATUS or bool(entry.get("换档回执"))
        entry["status"] = "已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        if is_review:
            entry["备注说明"] = ((entry.get("备注说明") or "") +
                                   "[本次撤回仅关闭待复评事项，不废止原评定]").strip()
        return entry, "评估档案已撤回"

    def _confirm_grading(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        project = entry.get("评估项目", "")

        # 待复评事项：必须按换档后的新版证据确认，登记实际采用的证据版本。
        if entry.get("status") == REVIEW_STATUS:
            evidence = self._effective_evidence_for(project)
            if evidence is None:
                return None, "待复评事项缺少新版生效田野调查，无法登记采用的证据版本"
            expected_code = entry.get("证据编号") or evidence.get("登记编号", "")
            if str(evidence.get("登记编号", "")) != str(expected_code):
                return None, "当前生效证据与复评依据的新件不一致，不得把旧结论与新版调查混合确认"
            entry["证据编号"] = evidence.get("登记编号", "")
            entry["采用证据版本"] = evidence.get("生效版本", "")
            entry["生效版本"] = evidence.get("生效版本", "")
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["备注说明"] = ((entry.get("备注说明") or "") +
                                   f"[复评确认：实际采用证据版本{entry['采用证据版本']}（{entry['证据编号']}）]").strip()
            return entry, "待复评事项已按新版证据评定，原评定仍按原证据版本留存"

        if entry.get("status") not in ("草稿", "待确认"):
            return None, f"评估档案处于「{entry.get('status')}」，不能执行评定等级"

        # 原评定：所依据的调查报告若在途/已换档，旧结论不得与新版调查在一次确认里混用。
        # 以评定建立时登记的证据编号为准（换档后当前生效证据已指向新件）。
        evidence = self._effective_evidence_for(project)
        stored_code = str(entry.get("证据编号", "") or (evidence or {}).get("登记编号", ""))
        active_shift = open_shift_for_survey(stored_code) if stored_code else None
        if active_shift is not None:
            return None, (
                "该评定依据的调查报告存在在途证据换档，换档确认前不得直接确认旧结论；"
                "请等待换档回执处理后进入待复评"
            )
        confirmed_shift = confirmed_shift_for_survey(stored_code) if stored_code else None
        if confirmed_shift is not None and not entry.get("采用证据版本"):
            return None, (
                "原评定依据的证据已换档，不得与新版调查混合确认；"
                "请在换档回执开启的待复评事项中按新版证据评定"
            )

        # 登记实际采用的证据版本快照
        if evidence is not None:
            entry["证据编号"] = evidence.get("登记编号", "")
            entry["采用证据版本"] = evidence.get("生效版本", "")
            entry["生效版本"] = evidence.get("生效版本", "")

        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        level = entry.get("濒危等级", "")
        multiplier = ENDANGER_FUNDING_MULTIPLIER.get(level, 1.0)
        if multiplier >= 3.0:
            entry["备注说明"] = ((entry.get("备注说明") or "") +
                                   "[紧急：该项目濒危等级较高，建议优先拨付专项经费]").strip()
        if entry.get("采用证据版本"):
            entry["备注说明"] = ((entry.get("备注说明") or "") +
                                   f"[评定登记：实际采用证据版本{entry['采用证据版本']}]").strip()
        return entry, "评估档案已评定等级"
