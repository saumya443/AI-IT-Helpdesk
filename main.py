
import hashlib
import logging
import os
import secrets
import psycopg
import tempfile
import uuid

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import (
    Depends,
    FastAPI,
    File,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware
from supabase import create_client

import agent
import auth
import database
import rag


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PDF_DIRECTORY = BASE_DIR / "data" / "pdfs"
PDF_DIRECTORY.mkdir(parents=True, exist_ok=True)

MAX_PDF_BYTES = 10 * 1024 * 1024
SUPABASE_BUCKET = "helpdesk-pdfs"

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

ALLOWED_TICKET_STATUSES = {"Open", "In Progress", "Resolved"}

logger = logging.getLogger("helpdesk")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError(
        "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be configured."
    )

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


# --------------------------------------------------
# SUPABASE STORAGE HELPERS
# --------------------------------------------------

def upload_pdf_to_storage(stored_name: str, content: bytes) -> None:
    supabase.storage.from_(SUPABASE_BUCKET).upload(
        path=stored_name,
        file=content,
        file_options={
            "content-type": "application/pdf",
            "upsert": "true",
        },
    )


def download_pdf_from_storage(stored_name: str) -> bytes:
    return supabase.storage.from_(SUPABASE_BUCKET).download(stored_name)


def delete_pdf_from_storage(stored_name: str) -> None:
    supabase.storage.from_(SUPABASE_BUCKET).remove([stored_name])


def create_temp_pdf(content: bytes) -> Path:
    temp_file = tempfile.NamedTemporaryFile(
        suffix=".pdf",
        delete=False,
    )
    try:
        temp_file.write(content)
        temp_file.close()
        return Path(temp_file.name)
    except Exception:
        temp_file.close()
        Path(temp_file.name).unlink(missing_ok=True)
        raise


# --------------------------------------------------
# SESSION AND ADMIN CONFIGURATION
# --------------------------------------------------

def _session_secret() -> str:
    configured_secret = os.getenv("SESSION_SECRET", "").strip()

    if configured_secret:
        return configured_secret

    secret_file = BASE_DIR / "data" / ".session_secret"
    secret_file.parent.mkdir(parents=True, exist_ok=True)

    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()

    generated_secret = secrets.token_urlsafe(48)

    try:
        with secret_file.open("x", encoding="utf-8") as file:
            file.write(generated_secret)
    except FileExistsError:
        return secret_file.read_text(encoding="utf-8").strip()

    return generated_secret


def _bootstrap_admin() -> None:
    email = os.getenv("ADMIN_EMAIL", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")

    name = (
        os.getenv("ADMIN_NAME", "IT Administrator").strip()
        or "IT Administrator"
    )

    if not email and not password:
        logger.warning(
            "Admin account is not configured; "
            "set ADMIN_EMAIL and ADMIN_PASSWORD."
        )
        return

    if not email or not password or len(password) < 12:
        raise RuntimeError(
            "Configure both ADMIN_EMAIL and ADMIN_PASSWORD "
            "(at least 12 characters)."
        )

    existing_user = database.find_user_by_email(email)

    if existing_user:
        if existing_user["role"] != "admin":
            raise RuntimeError(
                "ADMIN_EMAIL belongs to a non-admin account."
            )
        return

    database.create_user(
        name,
        email,
        auth.hash_password(password),
        role="admin",
    )

    logger.info("Initial admin account configured for %s.", email)


# --------------------------------------------------
# APPLICATION LIFESPAN
# --------------------------------------------------

@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Starting AI IT Helpdesk application.")

    database.init_db()
    _bootstrap_admin()

    # Demo PDFs are already indexed in pgvector.
    # New admin uploads are indexed inside the upload endpoint.

    logger.info("Application startup initialization complete.")

    yield

    logger.info("Application shutdown complete.")


app = FastAPI(
    title="Agentic AI IT Helpdesk Assistant",
    lifespan=lifespan,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=_session_secret(),
    session_cookie="helpdesk_session",
    same_site="lax",
    https_only=False,
    max_age=60 * 60 * 8,
)

app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static",
)

templates = Jinja2Templates(
    directory=BASE_DIR / "templates"
)


# --------------------------------------------------
# REQUEST MODELS
# --------------------------------------------------

class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=256)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class TicketConfirmation(BaseModel):
    offer_id: str = Field(min_length=32, max_length=64)
    confirmed: bool


class TicketStatusUpdate(BaseModel):
    status: str


# --------------------------------------------------
# BASIC PAGES
# --------------------------------------------------

@app.get("/")
def home(request: Request):
    user_id = request.session.get("user_id")

    if isinstance(user_id, int):
        user = database.find_user_by_id(user_id)

        if user:
            return RedirectResponse(
                "/dashboard",
                status_code=status.HTTP_303_SEE_OTHER,
            )

        request.session.clear()

    return templates.TemplateResponse(
        request,
        "index.html",
    )


@app.get("/login")
def login_page(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse(
            "/dashboard",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return templates.TemplateResponse(
        request,
        "login.html",
    )


@app.get("/register")
def register_page(request: Request):
    if request.session.get("user_id"):
        return RedirectResponse(
            "/dashboard",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    return templates.TemplateResponse(
        request,
        "register.html",
    )


@app.get("/dashboard")
def dashboard(
    request: Request,
    user: dict = Depends(auth.get_current_user),
):
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"user": user},
    )


# --------------------------------------------------
# AUTHENTICATION
# --------------------------------------------------

@app.post("/api/register")
def register(payload: RegisterRequest):
    name = payload.name.strip()
    email = payload.email.strip().lower()

    if not name or "@" not in email:
        raise HTTPException(
            status_code=422,
            detail="Enter a valid name and email address.",
        )

    if database.find_user_by_email(email):
        raise HTTPException(
            status_code=409,
            detail="An account with that email already exists.",
        )

    try:
        user_id = database.create_user(
            name,
            email,
            auth.hash_password(payload.password),
        )

    except psycopg.IntegrityError as error:
        raise HTTPException(
            status_code=409,
            detail="An account with that email already exists.",
        ) from error

    return {
        "user_id": user_id,
        "message": "Registration complete. Please log in.",
    }


@app.post("/api/login")
def login(payload: LoginRequest, request: Request):
    user = database.find_user_by_email(payload.email)

    if not user or not auth.verify_password(
        payload.password,
        user["password_hash"],
    ):
        raise HTTPException(
            status_code=401,
            detail="Email or password is incorrect.",
        )

    request.session.clear()
    request.session["user_id"] = int(user["user_id"])

    return {
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
    }


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"message": "Logged out."}


@app.get("/api/me")
def current_user(
    user: dict = Depends(auth.get_current_user),
):
    return user


# --------------------------------------------------
# EMPLOYEE CHAT
# --------------------------------------------------

@app.get("/api/history")
def chat_history(
    user: dict = Depends(auth.require_employee),
):
    return [
        dict(row)
        for row in database.get_chat_history(user["user_id"])
    ]


@app.post("/api/chat")
def chat(
    payload: ChatRequest,
    user: dict = Depends(auth.require_employee),
):
    question = payload.message.strip()

    if not question:
        raise HTTPException(
            status_code=422,
            detail="Message cannot be empty.",
        )

    result = agent.answer_question(
        user["user_id"],
        question,
    )

    database.save_chat_message(
        user["user_id"],
        question,
        "user",
    )

    database.save_chat_message(
        user["user_id"],
        result["answer"],
        "assistant",
    )

    return result


# --------------------------------------------------
# TICKETS
# --------------------------------------------------

@app.post("/api/tickets/confirm")
def confirm_ticket(
    payload: TicketConfirmation,
    user: dict = Depends(auth.require_employee),
):
    result = agent.confirm_support_ticket(
        user["user_id"],
        payload.offer_id,
        payload.confirmed,
    )

    if result["created"]:
        database.save_chat_message(
            user["user_id"],
            result["message"],
            "assistant",
        )

    return result


@app.get("/api/tickets")
def my_tickets(
    user: dict = Depends(auth.require_employee),
):
    return [
        dict(row)
        for row in database.get_user_tickets(user["user_id"])
    ]


# --------------------------------------------------
# ADMIN: UPLOAD PDF
# --------------------------------------------------

@app.post("/api/admin/documents")
async def upload_document(
    file: UploadFile = File(...),
    _: dict = Depends(auth.require_admin),
):
    filename = Path(file.filename or "").name

    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=415,
            detail="Upload a PDF file.",
        )

    content = await file.read(MAX_PDF_BYTES + 1)

    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413,
            detail="PDF must be 10 MB or smaller.",
        )

    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=415,
            detail="The uploaded file is not a valid PDF.",
        )

    digest = hashlib.sha256(content).hexdigest()

    duplicate = database.find_document_by_hash(digest)

    if duplicate:
        return {
            "document_id": duplicate["document_id"],
            "display_name": duplicate["display_name"],
            "duplicate": True,
            "message": "This PDF is already in the knowledge base.",
        }

    safe_filename = "".join(
        character
        for character in filename
        if character.isalnum() or character in ("-", "_", ".", " ")
    ).strip(" .")

    display_name = safe_filename or "uploaded-document.pdf"

    stored_name = f"{secrets.token_hex(12)}.pdf"
    source_id = uuid.uuid4().hex

    temp_path = None
    storage_uploaded = False

    try:
        upload_pdf_to_storage(stored_name, content)
        storage_uploaded = True

        temp_path = create_temp_pdf(content)

        pipeline = rag.get_pipeline()

        chunk_count = pipeline.ingest_pdf(
            temp_path,
            source_name=display_name,
            source_id=source_id,
        )

        document_id = database.add_uploaded_document(
            display_name,
            stored_name,
            digest,
            source_id,
        )

    except Exception as error:
        try:
            rag.VectorStoreManager().delete_source(source_id)
        except Exception:
            logger.exception(
                "Could not remove incomplete vectors."
            )

        if storage_uploaded:
            try:
                delete_pdf_from_storage(stored_name)
            except Exception:
                logger.exception(
                    "Could not remove incomplete uploaded PDF."
                )

        logger.exception(
            "Could not ingest uploaded PDF %s.",
            display_name,
        )

        raise HTTPException(
            status_code=422,
            detail=(
                "The PDF could not be processed. "
                "Check that it contains readable text."
            ),
        ) from error

    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)

    return {
        "document_id": document_id,
        "display_name": display_name,
        "chunk_count": chunk_count,
        "duplicate": False,
        "message": "PDF added to the knowledge base.",
    }


# --------------------------------------------------
# ADMIN: REPLACE PDF
# --------------------------------------------------

@app.put("/api/admin/documents/{document_id}")
async def replace_document(
    document_id: int,
    file: UploadFile = File(...),
    _: dict = Depends(auth.require_admin),
):
    existing = database.find_document_by_id(document_id)

    if existing is None:
        raise HTTPException(
            status_code=404,
            detail="Document was not found.",
        )

    filename = Path(file.filename or "").name

    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=415,
            detail="Upload a PDF file.",
        )

    content = await file.read(MAX_PDF_BYTES + 1)

    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=413,
            detail="PDF must be 10 MB or smaller.",
        )

    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=415,
            detail="The uploaded file is not a valid PDF.",
        )

    digest = hashlib.sha256(content).hexdigest()

    duplicate = database.find_document_by_hash(
        digest,
        exclude_document_id=document_id,
    )

    if duplicate:
        raise HTTPException(
            status_code=409,
            detail=(
                "This PDF is already indexed as "
                f"{duplicate['display_name']}."
            ),
        )

    safe_filename = "".join(
        character
        for character in filename
        if character.isalnum() or character in ("-", "_", ".", " ")
    ).strip(" .")

    display_name = safe_filename or existing["display_name"]

    stored_name = f"{secrets.token_hex(12)}.pdf"
    source_id = uuid.uuid4().hex

    old_stored_name = existing["stored_name"]
    old_source_id = existing["source_id"] or old_stored_name

    temp_path = None
    old_temp_path = None
    pipeline = None

    try:
        old_content = download_pdf_from_storage(old_stored_name)
        old_temp_path = create_temp_pdf(old_content)

        upload_pdf_to_storage(stored_name, content)

        temp_path = create_temp_pdf(content)

        pipeline = rag.get_pipeline()

        chunk_count = pipeline.ingest_pdf(
            temp_path,
            source_name=display_name,
            source_id=source_id,
        )

        database.update_uploaded_document(
            document_id,
            display_name,
            stored_name,
            digest,
            source_id,
        )

        pipeline.delete_document(
            old_source_id,
            legacy_source=str(
                (PDF_DIRECTORY / old_stored_name).resolve()
            ),
        )

        delete_pdf_from_storage(old_stored_name)

    except Exception as error:
        logger.exception(
            "Could not replace indexed PDF %s.",
            existing["display_name"],
        )

        try:
            database.update_uploaded_document(
                document_id,
                existing["display_name"],
                old_stored_name,
                existing["sha256"],
                old_source_id,
            )

            if pipeline is not None:
                pipeline.delete_document(source_id)

                if not pipeline.vector_store.has_source(old_source_id):
                    if old_temp_path is None:
                        old_content = download_pdf_from_storage(
                            old_stored_name
                        )
                        old_temp_path = create_temp_pdf(old_content)

                    pipeline.ingest_pdf(
                        old_temp_path,
                        source_name=existing["display_name"],
                        source_id=old_source_id,
                    )

        except Exception:
            logger.exception(
                "Could not restore the previous knowledge-base document."
            )

        try:
            delete_pdf_from_storage(stored_name)
        except Exception:
            logger.exception(
                "Could not remove replacement PDF from Storage."
            )

        raise HTTPException(
            status_code=422,
            detail=(
                "The PDF could not be replaced safely. "
                "The previous document was retained where possible."
            ),
        ) from error

    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)

        if old_temp_path:
            old_temp_path.unlink(missing_ok=True)

    return {
        "document_id": document_id,
        "display_name": display_name,
        "chunk_count": chunk_count,
        "message": "Document replaced and re-indexed.",
    }


# --------------------------------------------------
# ADMIN: DELETE PDF
# --------------------------------------------------

@app.delete("/api/admin/documents/{document_id}")
def delete_document(
    document_id: int,
    _: dict = Depends(auth.require_admin),
):
    document = database.find_document_by_id(document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document was not found.",
        )

    stored_name = document["stored_name"]

    try:
        rag.VectorStoreManager().delete_source(
            document["source_id"] or stored_name,
            legacy_source=str(
                (PDF_DIRECTORY / stored_name).resolve()
            ),
        )

        delete_pdf_from_storage(stored_name)

        database.delete_uploaded_document(document_id)

    except Exception as error:
        logger.exception(
            "Could not delete indexed PDF %s.",
            document["display_name"],
        )

        raise HTTPException(
            status_code=503,
            detail=(
                "The document could not be fully removed. "
                "Please retry."
            ),
        ) from error

    return {
        "document_id": document_id,
        "message": "Document and its indexed chunks were deleted.",
    }


# --------------------------------------------------
# ADMIN: DOCUMENT LIST
# --------------------------------------------------

@app.get("/api/admin/documents")
def uploaded_documents(
    _: dict = Depends(auth.require_admin),
):
    return [
        dict(row)
        for row in database.get_uploaded_documents()
    ]


# --------------------------------------------------
# ADMIN: TICKET MANAGEMENT
# --------------------------------------------------

@app.get("/api/admin/tickets")
def all_tickets(
    _: dict = Depends(auth.require_admin),
):
    return [
        dict(row)
        for row in database.get_all_tickets()
    ]


@app.patch("/api/admin/tickets/{ticket_id}")
def change_ticket_status(
    ticket_id: int,
    payload: TicketStatusUpdate,
    _: dict = Depends(auth.require_admin),
):
    if payload.status not in ALLOWED_TICKET_STATUSES:
        raise HTTPException(
            status_code=422,
            detail="Status must be Open, In Progress, or Resolved.",
        )

    if not database.update_ticket_status(
        ticket_id,
        payload.status,
    ):
        raise HTTPException(
            status_code=404,
            detail="Ticket was not found.",
        )

    return {
        "ticket_id": ticket_id,
        "status": payload.status,
    }
