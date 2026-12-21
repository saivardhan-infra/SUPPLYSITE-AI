import os
import sys
import unittest
from pathlib import Path

BACKEND_PATH = str(Path(__file__).resolve().parents[1] / "backend")
if BACKEND_PATH not in sys.path:
    sys.path.insert(0, BACKEND_PATH)

from app.main import app
from fastapi.middleware.cors import CORSMiddleware


class FrontendCORSTests(unittest.TestCase):
    def test_cors_is_limited_to_one_explicit_frontend_origin(self) -> None:
        cors = next(
            middleware
            for middleware in app.user_middleware
            if middleware.cls is CORSMiddleware
        )
        configured_origin = os.getenv(
            "FRONTEND_ORIGIN",
            "http://localhost:5173",
        ).strip()

        self.assertEqual(cors.kwargs["allow_origins"], [configured_origin])
        self.assertNotEqual(cors.kwargs["allow_origins"], ["*"])
        self.assertFalse(cors.kwargs["allow_credentials"])
        self.assertEqual(cors.kwargs["allow_methods"], ["GET", "POST"])
