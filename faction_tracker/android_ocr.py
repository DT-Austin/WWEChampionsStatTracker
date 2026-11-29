"""Android OCR backend for the APK build.

The desktop app uses Tesseract through :mod:`faction_tracker.ocr`. Android
cannot use that Windows-oriented setup, so the APK uses Google ML Kit's
on-device text recognizer through PyJNIus when it is available. The parser
still consumes plain OCR text, so screenshot parsing behavior stays shared
between the EXE and APK.

This module is import-safe on desktop: PyJNIus and Android classes are only
loaded when an OCR call is actually made on Android.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


class AndroidOCRUnavailable(RuntimeError):
    pass


def is_android() -> bool:
    return "ANDROID_ARGUMENT" in os.environ or hasattr(sys, "getandroidapilevel")


def parse_int_input(text: str | None) -> int | None:
    """Parse a user-entered integer with commas/spaces removed."""
    if text is None:
        return None
    cleaned = text.replace(",", "").replace(" ", "").strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def format_score(score: int | None) -> str:
    return "" if score is None else f"{score:,}"


def android_ocr_available() -> bool:
    if not is_android():
        return False
    try:
        from jnius import autoclass  # noqa: F401
    except Exception:
        return False
    return True


def ocr_image_android(path: str | Path) -> str:
    """Run ML Kit text recognition on one image file and return OCR text."""
    if not is_android():
        raise AndroidOCRUnavailable(
            "Android OCR is only available in the APK build. Use Paste OCR text "
            "or manual entry here."
        )

    image_path = Path(path)
    is_content_uri = str(path).startswith("content://")
    if not is_content_uri and not image_path.exists():
        raise AndroidOCRUnavailable(f"Screenshot not found: {image_path}")

    try:
        from jnius import autoclass
    except Exception as exc:  # pragma: no cover - Android-only path
        raise AndroidOCRUnavailable(
            "Android OCR bridge is unavailable. Use Paste OCR text or manual entry."
        ) from exc

    try:  # pragma: no cover - exercised on device, not in desktop tests
        BitmapFactory = autoclass("android.graphics.BitmapFactory")
        InputImage = autoclass("com.google.mlkit.vision.common.InputImage")
        TextRecognition = autoclass("com.google.mlkit.vision.text.TextRecognition")
        TextRecognizerOptions = autoclass(
            "com.google.mlkit.vision.text.latin.TextRecognizerOptions"
        )
        Tasks = autoclass("com.google.android.gms.tasks.Tasks")
        TimeUnit = autoclass("java.util.concurrent.TimeUnit")

        bitmap = None
        if is_content_uri:
            Uri = autoclass("android.net.Uri")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            image = InputImage.fromFilePath(
                PythonActivity.mActivity, Uri.parse(str(path))
            )
        else:
            bitmap = BitmapFactory.decodeFile(str(image_path))
            if bitmap is None:
                raise AndroidOCRUnavailable(
                    "Android could not open that screenshot. Try a PNG/JPG from "
                    "Pictures/Screenshots, or use Paste OCR text."
                )

            # Downscale very large images; full-size bitmaps can exhaust memory
            # in the recognizer on lower-RAM phones.
            max_side = 2048
            width, height = bitmap.getWidth(), bitmap.getHeight()
            if max(width, height) > max_side:
                scale = max_side / max(width, height)
                Bitmap = autoclass("android.graphics.Bitmap")
                scaled = Bitmap.createScaledBitmap(
                    bitmap, max(1, int(width * scale)), max(1, int(height * scale)), True
                )
                bitmap.recycle()
                bitmap = scaled

            image = InputImage.fromBitmap(bitmap, 0)
        recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
        try:
            task = recognizer.process(image)
            result = getattr(Tasks, "await")(task, 30, TimeUnit.SECONDS)
            text = result.getText()
            return str(text or "")
        finally:
            try:
                recognizer.close()
            except Exception:
                pass
            if bitmap is not None:
                try:
                    bitmap.recycle()
                except Exception:
                    pass
    except AndroidOCRUnavailable:
        raise
    except Exception as exc:  # pragma: no cover - Android-only path
        raise AndroidOCRUnavailable(
            "Android OCR failed for that screenshot. Use Paste OCR text or "
            f"manual entry. ({exc})"
        ) from exc
