from typing import List

from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import BOT_NAME, ADMIN_CONTACT
from .db import get_session
from .init_db import init_db
from .services.upload_service import import_by_filename

app = FastAPI(title="CYCLONE ULP SEARCHER API")
templates = Jinja2Templates(directory="app/templates")
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def root():
    return {"name": BOT_NAME, "status": "ok"}


@app.get("/ui", response_class=HTMLResponse)
def uploader_ui(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context={
            "bot_name": BOT_NAME,
            "admin_contact": ADMIN_CONTACT,
        },
    )


@app.post("/ui/upload", response_class=HTMLResponse)
async def uploader_ui_post(
    request: Request,
    dataset_name: str = Form(...),
    uploaded_by_telegram_id: int | None = Form(default=None),
    files: List[UploadFile] = File(...),
):
    db = get_session()
    try:
        results = []
        total_imported = 0
        total_skipped = 0

        for file in files:
            content = await file.read()
            dataset = import_by_filename(
                db=db,
                filename=file.filename or "",
                raw_bytes=content,
                dataset_name=f"{dataset_name} - {file.filename}" if len(files) > 1 else dataset_name,
                uploaded_by_telegram_id=uploaded_by_telegram_id,
            )
            result = {
                "dataset_id": dataset.id,
                "dataset_name": dataset.name,
                "filename": file.filename,
                "record_count": dataset.record_count,
                "skipped_count": getattr(dataset, "skipped_count", 0),
            }
            results.append(result)
            total_imported += dataset.record_count
            total_skipped += getattr(dataset, "skipped_count", 0)

        return templates.TemplateResponse(
            request=request,
            name="upload.html",
            context={
                "bot_name": BOT_NAME,
                "admin_contact": ADMIN_CONTACT,
                "results": results,
                "total_imported": total_imported,
                "total_skipped": total_skipped,
            },
        )
    except Exception as e:
        return templates.TemplateResponse(
            request=request,
            name="upload.html",
            context={
                "bot_name": BOT_NAME,
                "admin_contact": ADMIN_CONTACT,
                "results": [],
                "total_imported": 0,
                "total_skipped": 0,
                "error": str(e),
            },
            status_code=400,
        )
    finally:
        db.close()


@app.post("/upload")
async def upload_dataset(
    dataset_name: str = Form(...),
    uploaded_by_telegram_id: int | None = Form(default=None),
    files: List[UploadFile] = File(...),
):
    db = get_session()
    try:
        results = []
        total_imported = 0
        total_skipped = 0

        for file in files:
            content = await file.read()
            dataset = import_by_filename(
                db=db,
                filename=file.filename or "",
                raw_bytes=content,
                dataset_name=f"{dataset_name} - {file.filename}" if len(files) > 1 else dataset_name,
                uploaded_by_telegram_id=uploaded_by_telegram_id,
            )
            results.append({
                "dataset_id": dataset.id,
                "dataset_name": dataset.name,
                "filename": file.filename,
                "record_count": dataset.record_count,
                "skipped_count": getattr(dataset, "skipped_count", 0),
            })
            total_imported += dataset.record_count
            total_skipped += getattr(dataset, "skipped_count", 0)

        return JSONResponse({
            "uploaded_files": len(results),
            "total_imported": total_imported,
            "total_skipped": total_skipped,
            "results": results,
        })
    finally:
        db.close()
