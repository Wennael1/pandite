"""Cause des inconnus et catégorie des résultats (hors ligne)."""
import pytest

from app.core.models import Result
from app.core.status import annotate, classify_error


@pytest.mark.parametrize("error,cause", [
    ("temps dépassé", "timeout"), ("timeout (15s)", "timeout"), ("Module execution timed out after 25.0s", "timeout"),
    ("ReadTimeout", "timeout"), ("Caught by WAF (403)", "blocked"), ("réponse ambiguë (HTTP 403)", "blocked"),
    ("ConnectError", "network"), ("Failed to perform, curl: (35) Recv failure", "network"),
    ("Rate limited by Firefox (429)", "quota"), ("connexion Google requise : connectez…", "action_required"),
    ("Unexpected response pattern", "error"), (None, "error"),
])
def test_classify(error, cause):
    assert classify_error(error) == cause


def test_annotate_categories_and_causes():
    login = annotate(Result(module="ghunt", platform="G", exists=None, data={"action": "login_required"},
                            error="connexion Google requise"), "ghunt")
    assert login.status_detail == "action_required" and login.category == "account"
    assert annotate(Result(module="dns_mx", platform="D", exists=True), "dns_mx").category == "info"
    link = annotate(Result(module="name_links", platform="Google", exists=None, data={"kind": "search_link"}),
                    "name_links")
    assert link.category == "link"
    net = annotate(Result(module="user_scanner", platform="S", exists=None, error="ConnectTimeout"), "user_scanner")
    assert net.status_detail == "timeout"
    found = annotate(Result(module="wmn", platform="X", exists=True), "wmn")
    assert found.status_detail is None
