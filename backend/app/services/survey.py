"""田野调查领域服务：记录实地考察发现，触发修复建议，并维护证据版本。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    EFFECTIVE_SURVEY_VERSION,
    check_survey_triggers_restoration,
)


class SurveyService(BaseModuleService):
    MODULE = "survey"
    ENTITY = "调查报告"
    OPERATION_TERM = "提交报告"
    ACTION_HOLD = None
    LIST_FIELDS = ["调查地点", "调查对象", "发现内容", "调查日期", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["调查地点", "调查对象", "发现内容"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交报告": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        findings = values.get("发现内容", "")
        if check_survey_triggers_restoration(findings):
            values["备注说明"] = (values.get("备注说明", "") +
                                   "[建议：发现内容涉及病害，建议启动修复保护]").strip()
        return super()._create_entry(values)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        result = super()._run_action(entry_id, action)
        entry, message = result
        if entry is not None and action == "提交报告" and entry.get("status") == "已确认":
            # 同一调查对象已有生效证据时，新确认的报告只能是修订候选，不能顶掉旧证据。
            sibling_effective = any(
                row["id"] != entry["id"]
                and row.get("调查对象") == entry.get("调查对象")
                and row.get("status") == "已确认"
                and str(row.get("生效版本", "")) == EFFECTIVE_SURVEY_VERSION
                for row in store.rows(self.MODULE)
            )
            if sibling_effective:
                entry["生效版本"] = f"修订候选-{entry_id}"
                entry["备注说明"] = ((entry.get("备注说明") or "") +
                                       "[修订版已确认但未生效：需经证据换档回执确认后才能成为生效证据]").strip()
            elif not entry.get("生效版本"):
                entry["生效版本"] = EFFECTIVE_SURVEY_VERSION
        return result
