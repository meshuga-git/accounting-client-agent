"""Bounded, local English OCR. An OCR transcript is not independent source evidence."""

import os
import shutil
import subprocess

MAX_OCR_PAGES = 6


def read_page(image_path):
    """Return printed text candidates, or raise a safe operator diagnostic."""
    binary = shutil.which("tesseract")
    if binary is None:
        raise ValueError(
            "Local OCR unavailable (install Tesseract and English tessdata)"
        )
    try:
        result = subprocess.run(
            [binary, image_path, "stdout", "-l", "eng", "--psm", "6"],
            capture_output=True,
            check=True,
            timeout=8,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Local OCR unavailable or exceeded page processing limit"
        ) from exc
    text = result.stdout.decode("utf-8", errors="replace")
    if len(text) > 30_000:
        raise ValueError("OCR transcript exceeds size limit")
    return text
