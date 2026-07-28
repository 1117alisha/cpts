"""
Material request + approval-routing (DT-1) integration tests.
"""

from helpers import login, create_request, approve_request, request_status


def test_create_request_starts_pending(client):
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, 3000)
    assert request_status(req) == "Pending"


def test_small_value_request_needs_only_pm(client):
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, 3000)          # < 5,000 -> PM only
    approve_request(client, "pm@cpts.ae", req)
    assert request_status(req) == "Approved"


def test_mid_value_request_needs_pm_then_prm(client):
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, 20000)         # 5,000-50,000 -> PM + PrM

    approve_request(client, "pm@cpts.ae", req)
    assert request_status(req) == "Pending", "still pending after PM only"

    approve_request(client, "prm@cpts.ae", req)
    assert request_status(req) == "Approved", "approved once PrM signs too"
