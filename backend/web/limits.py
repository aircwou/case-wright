"""Input limits: request models for user content, field types and request-size protection."""
import json
from typing import Annotated, Literal

from fastapi import FastAPI
from pydantic import AfterValidator, BaseModel, Field
from starlette.responses import JSONResponse

from .. import config

MB = 1024 * 1024
MAX_SOURCE_CHARS = 120_000       # same as ingest.MAX_CHARS
MAX_BODY_BYTES = 3 * MB          # every request except the source upload
MAX_PACKAGE_BYTES = 2 * MB
MAX_ANALYSIS_BYTES = 200_000
MAX_CONTEXT_BYTES = 20_000
UPLOAD_PATH = "/api/sources/read"

# Field types used by the account models in routes/accounts.py.
NameStr = Annotated[str, Field(min_length=1, max_length=120)]
EmailStr = Annotated[str, Field(min_length=3, max_length=200)]
NewPasswordStr = Annotated[str, Field(min_length=8, max_length=200)]
InstitutionStr = Annotated[str, Field(max_length=200)]
ProfileNameStr = Annotated[str, Field(max_length=120)]
LoginEmailStr = Annotated[str, Field(max_length=200)]
LoginPasswordStr = Annotated[str, Field(max_length=200)]


def _json_limit(max_bytes: int):
    def check(value: dict) -> dict:
        try:
            size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
        except (RecursionError, UnicodeError, TypeError):
            raise ValueError("This data can't be saved.")
        if size > max_bytes:
            raise ValueError("This is too large to save.")
        return value
    return AfterValidator(check)


ContextDict = Annotated[dict, _json_limit(MAX_CONTEXT_BYTES)]
AnalysisDict = Annotated[dict, _json_limit(MAX_ANALYSIS_BYTES)]
PackageDict = Annotated[dict, _json_limit(MAX_PACKAGE_BYTES)]
TitleStr = Annotated[str, Field(max_length=500)]
ListItemStr = Annotated[str, Field(max_length=200)]
FeedStr = Annotated[str, Field(max_length=2000)]
TermList = Annotated[list[ListItemStr], Field(max_length=50)]
FeedList = Annotated[list[FeedStr], Field(max_length=50)]


class _BodyLimit:
    """Refuse oversized request bodies, whether or not Content-Length is honest or present."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        upload = scope["path"].rstrip("/") == UPLOAD_PATH
        limit = (config.MAX_UPLOAD_MB + 1) * MB if upload else MAX_BODY_BYTES
        message = (f"That file is larger than {config.MAX_UPLOAD_MB} MB." if upload
                   else f"That is too large to send. The limit is {MAX_BODY_BYTES // MB} MB.")
        refusal = JSONResponse({"detail": message}, status_code=413)
        for name, value in scope["headers"]:
            if name == b"content-length" and value.isdigit() and int(value) > limit:
                return await refusal(scope, receive, send)

        received = 0
        too_large = started = False

        async def limited_receive():
            nonlocal received, too_large
            if too_large:
                return {"type": "http.disconnect"}
            event = await receive()
            if event["type"] == "http.request":
                received += len(event.get("body", b""))
                if received > limit:
                    too_large = True  # stop the app reading any further
                    return {"type": "http.disconnect"}
            return event

        async def guarded_send(event):
            nonlocal started
            if too_large and not started:
                return  # replaced by the 413 below
            started = True
            await send(event)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not too_large or started:
                raise
        if too_large and not started:
            await refusal(scope, receive, send)


def install(app: FastAPI) -> None:
    """Add request-size protection middleware."""
    app.add_middleware(_BodyLimit)


MaterialKind = Literal["cards", "roleplay", "classroom", "infographic", "snapshot"]


class CaseIn(BaseModel):
    source_kind: str = Field(max_length=20)
    source_ref: TitleStr = ""
    source_text: str = Field(min_length=50, max_length=MAX_SOURCE_CHARS)
    title: TitleStr = ""
    context: ContextDict = {}
    analysis: AnalysisDict | None = None
    materials: list[MaterialKind] = Field([], max_length=5)


class SaveIn(BaseModel):
    package: PackageDict
    title: TitleStr | None = None
    note: TitleStr = "Edited by professor"


class RefineIn(BaseModel):
    part: str = Field(max_length=50)
    instruction: str = Field(min_length=3, max_length=2000)


class ShareIn(BaseModel):
    enabled: bool
    include_teaching_note: bool = False
    include_cards: bool = False
    include_infographic: bool = False
    include_snapshot: bool = False


SharePage = Literal["open", "start", "case", "exhibits", "people", "infographic", "cards", "decide", "note"]


class HitIn(BaseModel):
    page: SharePage


class ClearIn(BaseModel):
    clear: bool


class ReviewedIn(BaseModel):
    reviewed: bool


class MaterialsIn(BaseModel):
    kinds: list[MaterialKind] = Field(min_length=1, max_length=5)
    replace: bool = False


class WatchIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industries: TermList = []
    keywords: TermList = []
    regions: TermList = []
    feeds: FeedList = []
    min_score: int = Field(60, ge=0, le=100)
    active: bool = True


class TopicIn(BaseModel):
    topic: str = Field(min_length=3, max_length=160)
    region: str = Field("", max_length=40)


class PickedIdeaIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    dilemma: str = Field("", max_length=400)
    industry: str = Field("", max_length=80)
    lead_title: str = Field(min_length=3, max_length=500)
    lead_url: str = Field(min_length=8, max_length=2000)
    lead_summary: str = Field("", max_length=1000)


class DraftIn(BaseModel):
    context: ContextDict = {}


class FunIn(BaseModel):
    """One click on the host's "Fun" menu. stamp: a stamp id, "keep", or "" to take the stamp off; None leaves it."""
    stamp: str | None = Field(default=None, max_length=20)
    rename: bool = False
    card: bool = False
    clear: bool = False


class GalleryIn(BaseModel):
    on: bool
