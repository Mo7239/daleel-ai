"""Knowledge-document DTOs: the manifest that ships with the files, and views of registered versions."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from daleel.domain.enums import ApprovalStatus, DocumentAudience, IngestionStatus


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ManifestEntry(_Frozen):
    doc_id: str = Field(pattern=r"^(EXT|INT)-\d{2}$")
    title_ar: str
    version: str = Field(max_length=30)
    issue_date: date
    valid_until: date | None
    scope: DocumentAudience
    status: ApprovalStatus
    file: str                                            # relative to the documents folder


class Manifest(_Frozen):
    data_version: str
    documents: tuple[ManifestEntry, ...]


class DocumentVersionView(_Frozen):
    code: str
    title_ar: str
    audience: DocumentAudience
    indexed: bool
    version_no: int
    label: str
    status: ApprovalStatus
    ingestion_status: IngestionStatus
    issue_date: date | None
    valid_until: date | None
    file_uri: str
    sha256: str
    approved_at: datetime | None


class RegisterOutcome(_Frozen):
    version: DocumentVersionView
    created: bool                                        # False = this exact file was already registered


class ImportReport(_Frozen):
    data_version: str
    created: int
    unchanged: int
    linked_price_lists: int
