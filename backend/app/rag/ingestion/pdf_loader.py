from pathlib import Path

import pymupdf


def extract_text_from_pdf(pdf_path: str) -> list[dict]:
    if not Path(pdf_path).is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    pages = []
    with pymupdf.open(pdf_path) as document:
        for page_number, page in enumerate(document, start=1):
            text = page.get_text()
            if text.strip():
                pages.append({"page_number": page_number, "text": text})

    return pages
