"""证据换档回执领域服务。

调查员修订田野调查报告（同一调查对象出现内容相反的新版本、各自带可定位登记编号）
时，通过换档回执办理证据状态切换。规则：

- 可定位的原件编号、新件编号与更正原因必须保留，原件、新件、在办评定都可在回执中查到；
- 只有经确认的新调查可进入生效证据，草稿/待确认的换档不得让旧证据突然失效；
- 同一份报告重复换档不会开第二份在途回执，也不会开两份同轮待复评事项；
- 换档确认后为仍在办理的濒危评估开启待复评事项，已结束的评定保持原证据版本。

证据版本切换涉及 survey / endangerment / evidence_shift 三个模块，而仓库一次事务
只回写一个模块，因此确认换档按模块拆成顺序事务，避免跨模块写入丢失。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.business import (
    EFFECTIVE_SURVEY_VERSION,
    find_survey_by_code,
    find_survey_revision,
    first_shift_for_survey,
    get_effective_survey,
    open_pending_assessments,
    open_review_for_shift,
    open_shift_for_survey,
)


class EvidenceShiftService(BaseModuleService):
    MODULE = "evidence_shift"
    ENTITY = "证据换档回执"
    OPERATION_TERM = "确认换档"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "原件编号", "新件编号", "调查对象", "更正原因",
        "原件版本", "新件版本", "登记编号", "负责人", "备注说明",
    ]
    REQUIRED_FIELDS = ["原件编号", "新件编号", "更正原因"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交换档": "待确认", "确认换档": "已确认", "撤回换档": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回换档"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        original_code = str(values.get("原件编号", "")).strip()
        revision_code = str(values.get("新件编号", "")).strip()

        original = find_survey_by_code(original_code)
        if original is None:
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   f"[拒收：原件编号「{original_code}」无法定位到田野调查报告]").strip()
            return None, ["原件编号"]

        revision = find_survey_by_code(revision_code)
        if revision is None:
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   f"[拒收：新件编号「{revision_code}」无法定位到田野调查报告]").strip()
            return None, ["新件编号"]

        # 同一调查报告的两个版本：新件与原件必须是同一调查对象下的不同记录。
        if revision["id"] == original["id"]:
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   "[拒收：新件与原件指向同一条调查报告，无法构成换档]").strip()
            return None, ["新件编号"]
        if revision.get("调查对象") != original.get("调查对象"):
            values["备注说明"] = ((values.get("备注说明") or "") +
                                   "[拒收：新件与原件的调查对象不一致，不属于同一份调查报告的修订]").strip()
            return None, ["新件编号"]

        # 幂等：同一份报告在途换档只保留首次申请，重复换档回到首次申请，不开第二份。
        existing = open_shift_for_survey(original_code)
        if existing is not None:
            existing["备注说明"] = ((existing.get("备注说明") or "") +
                                    f"[重复换档：{values.get('更正原因', '').strip() or '再次申请'}已并入首次申请]").strip()
            return existing, []

        values["调查对象"] = original.get("调查对象", "")
        values["原件版本"] = original.get("生效版本", EFFECTIVE_SURVEY_VERSION)
        values["新件版本"] = revision.get("生效版本", "")
        entry, missing = super()._create_entry(values)
        if entry is not None:
            entry["关联原件"] = original["id"]
            entry["关联新件"] = revision["id"]
        return entry, missing

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action != "确认换档":
            return super().run_action(entry_id, action)
        return self._confirm_shift(entry_id)

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "提交换档":
            if entry.get("status") != "草稿":
                return None, f"换档回执处于「{entry.get('status')}」，不能重复提交"
            entry["status"] = "待确认"
            return entry, "换档申请已提交，等待确认；确认前原证据继续有效"

        if action == "撤回换档":
            if entry.get("status") == "已确认":
                return None, "换档已确认生效，不能撤回（证据版本切换不可撤销）"
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = True
            return entry, "换档申请已撤回，原证据继续有效"

        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    # ---- 确认换档：跨三个模块的顺序事务 ----

    def _confirm_shift(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        # 预检（只读）：状态与新件确认情况，任何一项不满足都不动证据。
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") not in ("草稿", "待确认"):
            return None, f"换档回执处于「{entry.get('status')}」，不能重复确认"
        revision = find_survey_by_code(str(entry.get("新件编号", "")))
        if revision is None or revision.get("status") != "已确认":
            return None, "新调查尚未确认，只有经确认的新调查可进入生效证据"
        if find_survey_by_code(str(entry.get("原件编号", ""))) is None:
            return None, f"原件编号「{entry.get('原件编号', '')}」已无法定位，换档中止"

        survey_object = entry.get("调查对象", "")
        receipt_code = entry.get("登记编号", str(entry_id))

        # 1) 切换田野调查证据版本：旧件退出生效版本并留存，新件成为生效证据。
        with store.edit("survey"):
            previous_effective = get_effective_survey(survey_object)
            if previous_effective is not None and previous_effective["id"] != revision["id"]:
                previous_effective["生效版本"] = f"已换档-{receipt_code}"
            store.find("survey", revision["id"])["生效版本"] = EFFECTIVE_SURVEY_VERSION

        # 2) 为仍在办理的评定开启待复评（同轮只开一份），在濒危评估模块事务内落库。
        with store.edit("endangerment"):
            review = open_review_for_shift(entry_id)
            if review is None:
                review, note = self._create_rereview(entry, revision)
            else:
                note = ""

        # 3) 回执自身置为已确认并登记待复评事项编号。
        with store.edit(self.MODULE):
            confirmed = store.find(self.MODULE, entry_id)
            confirmed["status"] = "已确认"
            confirmed["pending"] = False
            confirmed["abnormal"] = False
            confirmed["待复评事项"] = review["id"] if review else None
            if note:
                confirmed["备注说明"] = ((confirmed.get("备注说明") or "") + note).strip()

        message = ("证据换档已确认，生效证据已切换并开启待复评事项"
                   if review else "证据换档已确认，生效证据已切换；无在办评定，未开启待复评")
        return self.get_entry(entry_id), message

    @staticmethod
    def _create_rereview(
        shift_entry: dict[str, Any], revision: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        """在濒危评估事务内创建待复评事项；状态变更不写成废止原评定。"""
        survey_object = shift_entry.get("调查对象", "")
        pending = open_pending_assessments(survey_object)
        if not pending:
            return None, "[无在办评定：未开启待复评，已结束评定按原证据版本留存]"

        source = pending[0]
        rows = store.rows("endangerment")
        new_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        review = {
            "id": new_id,
            "评估项目": source.get("评估项目", ""),
            "濒危等级": source.get("濒危等级", ""),
            "评估依据": source.get("评估依据", ""),
            "评估日期": source.get("评估日期", ""),
            "登记编号": f"REV-{shift_entry.get('登记编号', shift_entry['id'])}",
            "负责人": source.get("负责人", ""),
            "生效版本": revision.get("生效版本", EFFECTIVE_SURVEY_VERSION),
            "证据编号": revision.get("登记编号", ""),
            "采用证据版本": "",
            "关联原件编号": shift_entry.get("原件编号", ""),
            "换档回执": shift_entry["id"],
            "复评来源评定": source["id"],
            "备注说明": f"证据换档触发的待复评事项，原评定{source['id']}仍按原证据版本保留",
            "status": "待复评",
            "pending": True,
            "abnormal": False,
        }
        rows.append(review)
        return review, ""

    def shift_context(self, entry_id: int) -> dict[str, Any] | None:
        """供调查员修订时查到原件、新件和仍在办理的评定。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        original = find_survey_by_code(str(entry.get("原件编号", "")))
        revision = find_survey_revision(entry.get("调查对象", ""))
        return {
            "receipt": entry,
            "original_survey": original,
            "revision_survey": revision,
            "pending_assessments": open_pending_assessments(entry.get("调查对象", "")),
            "first_application": first_shift_for_survey(str(entry.get("原件编号", ""))),
        }
