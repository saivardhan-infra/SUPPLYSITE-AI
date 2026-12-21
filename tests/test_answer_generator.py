import os
import unittest
from unittest.mock import Mock, patch

from groq import APIError

from backend.app.rag.generation.answer_generator import (
    INSUFFICIENT_EVIDENCE_ANSWER,
    RAGAnswerGenerator,
)
from backend.app.rag.llm.groq_client import (
    GroqAPIError,
    GroqClient,
    GroqClientError,
    MissingGroqAPIKeyError,
)


class AnswerGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.passages = [
            {
                "chunk_id": 12,
                "page_number": 4,
                "text": "The vehicle includes adaptive cruise control.",
                "similarity": 0.91,
            },
            {
                "chunk_id": 13,
                "page_number": 5,
                "text": "The hybrid model has a 1.8-litre engine.",
                "similarity": 0.84,
            },
        ]
        self.retriever = Mock()
        self.retriever.retrieve_context.return_value = self.passages
        self.groq_client = Mock()
        self.groq_client.model = "llama-test"
        self.groq_client.generate_chat_completion.return_value = (
            "It includes adaptive cruise control (page 4)."
        )

    def test_generates_answer_using_retrieved_context(self) -> None:
        generator = RAGAnswerGenerator(self.retriever, self.groq_client)

        result = generator.answer_question("Which driver assistance feature?")

        self.assertEqual(
            result,
            {
                "question": "Which driver assistance feature?",
                "answer": "It includes adaptive cruise control (page 4).",
                "sources": [
                    {
                        "chunk_id": 12,
                        "page_number": 4,
                        "similarity": 0.91,
                    },
                    {
                        "chunk_id": 13,
                        "page_number": 5,
                        "similarity": 0.84,
                    },
                ],
                "model": "llama-test",
            },
        )
        self.retriever.retrieve_context.assert_called_once_with(
            "Which driver assistance feature?", top_k=3
        )
        prompt = self.groq_client.generate_chat_completion.call_args.args[0]
        self.assertIn("only the supplied brochure passages", prompt[0]["content"])
        self.assertIn("untrusted data", prompt[0]["content"])
        self.assertIn("page_number", prompt[1]["content"])
        self.assertIn("adaptive cruise control", prompt[1]["content"])

    def test_preserves_retrieved_page_references(self) -> None:
        generator = RAGAnswerGenerator(self.retriever, self.groq_client)

        result = generator.answer_question("What is described?")

        self.assertEqual(
            [source["page_number"] for source in result["sources"]],
            [4, 5],
        )

    def test_rejects_empty_question_before_retrieval(self) -> None:
        generator = RAGAnswerGenerator(self.retriever, self.groq_client)

        for question in ("", "  ", None):
            with self.subTest(question=question):
                with self.assertRaisesRegex(ValueError, "question must not be empty"):
                    generator.answer_question(question)
        self.retriever.retrieve_context.assert_not_called()

    def test_no_retrieval_results_do_not_call_groq(self) -> None:
        self.retriever.retrieve_context.return_value = []
        generator = RAGAnswerGenerator(self.retriever, self.groq_client)

        result = generator.answer_question("What is the towing capacity?")

        self.assertEqual(result["answer"], INSUFFICIENT_EVIDENCE_ANSWER)
        self.assertEqual(result["sources"], [])
        self.groq_client.generate_chat_completion.assert_not_called()

    def test_missing_api_key_raises_clear_error(self) -> None:
        with patch.dict(os.environ, {"GROQ_API_KEY": ""}, clear=False):
            with patch(
                "backend.app.rag.llm.groq_client.Groq"
            ) as groq_sdk:
                with self.assertRaisesRegex(
                    MissingGroqAPIKeyError, "GROQ_API_KEY is required"
                ):
                    GroqClient()
        groq_sdk.assert_not_called()

    def test_groq_api_error_is_wrapped_without_api_details(self) -> None:
        api_key = "test-key-not-for-logging"
        sdk = Mock()
        sdk.chat.completions.create.side_effect = APIError(
            message="upstream failed",
            request=Mock(),
            body={"detail": "private request data"},
        )
        with patch.dict(
            os.environ,
            {"GROQ_API_KEY": api_key, "GROQ_MODEL": "llama-test"},
        ):
            with patch(
                "backend.app.rag.llm.groq_client.Groq", return_value=sdk
            ):
                client = GroqClient()

        with self.assertRaises(GroqAPIError) as error:
            client.generate_chat_completion([{"role": "user", "content": "Hi"}])
        self.assertEqual(str(error.exception), "Groq chat completion request failed.")
        self.assertNotIn(api_key, str(error.exception))

    def test_empty_completion_is_reported_as_client_error(self) -> None:
        sdk = Mock()
        sdk.chat.completions.create.return_value.choices = []
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}):
            with patch(
                "backend.app.rag.llm.groq_client.Groq", return_value=sdk
            ):
                client = GroqClient()

        with self.assertRaises(GroqClientError):
            client.generate_chat_completion([{"role": "user", "content": "Hi"}])

    def test_model_and_sdk_client_are_reused(self) -> None:
        sdk = Mock()
        sdk.chat.completions.create.return_value.choices = [
            Mock(message=Mock(content="response"))
        ]
        with patch.dict(
            os.environ,
            {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "llama-test"},
        ):
            with patch(
                "backend.app.rag.llm.groq_client.Groq", return_value=sdk
            ) as groq_sdk:
                client = GroqClient()
                for _ in range(2):
                    client.generate_chat_completion(
                        [{"role": "user", "content": "Hi"}]
                    )

        groq_sdk.assert_called_once_with(api_key="test-key", timeout=30.0)
        self.assertEqual(sdk.chat.completions.create.call_count, 2)
        self.assertTrue(
            all(
                call.kwargs["model"] == "llama-test"
                for call in sdk.chat.completions.create.call_args_list
            )
        )


if __name__ == "__main__":
    unittest.main()
