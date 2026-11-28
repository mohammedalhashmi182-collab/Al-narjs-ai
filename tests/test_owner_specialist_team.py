import json
from html import unescape
import re

from fastapi.testclient import TestClient
import pytest

from src.core.owner_auth import make_session_token
from src.main import app
from src.services.team_specialists import authoring, preview

ROLES=("M4","IC6","IC4","IC2","TS-IC4","FIN-IC4","PM-IC4")

@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c

def owner():
    return {"Cookie": "narjis_owner="+make_session_token()}

def test_anonymous_cannot_see_prompts_or_execute_example(client):
    resp=client.get("/ar/agents?specialist=billing",follow_redirects=False)
    assert resp.status_code in (302,303,307)
    assert resp.headers["location"].endswith("/login")
    assert not any(role in resp.text for role in ROLES)
    for url in ("/ar/home","/api/agents"):
        html=client.get(url).text
        assert "owner-specialists" not in html
        assert not any(f'data-specialist-role="{role}"' in html for role in ROLES)
    assert client.get("/static/owner_specialist_roles.json").status_code==404

def test_owner_bilingual_navigation_and_seven_copyable_roles(client):
    for lang,label in (("ar","فريقي"),("en","My team")):
        resp=client.get(f"/{lang}/agents",headers=owner())
        assert resp.status_code==200
        assert resp.headers["cache-control"]=="private, no-store"
        assert label in resp.text
        assert 'data-team-group="core"' in resp.text
        assert 'data-team-group="specialist"' in resp.text
        assert all(f'data-specialist-role="{role}"' in resp.text for role in ROLES)
        assert resp.text.count("rows=\"9\" dir=\"rtl\" readonly")==7
        assert 'id="specialist-result"' not in resp.text

@pytest.mark.parametrize("key,role,status", [
    ("director","M4","needs_input"),
    ("quality","IC6","draft"),
    ("sales","IC4","draft"),
    ("execution","IC2","needs_input"),
    ("support","TS-IC4","escalate"),
    ("billing","FIN-IC4","escalate"),
    ("projects","PM-IC4","needs_input"),
])
def test_owner_examples_reject_then_repair_with_no_effect(client,key,role,status):
    result=preview(key,authoring()[key]["facts"])
    assert result["mode"]=="synthetic_local_rules"
    assert result["role"]==role and result["status"]==status
    assert [x["verdict"] for x in result["reviews"]]==["FAIL","PASS"]
    assert result["reviews"][0]["artifact_digest"]!=result["reviews"][1]["artifact_digest"]
    assert result["side_effects"]==[] and result["destination"]=="internal_owner_review"
    resp=client.get(f"/ar/agents?specialist={key}",headers=owner())
    assert resp.status_code==200
    assert 'id="specialist-result"' in resp.text
    rendered=json.loads(unescape(re.search(r"<pre dir=\"ltr\"[^>]*>(.*?)</pre>",resp.text,re.S)[1]))
    assert rendered==result

def test_unknown_example_not_echoed(client):
    resp=client.get("/ar/agents?specialist=%3Cscript%3Ecustom%3C%2Fscript%3E",headers=owner())
    assert resp.status_code==200
    assert "custom</script>" not in resp.text
    assert 'id="specialist-result"' not in resp.text


def test_core_cases_do_not_confirm_unapproved_actions():
    definitions=authoring()
    sales=preview("sales",definitions["sales"]["facts"])
    assert sales["result"]["quote_sar"] is None
    assert sales["result"]["reference_from_sar"] == 4999
    runner=preview("execution",definitions["execution"]["facts"])
    assert runner["result"]["published"] is False and runner["result"]["scheduled_at"] is None
    with pytest.raises(ValueError):
        preview("sales",{"real_customer":"not-allowed"})
