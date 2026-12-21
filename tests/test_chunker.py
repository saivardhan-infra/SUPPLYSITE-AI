import unittest

from backend.app.rag.processing.chunker import chunk_documents


class ChunkDocumentsTests(unittest.TestCase):
    def test_splits_text_to_chunk_size(self) -> None:
        words = "one two three four five six seven eight nine"
        chunks = chunk_documents(
            [{"page_number": 1, "text": words}],
            chunk_size=4,
            overlap=0,
        )

        self.assertEqual(
            [chunk["text"] for chunk in chunks],
            ["one two three four", "five six seven eight", "nine"],
        )
        self.assertTrue(all(len(chunk["text"].split()) <= 4 for chunk in chunks))

    def test_chunks_overlap_by_requested_word_count(self) -> None:
        chunks = chunk_documents(
            [{"page_number": 1, "text": "one two three four five six"}],
            chunk_size=4,
            overlap=2,
        )

        self.assertEqual(
            [chunk["text"] for chunk in chunks],
            ["one two three four", "three four five six"],
        )
        self.assertEqual(
            chunks[0]["text"].split()[-2:],
            chunks[1]["text"].split()[:2],
        )

    def test_default_chunk_size_and_overlap(self) -> None:
        words = [f"word{index}" for index in range(900)]
        chunks = chunk_documents([{"page_number": 1, "text": " ".join(words)}])

        first_words = chunks[0]["text"].split()
        second_words = chunks[1]["text"].split()
        self.assertEqual([len(chunk["text"].split()) for chunk in chunks], [500, 500])
        self.assertEqual(first_words[-100:], second_words[:100])

    def test_preserves_page_numbers_and_sequential_chunk_ids(self) -> None:
        chunks = chunk_documents(
            [
                {"page_number": 3, "text": "one two three four five"},
                {"page_number": 8, "text": "six seven"},
            ],
            chunk_size=3,
            overlap=1,
        )

        self.assertEqual(
            [chunk["page_number"] for chunk in chunks],
            [3, 3, 8],
        )
        self.assertEqual([chunk["chunk_id"] for chunk in chunks], [1, 2, 3])

    def test_empty_input_returns_no_chunks(self) -> None:
        self.assertEqual(chunk_documents([]), [])

    def test_rejects_invalid_chunk_size_and_overlap(self) -> None:
        with self.assertRaises(ValueError):
            chunk_documents([], chunk_size=0)
        with self.assertRaises(ValueError):
            chunk_documents([], chunk_size=2, overlap=2)
        with self.assertRaises(ValueError):
            chunk_documents([], chunk_size=2, overlap=-1)


if __name__ == "__main__":
    unittest.main()
