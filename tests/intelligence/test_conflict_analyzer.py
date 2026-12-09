from tests.conftest import make_rule, publish_all


def test_same_exclusivity_group_is_proven_finding(client):
    make_rule(client, rule_code="A", exclusivity_group="GRP", stackable=False)
    make_rule(client, rule_code="B", exclusivity_group="GRP", stackable=False)
    publish_all(client)

    resp = client.get("/admin/promotions/conflicts")
    assert resp.status_code == 200, resp.text
    findings = resp.json()["findings"]
    matches = [f for f in findings if f["type"] == "SAME_EXCLUSIVITY_GROUP"]
    assert len(matches) == 1
    assert matches[0]["evidence"] == "PROVEN"
    assert {matches[0]["rule_a"], matches[0]["rule_b"]} == {"A", "B"}


def test_identical_targets_same_type_is_proven_finding(client):
    make_rule(
        client, rule_code="A", rule_type="PERCENTAGE",
        definition={"target": {"categories": [1]}, "percent_bps": 1000},
    )
    make_rule(
        client, rule_code="B", rule_type="PERCENTAGE",
        definition={"target": {"categories": [1]}, "percent_bps": 500},
    )
    publish_all(client)

    resp = client.get("/admin/promotions/conflicts")
    findings = resp.json()["findings"]
    matches = [f for f in findings if f["type"] == "OVERLAPPING_TARGETS" and f["evidence"] == "PROVEN"]
    assert len(matches) == 1


def test_redundant_rule_detected(client):
    definition = {"target": {"categories": [2]}, "percent_bps": 750}
    make_rule(client, rule_code="A", definition=definition)
    make_rule(client, rule_code="B", definition=definition)
    publish_all(client)

    resp = client.get("/admin/promotions/conflicts")
    findings = resp.json()["findings"]
    matches = [f for f in findings if f["type"] == "REDUNDANT_RULE"]
    assert len(matches) == 1
    assert matches[0]["evidence"] == "PROVEN"


def test_no_findings_for_unrelated_rules(client):
    # categories 1 and 2 both appear in the sample cart corpus, so this
    # also implicitly checks that reachable, non-overlapping rules are not
    # flagged as POTENTIALLY_UNREACHABLE.
    make_rule(client, rule_code="A", definition={"target": {"categories": [1]}, "percent_bps": 1000})
    make_rule(client, rule_code="B", definition={"target": {"categories": [2]}, "percent_bps": 500})
    publish_all(client)

    resp = client.get("/admin/promotions/conflicts")
    assert resp.status_code == 200
    assert resp.json()["findings"] == []


def test_conflicts_404_when_no_published_version(client):
    resp = client.get("/admin/promotions/conflicts")
    assert resp.status_code == 404


def test_conflicts_draft_source(client):
    make_rule(client, rule_code="A", exclusivity_group="GRP", stackable=False)
    make_rule(client, rule_code="B", exclusivity_group="GRP", stackable=False)
    resp = client.get("/admin/promotions/conflicts", params={"source": "draft"})
    assert resp.status_code == 200, resp.text
    findings = resp.json()["findings"]
    assert any(f["type"] == "SAME_EXCLUSIVITY_GROUP" for f in findings)
