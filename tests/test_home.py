"""FOCUS home and compatibility for existing Work bookmarks."""
import re
from datetime import date, datetime, timedelta

from app.models import ActionItem

from .conftest import login


def test_home_requires_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_home_shows_my_active_work_dashboard(client, db_session, member_user, other_member):
    for status in ("not_started", "in_progress", "blocked", "completed"):
        db_session.add(ActionItem(
            requested_by_id=other_member.id, assignee_id=member_user.id,
            title=f"My {status} item", description="", status=status,
            blocked_reason="Waiting on a dependency" if status == "blocked" else "",
        ))
    db_session.add(ActionItem(
        requested_by_id=member_user.id, assignee_id=other_member.id,
        title="Delegated item", description="", status="in_progress",
    ))
    db_session.commit()
    login_response = login(client, member_user)

    r = client.get(login_response.headers["location"], follow_redirects=False)
    work = client.get("/work?person=me")
    assert r.status_code == 200
    assert "<h1>My Work</h1>" in r.text
    assert "<h2>Action Items</h2>" in r.text
    assert r.text.index("My Work at a glance") < r.text.index("<h2>Action Items</h2>")
    assert r.context["my_status_counts"] == {
        "not_started": 1, "in_progress": 1, "blocked": 1, "completed": 1,
    }
    assert "My Work at a glance" in work.text
    assert '<div class="kpi-n">4</div>' in r.text
    for filter_id in ("status_filter", "person"):
        assert f'id="{filter_id}"' not in r.text
        assert f'id="{filter_id}"' in work.text
    assert "Team workload" not in r.text
    assert "/presentations" not in r.text
    assert r.template.name == work.template.name
    assert (r.context["person_sel"], r.context["status_sel"]) == ("me", "open")
    assert {row["item"].title for row in r.context["item_rows"]} == {
        "My not_started item", "My in_progress item", "My blocked item",
    }
    assert [row["item"].id for row in r.context["item_rows"]] == [
        row["item"].id for row in work.context["item_rows"]
    ]


def test_home_shows_dashboard_empty_state(client, member_user):
    login(client, member_user)
    r = client.get("/")
    assert "No active action items." in r.text
    assert r.context["my_status_counts"] == {
        "not_started": 0, "in_progress": 0, "blocked": 0, "completed": 0,
    }


def test_legacy_work_filters_redirect_preserving_query(client, member_user):
    login(client, member_user)
    r = client.get("/?status_filter=completed&person=me", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/work?status_filter=completed&person=me"


def test_work_creation_redirects_stay_in_work(client, member_user):
    login(client, member_user)
    for url, data in (
        ("/action-items", {"title": "New task"}),
        ("/action-items", {"description": "New action item", "assignee_id": member_user.id}),
    ):
        r = client.post(url, data=data, follow_redirects=False)
        assert r.headers["location"] == "/work?status_filter=open&person=me"


def test_subpath_home_links_and_legacy_redirect(client, member_user, monkeypatch):
    from app import config
    from app.web import templates

    monkeypatch.setattr(config, "ROOT_PATH", "/focus")
    monkeypatch.setitem(templates.env.globals, "rp", "/focus")
    login(client, member_user)
    r = client.get("/")
    assert 'href="/focus/users/me/executive?days=30"' in r.text
    assert 'href="/focus/action-items/new"' in r.text
    r = client.get("/?person=me", follow_redirects=False)
    assert r.headers["location"] == "/focus/work?person=me"


def test_home_timeline_bars_end_on_due_dates(client, db_session, member_user):
    today = date.today()
    created = datetime.combine(today - timedelta(days=10), datetime.min.time())
    for title, due in (("Soon", today + timedelta(days=4)), ("Late", today - timedelta(days=2)),
                       ("Last", today + timedelta(days=9)), ("Undated", None)):
        db_session.add(ActionItem(requested_by_id=member_user.id, assignee_id=member_user.id,
                                  title=title, description="", due_date=due, created_at=created))
    db_session.commit()
    login(client, member_user)

    home = client.get("/").text
    # Axis spans created (day -10) through the latest due date (day +9): 20 days.
    bars = re.findall(r'title="(\w+)">\w+</a>\s*<div class="timeline-track">.*?'
                      r'class="timeline-bar[^"]*"\s*style="left: ([\d.]+)%; width: ([\d.]+)%"', home, re.S)
    assert [(t, float(left), float(width)) for t, left, width in bars] == [
        ("Late", 0.0, 45.0), ("Soon", 0.0, 75.0), ("Last", 0.0, 100.0),
    ]
    assert "timeline-bar status-not_started overdue" in home
    assert "1 action item without a due date is not shown." in home
    assert "Due date timeline" not in client.get("/work?person=me").text
