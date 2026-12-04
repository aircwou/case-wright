"""Input limits: request models for user content, field types and request-size protection.
Owned by the network-safety developer.

Moved from the old app.py unchanged; the size limits still need to be added here.
"""
from typing import Annotated

from fastapi import FastAPI
from pydantic import BaseModel, Field

# Field types used by the account models in routes/accounts.py.
NameStr = Annotated[str, Field(min_length=1, max_length=120)]
EmailStr = Annotated[str, Field(min_length=3, max_length=200)]
NewPasswordStr = Annotated[str, Field(min_length=8, max_length=200)]
InstitutionStr = str
ProfileNameStr = str
LoginEmailStr = str
LoginPasswordStr = str


def install(app: FastAPI) -> None:
    """Add request-size protection middleware."""


class CaseIn(BaseModel):
    source_kind: str
    source_ref: str = ""
    source_text: str = Field(min_length=50)
    title: str = ""
    context: dict = {}
    analysis: dict | None = None


class SaveIn(BaseModel):
    package: dict
    title: str | None = None
    note: str = "Edited by professor"


class RefineIn(BaseModel):
    part: str
    instruction: str = Field(min_length=3, max_length=2000)


class ShareIn(BaseModel):
    enabled: bool
    include_teaching_note: bool = False


class WatchIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industries: list[str] = []
    keywords: list[str] = []
    regions: list[str] = []
    feeds: list[str] = []
    min_score: int = Field(60, ge=0, le=100)
    active: bool = True


class DraftIn(BaseModel):
    context: dict = {}
