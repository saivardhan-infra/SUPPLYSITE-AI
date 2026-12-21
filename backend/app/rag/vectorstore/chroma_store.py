from pathlib import Path

import chromadb


COLLECTION_NAME = "vehicle_brochures"
DEFAULT_PERSIST_DIRECTORY = Path(__file__).resolve().parents[4] / "data" / "chroma_db"


class ChromaVectorStore:
    def __init__(self, persist_directory: str | Path | None = None) -> None:
        self.persist_directory = Path(
            persist_directory
            if persist_directory is not None
            else DEFAULT_PERSIST_DIRECTORY
        )
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self.persist_directory))
        self._collection = self._client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )

    def upsert_chunks(self, chunks: list[dict], embeddings: list[dict]) -> None:
        if not chunks or not embeddings:
            raise ValueError("chunks and embeddings must not be empty")
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have matching lengths")

        ids = []
        documents = []
        metadatas = []
        vectors = []
        for chunk, embedded in zip(chunks, embeddings, strict=True):
            chunk_id = chunk.get("chunk_id")
            if (
                not isinstance(chunk_id, (int, str))
                or isinstance(chunk_id, bool)
                or not str(chunk_id).strip()
            ):
                raise ValueError("Each chunk must have a valid chunk_id")
            if embedded.get("chunk_id") != chunk_id:
                raise ValueError("Chunk IDs and embeddings must match in order")

            page_number = chunk.get("page_number")
            if (
                not isinstance(page_number, int)
                or isinstance(page_number, bool)
                or page_number < 1
            ):
                raise ValueError("Each chunk must have a positive page_number")

            text = chunk.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Each chunk must contain non-empty text")

            vector = embedded.get("embedding")
            if not isinstance(vector, (list, tuple)) or not vector:
                raise ValueError("Each chunk must have a non-empty embedding")

            ids.append(str(chunk_id))
            documents.append(text)
            metadatas.append(
                {
                    "chunk_id": chunk_id,
                    "page_number": page_number,
                }
            )
            vectors.append(vector)

        if len(ids) != len(set(ids)):
            raise ValueError("Chunk IDs must be unique within an upsert")

        self._collection.upsert(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
            embeddings=vectors,
        )

    def search(
        self,
        query_embedding: list[float],
        n_results: int = 5,
    ) -> list[dict]:
        if not query_embedding:
            raise ValueError("query_embedding must not be empty")
        if n_results <= 0:
            raise ValueError("n_results must be positive")
        if self._collection.count() == 0:
            return []

        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"],
        )
        matches = []
        for chunk_id, document, metadata, distance in zip(
            results["ids"][0],
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
            strict=True,
        ):
            matches.append(
                {
                    "chunk_id": metadata["chunk_id"],
                    "page_number": metadata["page_number"],
                    "text": document,
                    "distance": distance,
                    "similarity": 1 - distance,
                }
            )
        return matches

    def count(self) -> int:
        return self._collection.count()
