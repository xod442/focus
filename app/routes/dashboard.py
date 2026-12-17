"""Action-item workload and progress, filterable by owner and workflow status."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload
from starlette import status as http_status

from .. import permissions as perm
from ..db import get_db
from ..assignees import assignee_options
from ..deps import get_current_user
from ..models import (
    ActionItem, STAFF_ROLES, STATUS_COMPLETED,
    User, ACTION_STATUSES, REVIEW_NOTE_MAX_LEN, ReviewNote,
)
from ..web import templates

router = APIRouter()


def _login() -> RedirectResponse:
    return RedirectResponse("/login", status_code=http_status.HTTP_303_SEE_OTHER)


@router.get("/", response_class=HTMLResponse)
def home(request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_current_user)):
    if user is None:
        return _login()

    # Older dashboard bookmarks carried their filters and status messages on /.
    if any(key in request.query_params for key in ("status_filter", "person", "ok", "msg")):
        return RedirectResponse(f"/work?{request.url.query}", status_code=http_status.HTTP_303_SEE_OTHER)

    return _render_dashboard(request, db, user, status_filter="open", person="me", show_timeline=True)


@router.get("/team", response_class=HTMLResponse)
def team(
    request: Request,
    msg: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return _login()

    all_users = db.query(User).order_by(User.email).all()
    open_items = db.query(ActionItem).filter(ActionItem.status != STATUS_COMPLETED).all()
    return templates.TemplateResponse(
        request,
        "team.html",
        {
            "user": user,
            "all_users": all_users,
            "workload_rows": _workload_rows(all_users, open_items),
            "assignees": assignee_options(db) if user.role in STAFF_ROLES else [],
            "msg": msg,
        },
    )


@router.get("/work", response_class=HTMLResponse)
def dashboard(
    request: Request,
    status_filter: str = "open",
    person: str = "",
    ok: int = 1,
    msg: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return _login()

    return _render_dashboard(request, db, user, status_filter=status_filter, person=person, ok=ok, msg=msg)


@router.get("/review", response_class=HTMLResponse)
def review(
    request: Request,
    ok: int = 1,
    msg: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return _login()

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "review_mode": True,
            "item_rows": _action_item_rows(db, user, status_filter="open", person="", review_mode=True),
            "can_add_review_note": user.role in STAFF_ROLES,
            "review_note_max_len": REVIEW_NOTE_MAX_LEN,
            "ok": bool(ok),
            "msg": msg,
        },
    )


@router.get("/leadership", response_class=HTMLResponse)
def leadership_summary(
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_current_user),
):
    if user is None:
        return _login()
    if user.role not in STAFF_ROLES or not user.is_active:
        raise HTTPException(403, "Only managers and admins can view the leadership summary.")

    return templates.TemplateResponse(
        request,
        "leadership.html",
        {
            "user": user,
            "item_rows": _action_item_rows(db, user, status_filter="open", person=""),
        },
    )


class ReviewNoteInput(BaseModel):
    body: str = Field(max_length=REVIEW_NOTE_MAX_LEN)


def _review_note_writer(user: User | None = Depends(get_current_user)) -> User:
    if user is None:
        raise HTTPException(401, "Sign in to save review notes.")
    if user.role not in STAFF_ROLES or not user.is_active:
        raise HTTPException(403, "Only managers and admins can write review notes.")
    return user


@router.post("/review/items/{item_id}/notes", response_class=HTMLResponse, status_code=201)
def create_review_note(
    request: Request,
    item_id: int,
    data: ReviewNoteInput,
    db: Session = Depends(get_db),
    user: User = Depends(_review_note_writer),
):
    if db.get(ActionItem, item_id) is None:
        raise HTTPException(404, "Action item not found.")
    note = ReviewNote(action_item_id=item_id, author_id=user.id, body=data.body)
    db.add(note)
    db.commit()
    return templates.TemplateResponse(
        request, "_review_note.html",
        {"note": note, "editable": True, "review_note_max_len": REVIEW_NOTE_MAX_LEN},
        status_code=201,
    )


@router.put("/review/notes/{note_id}", status_code=204)
def save_review_note(
    note_id: int,
    data: ReviewNoteInput,
    db: Session = Depends(get_db),
    user: User = Depends(_review_note_writer),
) -> Response:
    note = db.get(ReviewNote, note_id)
    if note is None:
        raise HTTPException(404, "Review note not found.")
    if note.author_id != user.id:
        raise HTTPException(403, "Only the author can edit this review note.")
    note.body = data.body
    db.commit()
    return Response(status_code=204)


def _workload_rows(users: list[User], open_items: list[ActionItem]) -> list[dict[str, User | int]]:
    rows = []
    for owner in users:
        owned = [i for i in open_items if i.assignee_id == owner.id]
        if not owner.is_active and not owned:
            continue
        rows.append({
            "owner": owner, "total": len(owned),
            "not_started": sum(i.status == "not_started" for i in owned),
            "in_progress": sum(i.status == "in_progress" for i in owned),
            "blocked": sum(i.status == "blocked" for i in owned),
            "high": sum(i.priority == "high" for i in owned),
            "overdue": sum(i.overdue for i in owned),
        })
    return rows


def _action_item_rows(
    db: Session,
    user: User,
    *,
    status_filter: str,
    person: str,
    review_mode: bool = False,
) -> list[dict[str, ActionItem | bool]]:
    # "person" defaults to nothing selected (everyone); "me" is a shortcut for
    # the signed-in user's own id.
    person_id = None
    if person == "me":
        person_id = user.id
    elif person.isdigit():
        person_id = int(person)

    items_q = db.query(ActionItem)
    if review_mode:
        items_q = items_q.options(selectinload(ActionItem.review_notes).joinedload(ReviewNote.author))

    if status_filter == "open":
        items_q = items_q.filter(ActionItem.status != STATUS_COMPLETED)
    elif status_filter in ACTION_STATUSES:
        items_q = items_q.filter(ActionItem.status == status_filter)
    # status_filter == "all" → no filter

    if person_id is not None:
        items_q = items_q.filter(ActionItem.assignee_id == person_id)

    items = items_q.order_by(ActionItem.updated_at.desc()).all()
    items.sort(key=lambda i: (
        i.status == STATUS_COMPLETED, not (i.status == "blocked"), not i.overdue,
        {"high": 0, "normal": 1, "low": 2}[i.priority],
    ))
    return [
        {
            "item": i,
            "can_edit": perm.can_edit_action_item(user, i),
            "stale": i.status != STATUS_COMPLETED and perm.is_stale(i.updated_at),
        }
        for i in items
    ]


def _due_timeline(items: list[ActionItem], today: date | None = None) -> dict | None:
    """Lay out dated items as bars on one shared date axis, each ending on its due date."""
    today = today or date.today()
    dated = sorted((i for i in items if i.due_date), key=lambda i: i.due_date)
    if not dated:
        return None

    starts = {i.id: min(i.created_at.date(), i.due_date) for i in dated}
    axis_start = min(min(starts.values()), today)
    axis_end = max(max(i.due_date for i in dated), today)
    # Bars end at the close of the due day, so the axis covers one extra day.
    span = (axis_end - axis_start).days + 1

    def pct(d: date) -> float:
        return round((d - axis_start).days / span * 100, 2)

    tick_count = min(span, 6)
    tick_days = sorted({round(n * (span - 1) / max(tick_count - 1, 1)) for n in range(tick_count)})
    tick_dates = [axis_start + timedelta(days=n) for n in tick_days]
    return {
        "bars": [
            {
                "item": i,
                "left": pct(starts[i.id]),
                "width": round(((i.due_date - starts[i.id]).days + 1) / span * 100, 2),
            }
            for i in dated
        ],
        "ticks": [{"label": f"{d:%b} {d.day}", "left": pct(d)} for d in tick_dates],
        "today_left": pct(today),
        "undated_count": len(items) - len(dated),
    }


def _render_dashboard(
    request: Request,
    db: Session,
    user: User,
    *,
    status_filter: str,
    person: str,
    ok: int = 1,
    msg: str = "",
    show_timeline: bool = False,
) -> HTMLResponse:
    item_rows = _action_item_rows(db, user, status_filter=status_filter, person=person)
    all_users = db.query(User).order_by(User.email).all()
    open_items = db.query(ActionItem).filter(ActionItem.status != STATUS_COMPLETED).all()
    my_status_counts = {}
    if person == "me":
        counts = {
            status: count
            for status, count in db.query(ActionItem.status, func.count(ActionItem.id))
            .filter(ActionItem.assignee_id == user.id)
            .group_by(ActionItem.status)
            .all()
        }
        my_status_counts = {status: counts.get(status, 0) for status in ACTION_STATUSES}

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "request": request,
            "user": user,
            "all_users": all_users,
            "item_rows": item_rows,
            "timeline": _due_timeline([row["item"] for row in item_rows]) if show_timeline else None,
            "status_sel": status_filter,
            "person_sel": person,
            "my_status_counts": my_status_counts,
            "open_item_count": len(open_items),
            "workload_rows": _workload_rows(all_users, open_items) if not person else [],
            "assignees": assignee_options(db),
            "ok": bool(ok),
            "msg": msg,
        },
    )


@router.get("/users/{user_key}/executive", response_class=HTMLResponse)
def user_executive(
    request: Request,
    user_key: str,
    days: int = 30,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    if user is None:
        return _login()

    if user_key == "me":
        target_user = user
    else:
        if not user_key.isdigit():
            raise HTTPException(status_code=404, detail="User not found")
        target_user = db.get(User, int(user_key))

    if target_user is None:
        raise HTTPException(status_code=404, detail="User not found")

    days = max(7, min(days, 90))
    cutoff = datetime.utcnow() - timedelta(days=days)

    tasks_opened = (
        db.query(ActionItem)
        .filter(ActionItem.assignee_id == target_user.id, ActionItem.created_at >= cutoff)
        .count()
    )
    tasks_closed = (
        db.query(ActionItem)
        .filter(
            ActionItem.assignee_id == target_user.id,
            ActionItem.status == STATUS_COMPLETED,
            ActionItem.completed_at.isnot(None),
            ActionItem.completed_at >= cutoff,
        )
        .count()
    )
    open_backlog = (
        db.query(ActionItem)
        .filter(ActionItem.assignee_id == target_user.id, ActionItem.status != STATUS_COMPLETED)
        .count()
    )
    overdue_count = (
        db.query(ActionItem)
        .filter(ActionItem.assignee_id == target_user.id, ActionItem.status != STATUS_COMPLETED,
                ActionItem.due_date < date.today())
        .count()
    )
    recent_activity = []
    for task in (
        db.query(ActionItem)
        .filter(ActionItem.assignee_id == target_user.id)
        .order_by(ActionItem.updated_at.desc())
        .limit(6)
        .all()
    ):
        recent_activity.append(
            {
                "ts": task.updated_at,
                "kind": "Action Item",
                "label": task.display_title,
                "status": task.status,
            }
        )

    trend_days = []
    day_cursor = datetime.utcnow().date() - timedelta(days=days - 1)
    for i in range(days):
        current_day = day_cursor + timedelta(days=i)
        day_start = datetime.combine(current_day, datetime.min.time())
        day_end = day_start + timedelta(days=1)
        opened = (
            db.query(ActionItem)
            .filter(
                ActionItem.assignee_id == target_user.id,
                ActionItem.created_at >= day_start,
                ActionItem.created_at < day_end,
            )
            .count()
        )
        closed = (
            db.query(ActionItem)
            .filter(
                ActionItem.assignee_id == target_user.id,
                ActionItem.status == STATUS_COMPLETED,
                ActionItem.completed_at.isnot(None),
                ActionItem.completed_at >= day_start,
                ActionItem.completed_at < day_end,
            )
            .count()
        )
        trend_days.append(
            {
                "day": current_day,
                "label": current_day.strftime("%b %d"),
                "opened": opened,
                "closed": closed,
            }
        )

    chart_max = max(1, max((row["opened"] + row["closed"]) for row in trend_days))
    chart_width = 680
    chart_height = 180
    left_pad = 24
    right_pad = 12
    top_pad = 18
    bottom_pad = 26
    plot_width = chart_width - left_pad - right_pad
    plot_height = chart_height - top_pad - bottom_pad
    for row in trend_days:
        if len(trend_days) == 1:
            row["x"] = left_pad + plot_width / 2
        else:
            row["x"] = left_pad + (trend_days.index(row) / (len(trend_days) - 1)) * plot_width
        row["opened_y"] = chart_height - bottom_pad - (row["opened"] / chart_max) * plot_height
        row["closed_y"] = chart_height - bottom_pad - (row["closed"] / chart_max) * plot_height

    opened_points = " ".join(f"{row['x']},{row['opened_y']}" for row in trend_days)
    closed_points = " ".join(f"{row['x']},{row['closed_y']}" for row in trend_days)

    all_users = db.query(User).order_by(User.email).all()

    return templates.TemplateResponse(
        request,
        "user_executive.html",
        {
            "request": request,
            "user": user,
            "target_user": target_user,
            "all_users": all_users,
            "days": days,
            "tasks_opened": tasks_opened,
            "tasks_closed": tasks_closed,
            "open_backlog": open_backlog,
            "overdue_count": overdue_count,
            "recent_activity": recent_activity,
            "trend_days": trend_days,
            "opened_points": opened_points,
            "closed_points": closed_points,
        },
    )
