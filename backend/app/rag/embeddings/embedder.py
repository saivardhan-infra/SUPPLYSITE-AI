from sentence_transformers import SentenceTransformer


MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class TextEmbedder:
    def __init__(self) -> None:
        self._model = SentenceTransformer(MODEL_NAME)

    def embed_chunks(self, chunks: list[dict]) -> list[dict]:
        if not chunks:
            raise ValueError("chunks must not be empty")

        texts = []
        for chunk in chunks:
            if "chunk_id" not in chunk:
                raise ValueError("Each chunk must include a chunk_id")
            text = chunk.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Each chunk must contain non-empty text")
            texts.append(text)

        vectors = self._model.encode(
            texts,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [
            {"chunk_id": chunk["chunk_id"], "embedding": vector.tolist()}
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
