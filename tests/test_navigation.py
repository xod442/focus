"""Shared navigation destinations and role-based visibility."""
import pytest

from app.models import ActionItem, ActionItemNote, ReviewNote

from .conftest import login


@pytest.mark.parametrize("user_fixture", ["member_user", "manager_user", "admin_user"])
def test_navigation_groups_account_and_staff_links(client, request, user_fixture):
    user = request.getfixturevalue(user_fixture)
    login(client, user)

    r = client.get("/")
    assert r.status_code == 200
    assert 'aria-label="Main navigation"' in r.text
    assert 'aria-controls="primary-nav"' in r.text
    assert 'href="/" aria-current="page">Home' in r.text
    navigation, after_navigation = r.text.split("</nav>", 1)
    assert 'href="/team">Team</a>' in navigation
    assert 'href="/review">Review</a>' in navigation
    assert 'href="/work"' not in navigation
    assert 'href="/presentations"' not in navigation
    assert '<summary>Account</summary>' in navigation
    header_after_navigation = after_navigation.split("</header>", 1)[0]
    assert 'aria-label="Signed-in user"' in header_after_navigation
    assert f'<span class="account-email">{user.email}</span>' in header_after_navigation
    assert f'<span class="account-role">{user.role}</span>' in header_after_navigation
    assert 'href="/account/password"' in r.text
    assert 'method="post" action="/logout"' in r.text
    assert ('<summary>Manage</summary>' in r.text) == (user.role != "member")
    assert ('href="/admin/log"' in r.text) == (user.role != "member")


def test_navigation_marks_metrics_active(client, member_user):
    login(client, member_user)
    r = client.get("/metrics")
    assert 'href="/metrics" aria-current="page">Metrics' in r.text
    assert 'href="/" aria-current="page"' not in r.text


def test_team_tab_shows_only_workload(client, member_user):
    login(client, member_user)
    r = client.get("/team")
    assert r.status_code == 200
    assert 'href="/team" aria-current="page">Team</a>' in r.text
    assert "<h1>Team workload</h1>" in r.text
    assert f'href="/work?person={member_user.id}">{member_user.email}</a>' in r.text
    assert "My Messages" not in r.text
    assert "<h2>Action Items</h2>" not in r.text
    assert 'class="filter-bar"' not in r.text
    assert 'href="/action-items/new"' not in r.text
    assert 'id="work-transfer"' not in r.text


def test_team_requires_login(client):
    r = client.get("/team", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_review_lists_only_active_items_across_team(client, db_session, member_user, other_member):
    db_session.add_all([
        ActionItem(requested_by_id=member_user.id, assignee_id=member_user.id,
                   title="My completed commitment", description="", status="completed"),
        ActionItem(requested_by_id=member_user.id, assignee_id=other_member.id,
                   title="Teammate's blocker", description="", status="blocked"),
    ])
    db_session.commit()
    login(client, member_user)

    r = client.get("/review")
    assert r.status_code == 200
    assert 'href="/review" aria-current="page">Review</a>' in r.text
    assert "My Messages" not in r.text
    assert "Team workload" not in r.text
    assert "Teammate&#39;s blocker" in r.text
    assert "My completed commitment" not in r.text
    header = r.text.split("<thead>", 1)[1]
    assert header.split("<th>", 1)[1].startswith("Owner</th>")
    first_row = r.text.split("<tbody>", 1)[1]
    assert first_row.split("<td>", 1)[1].startswith(f"{other_member.email}</td>")


def test_review_requires_login(client):
    r = client.get("/review", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


@pytest.mark.parametrize(
    ("user_fixture", "expected_status"),
    [(None, 303), ("member_user", 403), ("manager_user", 200), ("admin_user", 200)],
)
def test_leadership_summary_requires_staff(client, request, user_fixture, expected_status):
    if user_fixture:
        login(client, request.getfixturevalue(user_fixture))
        nav = client.get("/").text.split("</nav>", 1)[0]
        assert ('href="/leadership"' in nav) == (expected_status == 200)

    response = client.get("/leadership", follow_redirects=False)
    assert response.status_code == expected_status
    if expected_status == 303:
        assert response.headers["location"] == "/login"
    elif expected_status == 200:
        assert 'href="/leadership" aria-current="page">Leadership Summary' in response.text
        assert "No open action items." in response.text


def test_leadership_summary_lists_open_items_without_notes(client, db_session, manager_user, member_user):
    blocked = ActionItem(requested_by_id=manager_user.id, assignee_id=member_user.id,
                         title="Blocked teammate item", description="", status="blocked",
                         blocked_reason="Waiting on approval", priority="high")
    blocked.notes.append(ActionItemNote(author_id=member_user.id, body="Internal progress note"))
    blocked.review_notes.append(ReviewNote(author_id=manager_user.id, body="Meeting discussion"))
    db_session.add_all([
        blocked,
        ActionItem(requested_by_id=member_user.id, assignee_id=manager_user.id,
                   title="Ongoing leadership item", description="", status="in_progress"),
        ActionItem(requested_by_id=manager_user.id, assignee_id=member_user.id,
                   title="Completed teammate item", description="", status="completed"),
    ])
    db_session.commit()
    login(client, manager_user)

    page = client.get("/leadership").text
    assert "Open action items (2)" in page
    assert "Weekly accomplishments (last 7 days)" in page
    assert "Blocked teammate item" in page
    assert member_user.email in page
    assert "Waiting on approval" in page
    assert "Ongoing leadership item" in page
    assert page.count("<td></td>") == 2
    assert "Completed teammate item" not in page
    assert "Internal progress note" not in page
    assert "Meeting discussion" not in page
    assert "Add Note" not in page


def test_navigation_preserves_holo_launcher(client, member_user, monkeypatch):
    from app import config

    monkeypatch.setattr(config, "SSO_SHARED_SECRET", "test-navigation-sso")
    login(client, member_user)
    r = client.get("/")
    assert 'href="/go/holo" target="_blank" rel="noopener"' in r.text


def test_login_page_has_no_signed_in_navigation(client):
    r = client.get("/login")
    assert 'id="primary-nav"' not in r.text
    assert 'action="/logout"' not in r.text
    assert 'aria-label="Signed-in user"' not in r.text
