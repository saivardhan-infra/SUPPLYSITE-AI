from app.rag.embeddings.embedder import TextEmbedder
from app.rag.vectorstore.chroma_store import ChromaVectorStore


class RAGRetriever:
    def __init__(self) -> None:
        self._embedder = TextEmbedder()
        self._vector_store = ChromaVectorStore()

    def retrieve_context(self, question: str, top_k: int = 3) -> list[dict]:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("question must not be empty")
        if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k <= 0:
            raise ValueError("top_k must be a positive integer")

        query = self._embedder.embed_chunks(
            [{"chunk_id": "query", "text": question}]
        )[0]
        return self._vector_store.search(query["embedding"], n_results=top_k)
