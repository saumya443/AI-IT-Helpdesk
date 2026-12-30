import os
import uuid
from pathlib import Path
from typing import Any

import chromadb
from dotenv import load_dotenv
from langchain_community.document_loaders.pdf import PyPDFLoader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sentence_transformers import SentenceTransformer

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
PDF_DIRECTORY = BASE_DIR / "data" / "pdfs"
VECTOR_DIRECTORY = BASE_DIR / "data" / "vector_store"
PDF_DIRECTORY.mkdir(parents=True, exist_ok=True)
VECTOR_DIRECTORY.mkdir(parents=True, exist_ok=True)

DEFAULT_CHUNK_SIZE = int(os.getenv("RAG_CHUNK_SIZE", "800"))
DEFAULT_CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "100"))
DEFAULT_TOP_K = int(os.getenv("RAG_TOP_K", "5"))
DEFAULT_SCORE_THRESHOLD = float(os.getenv("RAG_SCORE_THRESHOLD", "0.48"))


def load_pdf(pdf_path: str | Path) -> list[Document]:
    """Load every PDF page with PyPDFLoader, keeping its source/page metadata."""
    path = Path(pdf_path).resolve()
    return PyPDFLoader(str(path)).load()


def load_all_pdfs(folder_path: str | Path = PDF_DIRECTORY) -> list[Document]:
    documents: list[Document] = []
    for path in sorted(Path(folder_path).glob("*.pdf")):
        documents.extend(load_pdf(path))
    return documents


def split_docs(
    documents: list[Document],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Document]:
    if chunk_size <= 0 or chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("Chunk size must be positive and overlap must be smaller than chunk size.")
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    return splitter.split_documents(documents)


class EmbeddingManager:
    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self.model = SentenceTransformer(model_name)

    def generate_embeddings(self, text: list[str]) -> Any:
        return self.model.encode(text, show_progress_bar=False)


def _chroma_metadata(metadata: dict[str, Any]) -> dict[str, str | int | float | bool]:
    cleaned: dict[str, str | int | float | bool] = {}
    for key, value in metadata.items():
        if value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
        else:
            cleaned[key] = str(value)
    return cleaned


class VectorStoreManager:
    def __init__(
        self,
        persist_directory: str | Path = VECTOR_DIRECTORY,
        collection_name: str = "pdf_documents",
    ) -> None:
        self.persist_directory = str(persist_directory)
        self.collection_name = collection_name
        Path(self.persist_directory).mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=self.persist_directory)
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"description": "vector store collection for pdf embeddings in RAG"},
        )

    def add_documents(self, documents: list[Document], embeddings: Any) -> list[str]:
        if len(documents) != len(embeddings):
            raise ValueError("Number of documents does not match number of embeddings.")
        if not documents:
            return []

        ids = [f"doc_{uuid.uuid4()}" for _ in documents]
        contents = [document.page_content for document in documents]
        metadatas = []
        for index, document in enumerate(documents):
            metadata = _chroma_metadata(dict(document.metadata))
            metadata["doc_index"] = index
            metadata["content_length"] = len(document.page_content)
            metadatas.append(metadata)

        self.collection.add(
            ids=ids,
            metadatas=metadatas,
            documents=contents,
            embeddings=embeddings.tolist(),
        )
        return ids

    def has_source(self, source_id: str) -> bool:
        result = self.collection.get(
            where={"source_id": source_id},
            limit=1,
            include=["metadatas"],
        )
        return bool(result["ids"])

    def delete_source(self, source_id: str, legacy_source: str | None = None) -> None:
        if self.has_source(source_id):
            self.collection.delete(where={"source_id": source_id})
        if legacy_source:
            legacy_result = self.collection.get(
                where={"source": legacy_source},
                limit=1,
                include=["metadatas"],
            )
            if legacy_result["ids"]:
                self.collection.delete(where={"source": legacy_source})


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    if not left_norm or not right_norm:
        return 0.0
    dot_product = sum(a * b for a, b in zip(left, right))
    return dot_product / (left_norm * right_norm)


class RAGRetriever:
    def __init__(self, embedding_manager: EmbeddingManager, vector_store: VectorStoreManager):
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
        if self.vector_store.collection.count() == 0:
            return []

        query_embedding = self.embedding_manager.generate_embeddings([query])[0]
        results = self.vector_store.collection.query(
            query_embeddings=[query_embedding.tolist()],
            n_results=min(top_k, self.vector_store.collection.count()),
            include=["documents", "metadatas", "distances", "embeddings"],
        )

        retrieved: list[dict[str, Any]] = []
        rows = zip(
            results["ids"][0],
            results["metadatas"][0],
            results["documents"][0],
            results["distances"][0],
            results["embeddings"][0],
        )
        for rank, (doc_id, metadata, document, distance, embedding) in enumerate(rows, start=1):
            similarity = _cosine_similarity(query_embedding.tolist(), embedding)
            if similarity >= score_threshold:
                retrieved.append(
                    {
                        "id": doc_id,
                        "document": document,
                        "metadata": metadata or {},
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
        self.retriever = RAGRetriever(self.embedding_manager, self.vector_store)
        if self.vector_store.collection.count():
            saved = self.vector_store.collection.get(limit=1, include=["embeddings"])
            stored_embeddings = saved["embeddings"]
            if len(stored_embeddings) > 0 and len(stored_embeddings[0]) != (
                self.embedding_manager.model.get_sentence_embedding_dimension()
            ):
                raise RuntimeError(
                    "The existing Chroma collection embedding size does not match "
                    "all-MiniLM-L6-v2. Keep the original collection and use its compatible model."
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
            raise ValueError("The PDF contained no extractable text.")
        embeddings = self.embedding_manager.generate_embeddings(
            [chunk.page_content for chunk in chunks]
        )
        self.vector_store.add_documents(chunks, embeddings)
        return len(chunks)

    def search(self, query: str) -> list[dict[str, Any]]:
        return self.retriever.retrieve(query)

    def delete_document(self, source_id: str, legacy_source: str | None = None) -> None:
        self.vector_store.delete_source(source_id, legacy_source)


_pipeline: RAGPipeline | None = None


def get_pipeline() -> RAGPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = RAGPipeline()
    return _pipeline
