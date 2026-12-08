"""Problem Details (RFC 9457) for every error response (api.md §2.2)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

PROBLEM_TYPE_BASE = "https://go-beyond-your-stack.internal/problems/"
MEDIA_TYPE = "application/problem+json"


@dataclass(frozen=True)
class ProblemType:
    status: int
    title: str


# Every problem code the API can return. Slices add their codes here (api.md §2.2).
PROBLEM_TYPES: dict[str, ProblemType] = {
    "malformed-request": ProblemType(400, "The request can't be read"),
    "invalid-cursor": ProblemType(400, "The cursor can't be used for this list"),
    "not-found": ProblemType(404, "The resource was not found"),
    "no-active-goal": ProblemType(404, "The user has no active goal"),
    "method-not-allowed": ProblemType(405, "The method is not allowed on this resource"),
    "goal-archived": ProblemType(409, "The goal is archived and can't be changed"),
    "step-obsolete": ProblemType(409, "The step is obsolete and can't be changed"),
    "skip-limit": ProblemType(409, "The increment allows no more skipped steps"),
    "invalid-step-transition": ProblemType(409, "The step can't make this change in its state"),
    "not-in-path": ProblemType(409, "The increment is not in the user's current path"),
    "no-questions": ProblemType(409, "No questions are available for this increment"),
    "skill-check-closed": ProblemType(409, "The skill check takes no answers any more"),
    "validation-failed": ProblemType(422, "The request has invalid content"),
    "internal-error": ProblemType(500, "The service failed to handle the request"),
    # Any other HTTP error raised by FastAPI or Starlette; it carries that error's own status.
    "http-error": ProblemType(400, "The request failed"),
}

# Codes for the errors FastAPI and Starlette raise themselves, such as an unknown route.
_CODE_BY_STATUS = {400: "malformed-request", 404: "not-found", 405: "method-not-allowed"}
_PARAMETER_LOCATIONS = frozenset({"path", "query", "header", "cookie"})


class ProblemError(Exception):
    """Raise to answer a request with the Problem Details registered for `code`."""

    def __init__(
        self, *, code: str, detail: str, extensions: Mapping[str, object] | None = None
    ) -> None:
        if code not in PROBLEM_TYPES:
            msg = f"Unregistered problem code {code!r}"
            raise ValueError(msg)
        self.code = code
        self.detail = detail
        self.extensions = extensions or {}
        super().__init__(detail)


def validation_failed(errors: Sequence[Mapping[str, str]]) -> ProblemError:
    """`422 validation-failed` listing every problem found (`[{detail, pointer | parameter}]`)."""
    count = len(errors)
    detail = f"{count} problem{'s' if count != 1 else ''} found in the request"
    return ProblemError(code="validation-failed", detail=detail, extensions={"errors": errors})


def validation_errors(errors: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Map FastAPI request validation errors to the `errors` extension of `validation-failed`.

    Body errors get a JSON Pointer (`/0/level`); path, query, header and cookie errors get the
    parameter name.
    """
    mapped = []
    for error in errors:
        source, *path = error["loc"]
        if source in _PARAMETER_LOCATIONS and path:
            mapped.append({"detail": error["msg"], "parameter": str(path[0])})
        else:
            mapped.append({"detail": error["msg"], "pointer": json_pointer(path)})
    return mapped


def json_pointer(path: Sequence[int | str]) -> str:
    """RFC 6901 JSON Pointer for a location inside a document; `""` is the whole document."""
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in path)


def add_problem_handlers(app: FastAPI) -> None:
    # `exception_handler` accepts handlers typed with their exception class.
    app.exception_handler(ProblemError)(_handle_problem)
    app.exception_handler(RequestValidationError)(_handle_request_validation)
    app.exception_handler(HTTPException)(_handle_http_exception)
    app.exception_handler(Exception)(_handle_unexpected)


def _problem_response(
    request: Request,
    code: str,
    detail: str,
    extensions: Mapping[str, object] | None = None,
    *,
    status: int | None = None,
) -> JSONResponse:
    """Problem Details for a registered `code`; `status` overrides only the `http-error` one."""
    problem_type = PROBLEM_TYPES[code]
    status = status or problem_type.status
    body = {
        **(extensions or {}),
        "type": PROBLEM_TYPE_BASE + code,
        "title": problem_type.title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
    }
    return JSONResponse(body, status_code=status, media_type=MEDIA_TYPE)


async def _handle_problem(request: Request, exc: ProblemError) -> JSONResponse:
    return _problem_response(request, exc.code, exc.detail, exc.extensions)


async def _handle_request_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    if any(error["type"] == "json_invalid" for error in errors):
        return _problem_response(request, "malformed-request", "The body is not JSON")
    return await _handle_problem(request, validation_failed(validation_errors(errors)))


async def _handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
    detail = f"{request.method} {request.url.path}: {exc.detail}"
    if code := _CODE_BY_STATUS.get(exc.status_code):
        response = _problem_response(request, code, detail)
    else:
        response = _problem_response(request, "http-error", detail, status=exc.status_code)
    response.headers.update(exc.headers or {})  # e.g. `Allow` on 405
    return response


async def _handle_unexpected(request: Request, _exc: Exception) -> JSONResponse:
    # Starlette re-raises the exception after this response, so the server still logs it.
    return _problem_response(request, "internal-error", "An unexpected error occurred")
