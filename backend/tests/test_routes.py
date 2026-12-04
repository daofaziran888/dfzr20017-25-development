"""API路由集成测试：验证所有HTTP接口正常工作。"""
from __future__ import annotations

import pytest


@pytest.fixture
def client(reset_store):
    """创建测试客户端（在store初始化之后）。"""
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


def test_health_check(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True


def test_overview(client):
    response = client.get("/api/overview")
    assert response.status_code == 200
    data = response.json()
    assert "cards" in data
    assert "modules" in data


def test_create_and_list(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True

    response = client.get("/api/heritage_item")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] > 0


def test_create_missing_fields(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "测试"}
    })
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False


def test_run_action(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = response.json()["entry"]["id"]

    response = client.post(f"/api/heritage_item/{eid}/actions", json={"action": "提交确认"})
    assert response.status_code == 200
    assert response.json()["ok"] is True

    response = client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_invalid_module(client):
    response = client.get("/api/nonexistent")
    assert response.status_code == 404


def test_export_csv(client):
    response = client.get("/api/heritage_item/export")
    assert response.status_code == 200
    assert "text/csv" in response.headers.get("content-type", "")


def test_get_entry(client):
    response = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = response.json()["entry"]["id"]

    response = client.get(f"/api/heritage_item/{eid}")
    assert response.status_code == 200
    assert response.json()["项目名称"] == "苏绣"


# ---- 跨模块API测试 ----

def test_business_heritage_items(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "剪纸", "所属类别": "传统美术", "申报地区": "河北省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    response = client.get("/api/business/heritage-items")
    assert response.status_code == 200
    items = response.json()
    assert "剪纸" in items


def test_business_training_quota(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    i_resp = client.post("/api/inheritor", json={
        "values": {"姓名": "李秀兰", "代表技艺": "苏绣", "传承谱系": "第四代", "认定级别": "县级"}
    })
    iid = i_resp.json()["entry"]["id"]
    client.post(f"/api/inheritor/{iid}/actions", json={"action": "认定传承人"})

    response = client.get("/api/business/training-quota?master=李秀兰")
    assert response.status_code == 200
    data = response.json()
    assert data["quota"] == 2


def test_business_funding_priority(client):
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    e_resp = client.post("/api/endangerment", json={
        "values": {"评估项目": "皮影戏", "濒危等级": "严重濒危", "评估依据": "仅存2人", "评估日期": "2026-01-01"}
    })
    eid2 = e_resp.json()["entry"]["id"]
    client.post(f"/api/endangerment/{eid2}/actions", json={"action": "评定等级"})

    response = client.get("/api/business/funding-priority?project=皮影戏")
    assert response.status_code == 200
    data = response.json()
    assert data["priority"] == "高"
    assert data["recommended_funding"] == 500000


def test_business_aggregate(client):
    response = client.get("/api/business/aggregate/2026")
    assert response.status_code == 200
    data = response.json()
    assert data["report_year"] == "2026"
    assert "module_summary" in data


def test_funding_with_endangerment_flow(client):
    """完整工作流：非遗项目 -> 濒危评估 -> 专项经费"""
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省"}
    })
    eid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{eid}/actions", json={"action": "录入项目"})

    e_resp = client.post("/api/endangerment", json={
        "values": {"评估项目": "皮影戏", "濒危等级": "严重濒危", "评估依据": "仅存2人", "评估日期": "2026-01-01"}
    })
    eeid = e_resp.json()["entry"]["id"]
    client.post(f"/api/endangerment/{eeid}/actions", json={"action": "评定等级"})

    resp = client.post("/api/funding", json={
        "values": {"拨款项目": "皮影戏", "拨付金额": 200000, "用途说明": "抢救性保护", "拨付日期": "2026-02-01"}
    })
    assert resp.json()["ok"] is True
    entry = resp.json()["entry"]
    assert "低于建议" in entry.get("备注说明", "")


def test_heritage_skill_training_flow(client):
    """完整工作流：非遗项目 -> 传承人 -> 技艺实录 -> 授徒"""
    h_resp = client.post("/api/heritage_item", json={
        "values": {"项目名称": "苏绣", "所属类别": "传统美术", "申报地区": "江苏省"}
    })
    hid = h_resp.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{hid}/actions", json={"action": "录入项目"})

    i_resp = client.post("/api/inheritor", json={
        "values": {"姓名": "李秀兰", "代表技艺": "苏绣", "传承谱系": "第四代", "认定级别": "省级"}
    })
    iid = i_resp.json()["entry"]["id"]
    client.post(f"/api/inheritor/{iid}/actions", json={"action": "认定传承人"})

    s_resp = client.post("/api/skill_record", json={
        "values": {"关联项目": "苏绣", "记录日期": "2026-01-15", "记录形式": "视频录像", "存储位置": "/videos/suxiu.mp4"}
    })
    assert s_resp.json()["ok"] is True

    t_resp = client.post("/api/training", json={
        "values": {"师傅姓名": "李秀兰", "徒弟姓名": "学徒A", "传授技艺": "苏绣", "学习周期": "3年"}
    })
    assert t_resp.json()["ok"] is True


# ---- 证据换档回执接口测试 ----

def _prepare_opposite_surveys(client):
    """同一调查报告两个内容相反版本，并各有在办与已结束评定。"""
    h = client.post("/api/heritage_item", json={
        "values": {"项目名称": "皮影戏", "所属类别": "传统戏剧", "申报地区": "陕西省"}
    })
    hid = h.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{hid}/actions", json={"action": "录入项目"})

    old = client.post("/api/survey", json={"values": {
        "调查地点": "渭南", "调查对象": "皮影戏", "发现内容": "传承正常",
        "登记编号": "SURV-OLD-9",
    }}).json()["entry"]
    client.post(f"/api/survey/{old['id']}/actions", json={"action": "提交报告"})

    new = client.post("/api/survey", json={"values": {
        "调查地点": "渭南", "调查对象": "皮影戏", "发现内容": "技艺濒临失传",
        "登记编号": "SURV-NEW-9",
    }}).json()["entry"]
    client.post(f"/api/survey/{new['id']}/actions", json={"action": "提交报告"})

    finished = client.post("/api/endangerment", json={"values": {
        "评估项目": "皮影戏", "濒危等级": "安全", "评估依据": "旧版调查",
    }}).json()["entry"]
    client.post(f"/api/endangerment/{finished['id']}/actions", json={"action": "评定等级"})

    pending = client.post("/api/endangerment", json={"values": {
        "评估项目": "皮影戏", "濒危等级": "关注", "评估依据": "在办评定",
    }}).json()["entry"]
    return old, new, finished, pending


def test_evidence_shift_context_endpoint(client):
    old, new, _, pending = _prepare_opposite_surveys(client)

    resp = client.get("/api/business/evidence-shift/context", params={"original_code": "SURV-OLD-9"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["original_survey"]["id"] == old["id"]
    assert data["revision_survey"]["id"] == new["id"]
    assert any(item["id"] == pending["id"] for item in data["pending_assessments"])

    missing = client.get("/api/business/evidence-shift/context", params={"original_code": "NOPE"})
    assert missing.json()["ok"] is False


def test_evidence_shift_full_workflow_via_api(client):
    old, new, finished, pending = _prepare_opposite_surveys(client)

    # 草稿换档阶段旧证据仍有效
    shift = client.post("/api/evidence_shift", json={"values": {
        "原件编号": "SURV-OLD-9", "新件编号": "SURV-NEW-9", "更正原因": "复核更正",
    }}).json()
    assert shift["ok"] is True
    sid = shift["entry"]["id"]
    assert shift["entry"]["status"] == "草稿"
    assert client.get(f"/api/survey/{old['id']}").json()["生效版本"] == "v1"

    # 恢复查询回到首次申请；重复换档不开第二份
    again = client.post("/api/evidence_shift", json={"values": {
        "原件编号": "SURV-OLD-9", "新件编号": "SURV-NEW-9", "更正原因": "再次申请",
    }}).json()
    assert again["entry"]["id"] == sid
    first = client.get("/api/business/evidence-shift/first-application",
                       params={"original_code": "SURV-OLD-9"})
    assert first.json()["application"]["id"] == sid

    # 确认换档后证据切换、待复评开启
    confirmed = client.post(f"/api/evidence_shift/{sid}/actions", json={"action": "确认换档"})
    assert confirmed.json()["ok"] is True
    assert client.get(f"/api/survey/{new['id']}").json()["生效版本"] == "v1"
    assert client.get(f"/api/survey/{old['id']}").json()["生效版本"] != "v1"

    reviews = client.get("/api/endangerment", params={"status": "待复评"}).json()["items"]
    assert len(reviews) == 1
    review_id = reviews[0]["id"]
    assert reviews[0]["复评来源评定"] == pending["id"]

    # 待复评评定等级登记新版证据版本；原评定不被废止
    graded = client.post(f"/api/endangerment/{review_id}/actions", json={"action": "评定等级"})
    assert graded.json()["ok"] is True
    assert graded.json()["entry"]["采用证据版本"] == "v1"
    assert graded.json()["entry"]["证据编号"] == "SURV-NEW-9"
    assert client.get(f"/api/endangerment/{pending['id']}").json()["status"] == "草稿"
    assert client.get(f"/api/endangerment/{finished['id']}").json()["证据编号"] == "SURV-OLD-9"


def test_evidence_shift_rejects_unconfirmed_revision_via_api(client):
    h = client.post("/api/heritage_item", json={
        "values": {"项目名称": "剪纸", "所属类别": "传统美术", "申报地区": "河北省"}
    })
    hid = h.json()["entry"]["id"]
    client.post(f"/api/heritage_item/{hid}/actions", json={"action": "录入项目"})

    old = client.post("/api/survey", json={"values": {
        "调查地点": "蔚县", "调查对象": "剪纸", "发现内容": "传承正常", "登记编号": "S-A",
    }}).json()["entry"]
    client.post(f"/api/survey/{old['id']}/actions", json={"action": "提交报告"})
    draft_new = client.post("/api/survey", json={"values": {
        "调查地点": "蔚县", "调查对象": "剪纸", "发现内容": "相反发现", "登记编号": "S-B",
    }}).json()["entry"]  # 保持草稿

    shift = client.post("/api/evidence_shift", json={"values": {
        "原件编号": "S-A", "新件编号": "S-B", "更正原因": "更正",
    }}).json()["entry"]
    result = client.post(f"/api/evidence_shift/{shift['id']}/actions", json={"action": "确认换档"})
    assert result.json()["ok"] is False
    assert "新调查尚未确认" in result.json()["message"]
    # 旧证据未受影响
    assert client.get(f"/api/survey/{old['id']}").json()["生效版本"] == "v1"