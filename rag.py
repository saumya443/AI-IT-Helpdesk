
import os
import uuid
from pathlib import Path
from typing import Any

import database
from dotenv import load_dotenv
from fastembed import TextEmbedding
from pgvector import Vector
from pgvector.psycopg import register_vector
from langchain_community.document_loaders.pdf import PyPDFLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

PDF_DIRECTORY = BASE_DIR / "data" / "pdfs"
PDF_DIRECTORY.mkdir(parents=True, exist_ok=True)

DEFAULT_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "800"))
DEFAULT_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "100"))
DEFAULT_TOP_K = int(os.getenv("RAG_TOP_K", "5"))
DEFAULT_SCORE_THRESHOLD = float(
    os.getenv("RAG_SCORE_THRESHOLD", "0.48")
)

EMBEDDING_DIMENSION = 384
TABLE_NAME = "rag_chunks"


def load_pdf(pdf_path: str | Path) -> list[Document]:
    path = Path(pdf_path).resolve()
    return PyPDFLoader(str(path)).load()


def load_all_pdfs(
    folder_path: str | Path = PDF_DIRECTORY,
) -> list[Document]:
    documents = []

    for path in sorted(Path(folder_path).glob("*.pdf")):
        documents.extend(load_pdf(path))

    return documents


def split_docs(
    documents: list[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Document]:

    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("Invalid chunk size or overlap.")

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )

    return splitter.split_documents(documents)


class EmbeddingManager:

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
    ) -> None:
        self.model_name = model_name
        self.embedding_dimension = EMBEDDING_DIMENSION

        self.model = TextEmbedding(
            model_name=model_name,
            threads=1,
        )

    def generate_embeddings(self, texts: list[str]) -> Any:
        embeddings = list(self.model.embed(texts))

        return embeddings


def _clean_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    cleaned = {}

    for key, value in metadata.items():
        if value is None:
            continue

        if isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
        else:
            cleaned[key] = str(value)

    return cleaned


class VectorStoreManager:
    """Supabase PostgreSQL pgvector storage."""

    def __init__(
        self,
        persist_directory: str | Path = PDF_DIRECTORY,
        collection_name: str = "pdf_documents",
    ) -> None:

        self.persist_directory = str(persist_directory)
        self.collection_name = collection_name

        self._initialize_table()

    def _initialize_table(self) -> None:

        with database.get_connection() as conn:

            conn.execute(
                "CREATE EXTENSION IF NOT EXISTS vector;"
            )

            register_vector(conn)

            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                    id TEXT PRIMARY KEY,
                    source_id TEXT,
                    content TEXT NOT NULL,
                    metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                    embedding vector({EMBEDDING_DIMENSION}) NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
                """
            )

            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_rag_chunks_source_id
                ON {TABLE_NAME} (source_id);
                """
            )

    def add_documents(
        self,
        documents: list[Document],
        embeddings: Any,
    ) -> list[str]:

        if len(documents) != len(embeddings):
            raise ValueError(
                "Documents and embeddings count mismatch."
            )

        if not documents:
            return []

        from psycopg.types.json import Jsonb

        ids = []
        rows = []

        for document, embedding in zip(documents, embeddings):

            doc_id = f"doc_{uuid.uuid4()}"
            ids.append(doc_id)

            metadata = _clean_metadata(
                dict(document.metadata)
            )

            metadata["content_length"] = len(
                document.page_content
            )

            rows.append(
                (
                    doc_id,
                    metadata.get("source_id"),
                    document.page_content,
                    Jsonb(metadata),
                    Vector(embedding.tolist()),
                )
            )

        with database.get_connection() as conn:

            register_vector(conn)

            with conn.cursor() as cursor:
                cursor.executemany(
                    f"""
                    INSERT INTO {TABLE_NAME}
                    (id, source_id, content, metadata, embedding)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    rows,
                )

        return ids

    def has_source(self, source_id: str) -> bool:

        with database.get_connection() as conn:
            result = conn.execute(
                f"""
                SELECT 1
                FROM {TABLE_NAME}
                WHERE source_id = %s
                LIMIT 1
                """,
                (source_id,),
            ).fetchone()

        return result is not None

    def delete_source(
        self,
        source_id: str,
        legacy_source: str | None = None,
    ) -> None:

        with database.get_connection() as conn:

            if legacy_source:
                conn.execute(
                    f"""
                    DELETE FROM {TABLE_NAME}
                    WHERE source_id = %s
                       OR metadata ->> 'source' = %s
                    """,
                    (source_id, legacy_source),
                )
            else:
                conn.execute(
                    f"""
                    DELETE FROM {TABLE_NAME}
                    WHERE source_id = %s
                    """,
                    (source_id,),
                )

    def count(self) -> int:

        with database.get_connection() as conn:
            result = conn.execute(
                f"SELECT COUNT(*) AS total FROM {TABLE_NAME}"
            ).fetchone()

        return result["total"]


class RAGRetriever:

    def __init__(
        self,
        embedding_manager: EmbeddingManager,
        vector_store: VectorStoreManager,
    ):
        self.embedding_manager = embedding_manager
        self.vector_store = vector_store

    def retrieve(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        score_threshold: float = DEFAULT_SCORE_THRESHOLD,
    ) -> list[dict[str, Any]]:

        if top_k < 1:
            raise ValueError("top_k must be at least one.")

        if self.vector_store.count() == 0:
            return []

        query_embedding = (
            self.embedding_manager.generate_embeddings([query])[0]
        )

        vector = Vector(query_embedding.tolist())

        with database.get_connection() as conn:

            register_vector(conn)

            rows = conn.execute(
                f"""
                SELECT
                    id,
                    content,
                    metadata,
                    embedding <=> %s AS distance
                FROM {TABLE_NAME}
                ORDER BY embedding <=> %s
                LIMIT %s
                """,
                (vector, vector, top_k),
            ).fetchall()

        retrieved = []

        for rank, row in enumerate(rows, start=1):

            distance = float(row["distance"])
            similarity = 1.0 - distance

            if similarity >= score_threshold:
                retrieved.append(
                    {
                        "id": row["id"],
                        "document": row["content"],
                        "metadata": row["metadata"] or {},
                        "distance": distance,
                        "similarity_score": similarity,
                        "rank": rank,
                    }
                )

        return retrieved


class RAGPipeline:

    def __init__(self) -> None:

        self.embedding_manager = EmbeddingManager()
        self.vector_store = VectorStoreManager()

        dimension = self.embedding_manager.embedding_dimension

        if dimension != EMBEDDING_DIMENSION:
            raise RuntimeError(
                f"Expected {EMBEDDING_DIMENSION} dimensions, "
                f"received {dimension}."
            )

        self.retriever = RAGRetriever(
            self.embedding_manager,
            self.vector_store,
        )

    def ingest_pdf(
        self,
        pdf_path: str | Path,
        source_name: str | None = None,
        source_id: str | None = None,
    ) -> int:

        pages = load_pdf(pdf_path)

        if source_name:
            for page in pages:
                page.metadata["source"] = source_name

        if source_id:
            for page in pages:
                page.metadata["source_id"] = source_id

        chunks = split_docs(pages)

        if not chunks:
            raise ValueError(
                "The PDF contained no extractable text."
            )

        embeddings = (
            self.embedding_manager.generate_embeddings(
                [chunk.page_content for chunk in chunks]
            )
        )

        self.vector_store.add_documents(
            chunks,
            embeddings,
        )

        return len(chunks)

    def search(self, query: str) -> list[dict[str, Any]]:
        return self.retriever.retrieve(query)

    def delete_document(
        self,
        source_id: str,
        legacy_source: str | None = None,
    ) -> None:

        self.vector_store.delete_source(
            source_id,
            legacy_source,
        )


_pipeline: RAGPipeline | None = None


def get_pipeline() -> RAGPipeline:

    global _pipeline

    if _pipeline is None:
        _pipeline = RAGPipeline()

    return _pipeline
