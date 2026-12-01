"""FastAPI dependencies shared by routes."""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import Depends, Header, Query, Request

from app.application.use_cases.workspaces import WorkspaceService
from app.core.container import Container
from app.domain.errors import ValidationFailedError
from app.domain.interfaces.ports import PageRequest

_ETAG = re.compile(r'^(?:W/)?"(\d{1,18})"$')


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def get_workspaces(container: Annotated[Container, Depends(get_container)]) -> WorkspaceService:
    return container.workspaces


def page_request(
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    cursor: Annotated[str | None, Query(max_length=64)] = None,
) -> PageRequest:
    return PageRequest(limit=limit, cursor=cursor)


def if_match_revision(if_match: Annotated[str | None, Header()] = None) -> int | None:
    if if_match is None:
        return None
    m = _ETAG.match(if_match.strip())
    if m is None:
        raise ValidationFailedError("malformed If-Match header", {"header": "If-Match"})
    return int(m.group(1))


ContainerDep = Annotated[Container, Depends(get_container)]
WorkspacesDep = Annotated[WorkspaceService, Depends(get_workspaces)]
PageDep = Annotated[PageRequest, Depends(page_request)]
IfMatchDep = Annotated[int | None, Depends(if_match_revision)]


def etag(revision: int | None) -> dict[str, str]:
    return {} if revision is None else {"ETag": f'"{revision}"'}
