"""The admin dashboard's "المستندات": /staff/docs, admins only (services/docs_desk.py has the rules).

    GET    /staff/docs                                   the board (three groups, live + newer version per row)
    POST   /staff/docs/inspect                           one PDF (multipart "file") → its checks + upload_id
    POST   /staff/docs                                   an inspected PDF → a new version (prepared in the background)
    GET    /staff/docs/{code}                            one document: its versions
    POST   /staff/docs/{code}/search                     a question searched inside its live version
    POST   /staff/docs/{code}/stop                       out of search now (the code typed again)
    POST   /staff/docs/{code}/delete                     gone for good, files and vectors too (the code typed again)
    POST   /staff/docs/{code}/versions/{no}/retry        prepare a failed version again
    POST   /staff/docs/{code}/versions/{no}/discard      remove a version that never went live
    GET    /staff/docs/{code}/versions/{no}/file         the PDF itself

Every route takes ?project=<code> (batch P1): the documents of that project; without it, the main project's.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Path, Query, UploadFile, status
from fastapi.responses import FileResponse

from daleel.api.deps import AdminDep, ContainerDep
from daleel.core.errors import ValidationFailed
from daleel.services.docs_desk import (
    MAX_PDF_MB,
    DocOut,
    DocsBoard,
    InspectOut,
    SearchIn,
    SearchOut,
    StopIn,
    UploadIn,
    UploadOut,
)

router = APIRouter(prefix="/staff/docs", tags=["staff documents"])

Code = Annotated[str, Path(min_length=4, max_length=20)]
No = Annotated[int, Path(ge=1, le=10_000)]
# which project's documents (its code); missing → the main project (batch P1)
ProjectQ = Annotated[str | None, Query(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("")
async def board(who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> DocsBoard:
    return await c.docs_desk.board(project)


@router.post("/inspect")
async def inspect(file: UploadFile, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> InspectOut:
    limit = MAX_PDF_MB * 1024 * 1024
    data = await file.read(limit + 1)                 # never more than the limit + 1 byte in memory
    if len(data) > limit:
        raise ValidationFailed(f"الملف أكبر من {MAX_PDF_MB} ميجا.")
    return await c.docs_desk.inspect(data, file.filename or "file.pdf", project)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload(body: UploadIn, who: AdminDep, c: ContainerDep, tasks: BackgroundTasks,
                 project: ProjectQ = None) -> UploadOut:
    out = await c.docs_desk.upload(who, body, project)
    if out.ingest:
        tasks.add_task(c.docs_desk.run, out.code, out.version_no, str(who.subject_id), project)
    return out


@router.get("/{code}")
async def document(code: Code, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> DocOut:
    return await c.docs_desk.document(code, project)


@router.post("/{code}/search")
async def search(code: Code, body: SearchIn, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> SearchOut:
    return await c.docs_desk.search(code, body.q, project)


@router.post("/{code}/stop")
async def stop(code: Code, body: StopIn, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> DocOut:
    return await c.docs_desk.stop(who, code, body.confirm, project)


@router.post("/{code}/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete(code: Code, body: StopIn, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> None:
    await c.docs_desk.delete(who, code, body.confirm, project)


@router.post("/{code}/versions/{no}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry(code: Code, no: No, who: AdminDep, c: ContainerDep, tasks: BackgroundTasks,
                project: ProjectQ = None) -> UploadOut:
    out = await c.docs_desk.retry(who, code, no, project)
    tasks.add_task(c.docs_desk.run, out.code, out.version_no, str(who.subject_id), project)
    return out


@router.post("/{code}/versions/{no}/discard")
async def discard(code: Code, no: No, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> DocOut:
    return await c.docs_desk.discard(who, code, no, project)


@router.get("/{code}/versions/{no}/file")
async def file(code: Code, no: No, who: AdminDep, c: ContainerDep, project: ProjectQ = None) -> FileResponse:
    return FileResponse(await c.docs_desk.file(code, no, project), media_type="application/pdf",
                        headers={"Cache-Control": "no-store"})
