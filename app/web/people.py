from __future__ import annotations

from math import ceil
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.identity.dependencies import get_db
from app.people.models import Person, PersonMergeHistory, PersonMention
from app.people.service import (
    GENDERS,
    RELATIONSHIP_CATEGORY_LABELS,
    RELATIONSHIP_CATEGORIES,
    PersonError,
    PersonService,
)
from app.web.grants import _valid_csrf
from app.web.records import _issue_form_key, _valid_form_key
from app.web.routes import _render, load_current_session, require_page_session

router = APIRouter(prefix="/people")
life_router = APIRouter(prefix="/life/people")


def _error(request: Request, code: str):
    status = 404 if "NOT_FOUND" in code else 403 if code == "CSRF_INVALID" else 409
    return _render(request, "error.html", {
        "status_code": status,
        "title": "人物操作未完成",
        "message": f"原因代码：{code}。未确认人物不会进入正式筛选，也不会自动与同名人物合并。",
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _profile_error(request: Request, code: str):
    status = 400 if code.startswith("PERSON_") and code.endswith("INVALID") else 404
    return _render(request, "error.html", {
        "status_code": status,
        "title": "人物资料未保存",
        "message": f"原因代码：{code}。请检查姓名、关系分类、生日、字段长度和人物是否存在后重试。",
        "request_id": getattr(request.state, "request_id", ""),
    }, status_code=status)


def _birthday_from_form(year: str, month: str, day: str) -> str | None:
    return PersonService.normalize_birthday_parts(year, month, day)


def _birthday_parts(value: str | None) -> dict[str, str]:
    if not value:
        return {"year": "", "month": "", "day": ""}
    parts = value.split("-")
    if len(parts) == 3 and len(parts[0]) == 4:
        return {"year": parts[0], "month": parts[1], "day": parts[2]}
    if len(parts) == 2:
        return {"year": "", "month": parts[0], "day": parts[1]}
    return {"year": "", "month": "", "day": ""}


def _choice_context() -> dict:
    return {
        "relationship_categories": RELATIONSHIP_CATEGORIES,
        "relationship_category_labels": RELATIONSHIP_CATEGORY_LABELS,
        "genders": GENDERS,
    }


def _render_people_list(
    request: Request,
    auth,
    session: Session,
    *,
    q: str = "",
    relationship_category: str = "",
    status: str = "",
    page: int = 1,
):
    q = (q or "").strip()
    relationship_category = (relationship_category or "").strip().upper()
    status = (status or "").strip().upper()
    page = max(1, page)
    per_page = 20

    filters = [Person.owner_id == auth.owner_id]
    if q:
        like = f"%{q}%"
        filters.append(or_(
            Person.display_name.ilike(like),
            Person.nickname.ilike(like),
            Person.phone.ilike(like),
        ))
    if relationship_category in RELATIONSHIP_CATEGORIES:
        filters.append(Person.relationship_category == relationship_category)
    if status in {"CANDIDATE", "CONFIRMED", "IGNORED", "LATER"}:
        filters.append(Person.identity_status == status)

    total = session.scalar(
        select(func.count()).select_from(Person).where(*filters)
    ) or 0
    total_pages = max(1, ceil(total / per_page))
    page = min(page, total_pages)
    people = list(session.scalars(
        select(Person)
        .where(*filters)
        .order_by(Person.updated_at.desc(), Person.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
    ).all())

    filter_params = {"q": q, "relationship_category": relationship_category, "status": status}
    pagination_query = urlencode({
        key: value for key, value in filter_params.items() if value
    })
    return _render(request, "people/list.html", {
        "csrf_token": auth.csrf_token,
        "people": people,
        "total": total,
        "page": page,
        "total_pages": total_pages,
        "per_page": per_page,
        "filters": filter_params,
        "pagination_query": pagination_query,
        "created": request.query_params.get("created") == "1",
        "page_title": "人物",
        "active": "life_people",
        **_choice_context(),
    })


def _render_person_new(request: Request, auth, *, form_values: dict | None = None, status_code: int = 200):
    values = form_values or {}
    defaults = {
        "display_name": "", "nickname": "", "relationship_category": "UNKNOWN",
        "relationship": "", "gender": "", "birthday_year": "", "birthday_month": "",
        "birthday_day": "", "zodiac": "", "personality": "", "phone": "",
    }
    defaults.update(values)
    return _render(request, "people/new.html", {
        "csrf_token": auth.csrf_token,
        "form_key": _issue_form_key(request),
        "form": defaults,
        "error_code": values.get("error_code", ""),
        "page_title": "新建人物",
        "active": "life_people",
        **_choice_context(),
    }, status_code=status_code)


def _render_person_detail(
    request: Request,
    auth,
    session: Session,
    person_id: str,
    *,
    day: str | None = None,
    created: bool = False,
    saved: bool = False,
    form_values: dict | None = None,
    status_code: int = 200,
):
    try:
        service = PersonService(session)
        person = service.get_person(auth.owner_id, person_id)
        from app.capture.models import SourceRecord

        mentions = list(session.scalars(select(PersonMention).join(
            SourceRecord, SourceRecord.id == PersonMention.source_record_id
        ).where(
            PersonMention.person_id == person.id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
        ).order_by(PersonMention.created_at.desc())).all())
        records = service.filter_records(auth.owner_id, person_id, day)
        merge_history = service.list_merge_history(auth.owner_id)
        merge_candidates = list(session.scalars(select(Person).where(
            Person.owner_id == auth.owner_id,
            Person.id != person.id,
            Person.identity_status.in_(("CANDIDATE", "CONFIRMED")),
        ).order_by(Person.display_name.asc())).all())
    except PersonError as exc:
        return _error(request, exc.code)

    birthday = _birthday_parts(person.birthday)
    form = {
        "display_name": person.display_name,
        "nickname": person.nickname or "",
        "relationship_category": person.relationship_category,
        "relationship": person.relationship or "",
        "gender": person.gender or "",
        "birthday_year": birthday["year"],
        "birthday_month": birthday["month"],
        "birthday_day": birthday["day"],
        "zodiac": person.zodiac or "",
        "personality": person.personality or "",
        "phone": person.phone or "",
    }
    if form_values:
        form.update(form_values)
    return _render(request, "people/detail.html", {
        "csrf_token": auth.csrf_token,
        "form_key": _issue_form_key(request),
        "person": person,
        "form": form,
        "mentions": mentions,
        "records": records,
        "day": day or "",
        "merge_history": merge_history,
        "merge_candidates": merge_candidates,
        "created": created,
        "saved": saved,
        "error_code": form_values.get("error_code", "") if form_values else "",
        "page_title": person.display_name,
        "active": "life_people",
        **_choice_context(),
    }, status_code=status_code)


@router.get("", response_class=HTMLResponse)
def list_people_legacy(
    request: Request, person_id: str | None = None, day: str | None = None,
    current=Depends(load_current_session),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    query = []
    if person_id:
        query.append(f"person_id={person_id}")
    if day:
        query.append(f"day={day}")
    suffix = ("?" + "&".join(query)) if query else ""
    return RedirectResponse(f"/life/people{suffix}", status_code=303)


@life_router.get("", response_class=HTMLResponse)
def list_people(
    request: Request,
    person_id: str | None = None,
    q: str = "",
    relationship_category: str = "",
    status: str = "",
    page: int = 1,
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if person_id:
        suffix = f"/life/people/{person_id}"
        return RedirectResponse(suffix, status_code=303)
    return _render_people_list(
        request, auth, session,
        q=q, relationship_category=relationship_category, status=status, page=page,
    )


@life_router.get("/new", response_class=HTMLResponse)
def new_person_page(
    request: Request,
    current=Depends(load_current_session),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render_person_new(request, auth)


@life_router.get("/{person_id}", response_class=HTMLResponse)
def person_detail_page(
    request: Request,
    person_id: str,
    day: str | None = None,
    created: str = "",
    saved: str = "",
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    return _render_person_detail(
        request, auth, session, person_id, day=day,
        created=created == "1", saved=saved == "1",
    )


@life_router.post("")
def create_person_manual(
    request: Request,
    display_name: str = Form(default=""),
    nickname: str = Form(default=""),
    relationship_category: str = Form(default="UNKNOWN"),
    gender: str = Form(default=""),
    relationship: str = Form(default=""),
    birthday_year: str = Form(default=""),
    birthday_month: str = Form(default=""),
    birthday_day: str = Form(default=""),
    zodiac: str = Form(default=""),
    personality: str = Form(default=""),
    phone: str = Form(default=""),
    form_key: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    raw_values = {
        "display_name": display_name,
        "nickname": nickname,
        "relationship_category": relationship_category,
        "gender": gender,
        "relationship": relationship,
        "birthday_year": birthday_year,
        "birthday_month": birthday_month,
        "birthday_day": birthday_day,
        "zodiac": zodiac,
        "personality": personality,
        "phone": phone,
    }
    if not _valid_form_key(request, form_key):
        return _render_person_new(
            request, auth, form_values={**raw_values, "error_code": "FORM_KEY_INVALID"},
            status_code=400,
        )
    try:
        birthday = _birthday_from_form(birthday_year, birthday_month, birthday_day)
        person = PersonService(session).create_manual(
            auth.owner_id, display_name,
            nickname=nickname or None,
            relationship_category=relationship_category,
            gender=gender or None,
            relationship=relationship or None,
            birthday=birthday,
            zodiac=zodiac or None,
            personality=personality or None,
            phone=phone or None,
        )
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _render_person_new(
            request, auth, form_values={**raw_values, "error_code": exc.code},
            status_code=400,
        )
    return RedirectResponse(f"/life/people/{person.id}?created=1", status_code=303)


@life_router.post("/{person_id}/profile")
def update_person_profile(
    request: Request,
    person_id: str,
    display_name: str = Form(default=""),
    nickname: str = Form(default=""),
    relationship_category: str = Form(default="UNKNOWN"),
    gender: str = Form(default=""),
    relationship: str = Form(default=""),
    birthday_year: str = Form(default=""),
    birthday_month: str = Form(default=""),
    birthday_day: str = Form(default=""),
    zodiac: str = Form(default=""),
    personality: str = Form(default=""),
    phone: str = Form(default=""),
    form_key: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session),
    session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    raw_values = {
        "display_name": display_name,
        "nickname": nickname,
        "relationship_category": relationship_category,
        "gender": gender,
        "relationship": relationship,
        "birthday_year": birthday_year,
        "birthday_month": birthday_month,
        "birthday_day": birthday_day,
        "zodiac": zodiac,
        "personality": personality,
        "phone": phone,
    }
    if not _valid_form_key(request, form_key):
        return _render_person_detail(
            request, auth, session, person_id,
            form_values={**raw_values, "error_code": "FORM_KEY_INVALID"},
            status_code=400,
        )
    try:
        birthday = _birthday_from_form(birthday_year, birthday_month, birthday_day)
        fields = {
            "nickname": nickname or None,
            "relationship_category": relationship_category or "UNKNOWN",
            "gender": gender or None,
            "relationship": relationship or None,
            "birthday": birthday,
            "zodiac": zodiac or None,
            "personality": personality or None,
            "phone": phone or None,
        }
        if display_name:
            fields["display_name"] = display_name
        PersonService(session).update_profile(auth.owner_id, person_id, **fields)
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _render_person_detail(
            request, auth, session, person_id,
            form_values={**raw_values, "error_code": exc.code},
            status_code=400,
        )
    return RedirectResponse(
        f"/life/people/{person_id}?saved=1", status_code=303
    )


@life_router.post("/{person_id}/decide")
@router.post("/{person_id}/decide")
def decide_person(
    request: Request, person_id: str, action: str = Form(...),
    display_name: str = Form(default=""), csrf_token: str = Form(default=""),
    nickname: str = Form(default=""),
    relationship_category: str = Form(default="UNKNOWN"),
    gender: str = Form(default=""), relationship: str = Form(default=""),
    birthday_year: str = Form(default=""), birthday_month: str = Form(default=""),
    birthday_day: str = Form(default=""), zodiac: str = Form(default=""),
    personality: str = Form(default=""), phone: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    try:
        birthday = _birthday_from_form(birthday_year, birthday_month, birthday_day)
        service = PersonService(session)
        service.decide(
            auth.owner_id, person_id, action, display_name=display_name or None
        )
        if action == "confirm":
            profile = {
                key: value for key, value in {
                    "nickname": nickname or None,
                    "relationship_category": relationship_category or "UNKNOWN",
                    "gender": gender or None,
                    "relationship": relationship or None,
                    "birthday": birthday,
                    "zodiac": zodiac or None,
                    "personality": personality or None,
                    "phone": phone or None,
                }.items() if value is not None
            }
            if profile:
                service.update_profile(auth.owner_id, person_id, **profile)
        session.commit()
    except PersonError as exc:
        session.rollback()
        if exc.code == "PERSON_ACTION_INVALID":
            return _error(request, exc.code)
        return _profile_error(request, exc.code)
    return RedirectResponse(
        f"/life/people/{person_id}?saved=1", status_code=303
    )


@router.post("/{person_id}/rename")
def rename_person(
    request: Request, person_id: str, display_name: str = Form(...),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    try:
        PersonService(session).rename(auth.owner_id, person_id, display_name)
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _error(request, exc.code)
    return RedirectResponse(f"/life/people/{person_id}?saved=1", status_code=303)


@router.post("/mentions/{mention_id}/unlink")
def unlink_mention(
    request: Request, mention_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    try:
        person_id = PersonService(session).unlink(auth.owner_id, mention_id)
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _error(request, exc.code)
    return RedirectResponse(f"/life/people/{person_id}?saved=1", status_code=303)


# ------------------------------------------------------------------
# R2-B: 手动合并 + 撤销
# ------------------------------------------------------------------

@life_router.post("/{person_id}/merge")
@router.post("/{person_id}/merge")
def merge_person(
    request: Request, person_id: str, source_ids: str = Form(default=""),
    csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    """把 source_ids（逗号分隔）的 Person 合并进 target person_id。"""
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    sources = [s.strip() for s in source_ids.split(",") if s.strip()]
    try:
        PersonService(session).merge(auth.owner_id, person_id, sources)
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _error(request, exc.code)
    return RedirectResponse(f"/life/people/{person_id}?saved=1", status_code=303)


@router.post("/merge/{merge_id}/unmerge")
def unmerge_person(
    request: Request, merge_id: str, csrf_token: str = Form(default=""),
    current=Depends(load_current_session), session: Session = Depends(get_db),
):
    """撤销一次合并。"""
    auth, _identity, _db = current
    if auth is None:
        raise require_page_session(request, current)
    if not _valid_csrf(request, auth, csrf_token):
        return _error(request, "CSRF_INVALID")
    target_id = None
    try:
        history = session.scalar(select(PersonMergeHistory).where(
            PersonMergeHistory.id == merge_id,
            PersonMergeHistory.owner_id == auth.owner_id,
        ))
        if history is not None:
            target_id = history.target_person_id
        PersonService(session).unmerge(auth.owner_id, merge_id)
        session.commit()
    except PersonError as exc:
        session.rollback()
        return _error(request, exc.code)
    location = (
        f"/life/people/{target_id}?saved=1" if target_id else "/life/people"
    )
    return RedirectResponse(location, status_code=303)
