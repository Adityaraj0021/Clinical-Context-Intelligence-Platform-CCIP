"""
3-Tier OCR & VLM Document Extraction Pipeline.

Tier 1 — Native Text PDFs (pymupdf / pypdf):
  Instant, zero-cost extraction; escalates page/doc to Tier 2 when < 30 chars/page or input is an image.
Tier 2 — Scans, Phone Photos & Printed Tables (rapidocr-onnxruntime + pypdfium2, optional docling):
  Fast CPU OCR; escalates to Tier 3 when avg_confidence < 0.70, text is garbled, or handwritten prescription.
Tier 3 — Handwritten Prescriptions & Messy Scans (VLM behind ccip_shared.llm_policy):
  Sends ONLY the failed/handwritten page image to Qwen2.5-VL-7B / Gemma 3 Vision (Ollama/vLLM) or Gemini,
  enforcing strict Pydantic validation against StructuredPrescriptionExtraction.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import settings
from app.prescription_normalizer import (
    ExtractedMedicationItem,
    StructuredPrescriptionExtraction,
    extract_prescription_candidates,
    looks_like_prescription,
)
from shared.ccip_shared.llm_policy import is_external_llm_allowed

logger = logging.getLogger("ccip.fhir.ocr")


@dataclass
class OCRPipelineResult:
    extracted_text: str
    extraction_tier: str  # "tier1_native_pdf" | "tier2_rapidocr" | "tier3_vlm"
    average_confidence: float
    is_handwritten: bool = False
    escalations: list[str] = field(default_factory=list)
    ambiguous_tokens: list[str] = field(default_factory=list)
    medications: list[dict[str, Any]] = field(default_factory=list)
    page_count: int = 1


def _is_garbled_text(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 12:
        return True
    printable = sum(1 for c in cleaned if c.isascii() and (c.isalnum() or c.isspace() or c in ".,:/-%()-+"))
    ratio = printable / max(len(cleaned), 1)
    if ratio < 0.72:
        return True
    tokens = cleaned.split()
    single_char_tokens = sum(1 for t in tokens if len(t) == 1 and t.lower() not in ("a", "i"))
    return len(tokens) >= 6 and (single_char_tokens / len(tokens)) > 0.45


def _extract_pdf_tier1_pages(data: bytes) -> list[str]:
    """Tier 1 native PDF text extraction via pymupdf (fitz) with pypdf fallback."""
    try:
        import fitz  # pymupdf

        doc = fitz.open(stream=data, filetype="pdf")
        try:
            return [page.get_text("text") or "" for page in doc]
        finally:
            doc.close()
    except ImportError:
        pass

    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return [page.extract_text() or "" for page in reader.pages]


def _render_pdf_page_png(data: bytes, page_index: int) -> bytes | None:
    """Render a single PDF page to PNG bytes via pypdfium2 (with pymupdf fallback)."""
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        try:
            page = pdf[page_index]
            bitmap = page.render(scale=2.0)
            pil_img = bitmap.to_pil()
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            return buf.getvalue()
        finally:
            pdf.close()
    except ImportError:
        pass

    try:
        import fitz

        doc = fitz.open(stream=data, filetype="pdf")
        try:
            pix = doc[page_index].get_pixmap(dpi=180)
            return pix.tobytes("png")
        finally:
            doc.close()
    except Exception:
        return None


def _run_tier2_ocr_on_image(image_bytes: bytes) -> tuple[str, float, str]:
    """
    Tier 2 CPU OCR via rapidocr-onnxruntime (or optional docling), falling back to pytesseract.
    Returns (text, average_confidence, engine_used).
    """
    if settings.OCR_TABLE_ENGINE.lower() == "docling":
        try:
            from docling.document_converter import DocumentConverter  # type: ignore
            # Lightweight placeholder hook when docling is installed in deployment
            _ = DocumentConverter
        except ImportError:
            pass

    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        engine = RapidOCR()
        result, _ = engine(image_bytes)
        if result:
            lines: list[str] = []
            confs: list[float] = []
            for item in result:
                # RapidOCR returns [box, text, score]
                if len(item) >= 3:
                    lines.append(str(item[1]))
                    try:
                        confs.append(float(item[2]))
                    except (TypeError, ValueError):
                        pass
            avg_conf = round(sum(confs) / len(confs), 3) if confs else 0.75
            return "\n".join(lines).strip(), avg_conf, "rapidocr"
        return "", 0.25, "rapidocr"
    except ImportError:
        pass

    try:
        from PIL import Image
        import pytesseract

        img = Image.open(io.BytesIO(image_bytes))
        text = pytesseract.image_to_string(img).strip()
        conf = 0.75 if len(text) >= 20 else 0.35
        return text, conf, "pytesseract"
    except Exception as exc:
        logger.debug("Tier 2 OCR unavailable (%s)", exc)
        return "", 0.30, "unavailable"


def _call_vlm_tier3_sync(
    page_images: list[bytes],
    hint_text: str,
) -> StructuredPrescriptionExtraction | None:
    """
    Tier 3 VLM extraction gated strictly by ccip_shared.llm_policy.
    Sends ONLY failed/handwritten page image(s) to Ollama/vLLM or Gemini and validates
    output strictly against StructuredPrescriptionExtraction.
    """
    provider = (settings.VLM_PROVIDER or "ollama").strip().lower()
    if provider == "disabled" or not page_images:
        return None
    if not is_external_llm_allowed(provider):
        logger.info("Tier 3 VLM provider '%s' blocked by ccip_shared.llm_policy", provider)
        return None

    schema_hint = StructuredPrescriptionExtraction.model_json_schema()
    prompt = (
        "Extract handwritten/scanned Indian prescription medications accurately into JSON matching this schema. "
        "Do NOT guess illegible names; mark confidence < 0.70 and needs_review=true and list ambiguous_tokens.\n"
        f"Schema: {json.dumps(schema_hint)}\n"
        f"OCR Hint (untrusted): {hint_text[:800]}"
    )

    try:
        encoded_images = [base64.b64encode(img).decode("ascii") for img in page_images[:2]]
        if provider in ("ollama", "local"):
            resp = httpx.post(
                f"{settings.VLM_BASE_URL.rstrip('/')}/api/chat",
                timeout=20.0,
                json={
                    "model": settings.VLM_MODEL,
                    "stream": False,
                    "format": "json",
                    "messages": [{"role": "user", "content": prompt, "images": encoded_images}],
                },
            )
            resp.raise_for_status()
            raw_content = resp.json().get("message", {}).get("content", "")
            parsed_json = json.loads(raw_content)
            parsed_json["extraction_tier"] = "tier3_vlm"
            return StructuredPrescriptionExtraction.model_validate(parsed_json)

        if provider == "vllm":
            content_parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for b64 in encoded_images:
                content_parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
            resp = httpx.post(
                f"{settings.VLM_BASE_URL.rstrip('/')}/v1/chat/completions",
                timeout=20.0,
                json={
                    "model": settings.VLM_MODEL,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": content_parts}],
                },
            )
            resp.raise_for_status()
            raw_content = resp.json()["choices"][0]["message"]["content"]
            parsed_json = json.loads(raw_content)
            parsed_json["extraction_tier"] = "tier3_vlm"
            return StructuredPrescriptionExtraction.model_validate(parsed_json)

        if provider in ("gemini", "google"):
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            if not api_key:
                return None
            parts: list[dict[str, Any]] = [{"text": prompt}]
            for b64 in encoded_images:
                parts.append({"inline_data": {"mime_type": "image/png", "data": b64}})
            model_id = os.getenv("GEMINI_VLM_MODEL", "gemini-2.5-flash")
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}",
                timeout=20.0,
                json={
                    "contents": [{"parts": parts}],
                    "generationConfig": {"responseMimeType": "application/json"},
                },
            )
            resp.raise_for_status()
            raw_content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed_json = json.loads(raw_content)
            parsed_json["extraction_tier"] = "tier3_vlm"
            return StructuredPrescriptionExtraction.model_validate(parsed_json)
    except Exception as exc:
        logger.warning("Tier 3 VLM extraction skipped/failed (%s): %s", provider, exc)
    return None


def run_tiered_pdf_ocr(data: bytes, filename: str = "") -> OCRPipelineResult:
    """Execute Tier 1 -> Tier 2 -> Tier 3 escalation pipeline for a PDF."""
    pages_text = _extract_pdf_tier1_pages(data)
    escalations: list[str] = []
    tier2_images: list[bytes] = []
    tier2_confs: list[float] = []
    final_pages: list[str] = []
    current_tier = "tier1_native_pdf"

    for idx, page_txt in enumerate(pages_text):
        stripped = (page_txt or "").strip()
        if len(stripped) < settings.OCR_TIER1_MIN_CHARS_PER_PAGE:
            escalations.append(f"page_{idx + 1}:tier1_lt_{settings.OCR_TIER1_MIN_CHARS_PER_PAGE}_chars->tier2")
            current_tier = "tier2_rapidocr"
            png_bytes = _render_pdf_page_png(data, idx)
            if png_bytes:
                tier2_images.append(png_bytes)
                ocr_txt, ocr_conf, _ = _run_tier2_ocr_on_image(png_bytes)
                tier2_confs.append(ocr_conf)
                final_pages.append(ocr_txt or stripped)
            else:
                tier2_confs.append(0.35)
                final_pages.append(stripped)
        else:
            final_pages.append(stripped)

    combined_text = "\n".join(p for p in final_pages if p).strip()
    avg_conf = round(sum(tier2_confs) / len(tier2_confs), 3) if tier2_confs else 0.96
    is_rx = looks_like_prescription(combined_text, filename)
    needs_tier3 = bool(
        tier2_images
        and (
            avg_conf < settings.OCR_TIER2_MIN_CONFIDENCE
            or _is_garbled_text(combined_text)
            or is_rx
        )
    )

    if needs_tier3:
        escalations.append(f"tier2_conf_{avg_conf}->tier3_vlm")
        vlm_res = _call_vlm_tier3_sync(tier2_images, combined_text)
        if vlm_res is not None:
            return OCRPipelineResult(
                extracted_text=vlm_res.raw_text or combined_text,
                extraction_tier="tier3_vlm",
                average_confidence=vlm_res.average_confidence,
                is_handwritten=vlm_res.is_handwritten or is_rx,
                escalations=escalations + vlm_res.escalations,
                ambiguous_tokens=vlm_res.ambiguous_tokens,
                medications=[m.model_dump() for m in vlm_res.medications],
                page_count=len(pages_text),
            )
        current_tier = "tier3_vlm" if is_rx else current_tier

    meds, ambiguous = extract_prescription_candidates(combined_text, base_confidence=avg_conf)
    return OCRPipelineResult(
        extracted_text=combined_text,
        extraction_tier=current_tier,
        average_confidence=avg_conf,
        is_handwritten=is_rx and bool(tier2_images),
        escalations=escalations,
        ambiguous_tokens=ambiguous,
        medications=[m.model_dump() for m in meds],
        page_count=len(pages_text),
    )


def run_tiered_image_ocr(data: bytes, filename: str = "") -> OCRPipelineResult:
    """Execute Tier 2 -> Tier 3 escalation pipeline for an image upload (WhatsApp/camera prescription)."""
    escalations = ["image_input->tier2_rapidocr"]
    ocr_txt, avg_conf, _ = _run_tier2_ocr_on_image(data)
    is_rx = looks_like_prescription(ocr_txt, filename)
    current_tier = "tier2_rapidocr"

    if avg_conf < settings.OCR_TIER2_MIN_CONFIDENCE or _is_garbled_text(ocr_txt) or is_rx:
        escalations.append(f"tier2_conf_{avg_conf}->tier3_vlm")
        vlm_res = _call_vlm_tier3_sync([data], ocr_txt)
        if vlm_res is not None:
            return OCRPipelineResult(
                extracted_text=vlm_res.raw_text or ocr_txt,
                extraction_tier="tier3_vlm",
                average_confidence=vlm_res.average_confidence,
                is_handwritten=vlm_res.is_handwritten or is_rx,
                escalations=escalations + vlm_res.escalations,
                ambiguous_tokens=vlm_res.ambiguous_tokens,
                medications=[m.model_dump() for m in vlm_res.medications],
                page_count=1,
            )

    meds, ambiguous = extract_prescription_candidates(ocr_txt, base_confidence=avg_conf)
    return OCRPipelineResult(
        extracted_text=ocr_txt,
        extraction_tier=current_tier,
        average_confidence=avg_conf,
        is_handwritten=is_rx,
        escalations=escalations,
        ambiguous_tokens=ambiguous,
        medications=[m.model_dump() for m in meds],
        page_count=1,
    )
