"""OCR service for extracting text from PDFs using DeepSeek-OCR-2."""
import os
from pathlib import Path
from typing import Optional, Iterator, Dict, Any
import tempfile
import sys
import time

import fitz  # PyMuPDF
import torch
from PIL import Image
from transformers import AutoModel, AutoTokenizer

# Global model and tokenizer (loaded once)
_model: Optional[AutoModel] = None
_tokenizer: Optional[AutoTokenizer] = None


def _load_model():
    """Load the OCR model (lazy loading, only once)."""
    global _model, _tokenizer
    
    if _model is not None and _tokenizer is not None:
        return _model, _tokenizer
    
    model_name = "deepseek-ai/DeepSeek-OCR-2"
    cuda_device = os.getenv("CUDA_VISIBLE_DEVICES", "0")
    os.environ["CUDA_VISIBLE_DEVICES"] = cuda_device
    
    _tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
    if _tokenizer.pad_token is None:
        _tokenizer.pad_token = _tokenizer.eos_token
    # Keep the original load commented for reference (was forcing float16 + immediate .cuda())
    # _model = AutoModel.from_pretrained(
    #     model_name,
    #     trust_remote_code=True,
    #     use_safetensors=True,
    #     attn_implementation="eager",
    #     # torch_dtype=torch.bfloat16,
    #     torch_dtype=torch.float16,
    # ).eval().cuda()

    # Safer load: load model on CPU first, then move to GPU only if available.
    # Avoid forcing torch_dtype here to prevent mixed-dtype ops (see masked_scatter dtype errors).
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    _model = AutoModel.from_pretrained(
        model_name,
        trust_remote_code=True,
        use_safetensors=True,
        attn_implementation="eager",
    ).eval().to(device)

    # NOTE: disabling automatic half-precision conversion because it can cause
    # mixed-dtype errors (e.g. masked_scatter_: Half vs Float). Keep the model
    # in float32 for correctness. If you need fp16 for memory, convert manually
    # at inference time and ensure all inputs are cast to the same dtype.
    # Example (not enabled):
    # if device.type == "cuda":
    #     try:
    #         _model.half()
    #     except Exception:
    #         pass
    
    # Disable cache to avoid issues
    _model.config.use_cache = False
    if hasattr(_model, "generation_config"):
        _model.generation_config.do_sample = False
        _model.generation_config.temperature = 0.0
        _model.generation_config.top_p = 1.0
        _model.generation_config.use_cache = False
        _model.generation_config.pad_token_id = _tokenizer.eos_token_id
    
    return _model, _tokenizer


def extract_text_any(obj) -> str:
    """
    DeepSeek infer() can return str / dict / list / custom objects.
    We recursively collect strings and return the longest non-empty one.
    """
    strings = []

    def rec(x):
        if x is None:
            return
        if isinstance(x, str):
            if x.strip():
                strings.append(x)
            return
        if isinstance(x, dict):
            for v in x.values():
                rec(v)
            return
        if isinstance(x, (list, tuple, set)):
            for v in x:
                rec(v)
            return

        # Some custom objects may have text-like attrs
        for attr in ("text", "result", "output", "generated_text", "prediction"):
            if hasattr(x, attr):
                try:
                    rec(getattr(x, attr))
                except Exception:
                    pass

        # Last resort: sometimes repr contains useful content
        try:
            s = str(x)
            if s.strip() and len(s) > 30:
                strings.append(s)
        except Exception:
            pass

    rec(obj)
    if not strings:
        return ""
    return max(strings, key=len).strip()


def read_latest_text_file(folder: Path) -> str:
    """
    If infer() saved something but returned empty, try reading newest text-ish file.
    """
    exts = ["*.md", "*.mmd", "*.txt", "*.json", "*.jsonl"]
    candidates = []
    for ext in exts:
        candidates.extend(folder.glob(ext))

    if not candidates:
        return ""

    latest = max(candidates, key=lambda p: p.stat().st_mtime)

    try:
        return latest.read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return ""


def iter_ocr_pages(pdf_path: str, filename_hint: Optional[str] = None) -> Iterator[Dict[str, Any]]:
    """
    Yield OCR results page-by-page using DeepSeek-OCR-2.

    This is designed for streaming responses (e.g., NDJSON / SSE) so that callers
    can start receiving output quickly and keep the HTTP connection alive.

    Yields dicts (NDJSON-friendly):
      - {"event": "meta", "pages": N, "dpi": dpi}
      - {"event": "page_start", "page": 1}
      - {"event": "page", "page": 1, "text": "..."}
      - {"event": "page_error", "page": 1, "error": "..."}   (non-fatal; continues)

    Notes:
      - Per-page errors are logged and emitted as "page_error" but do not stop processing.
      - Fatal errors can optionally trigger a process restart if RESTART_ON_ERROR=1.
    """
    pdf_file = Path(pdf_path)
    if not pdf_file.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    # Load model once (lazy)
    yield {"event": "loading_model"}
    model, tokenizer = _load_model()

    # Temp workspace for rendered images & DeepSeek outputs
    temp_dir = Path(tempfile.gettempdir()) / f"ocr_{os.getpid()}_{os.urandom(4).hex()}"
    temp_dir.mkdir(parents=True, exist_ok=True)

    doc = None
    try:
        try:
            doc = fitz.open(str(pdf_file))
            prompt = "<image>\nFree OCR."
            dpi = int(os.getenv("OCR_DPI", "250"))

            total_pages = len(doc)
            yield {"event": "meta", "pages": total_pages, "dpi": dpi}

            for i in range(total_pages):
                page_no = i + 1
                yield {"event": "page_start", "page": page_no}

                page = doc[i]

                # Render page to image
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                img_path = temp_dir / f"page_{i:04d}.png"
                Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(str(img_path))

                # Create per-page output directory (DeepSeek-OCR-2 writes artifacts here)
                page_raw_dir = temp_dir / f"page_{i:04d}"
                page_raw_dir.mkdir(parents=True, exist_ok=True)

                try:
                    res = model.infer(
                        tokenizer,
                        prompt=prompt,
                        image_file=str(img_path),
                        output_path=str(page_raw_dir),
                        base_size=1024,
                        image_size=768,
                        crop_mode=True,
                        save_results=True,
                        eval_mode=True,
                    )

                    page_text = extract_text_any(res)

                    # Fallback: if return is empty, try reading whatever got saved
                    if not page_text.strip():
                        page_text = read_latest_text_file(page_raw_dir)

                    yield {"event": "page", "page": page_no, "text": (page_text or "")}

                    # Clear GPU cache (best-effort)
                    try:
                        if torch.cuda.is_available():
                            torch.cuda.empty_cache()
                    except Exception:
                        pass

                except Exception as e:
                    # Non-fatal page error: emit, log, continue
                    err = str(e)
                    print(f"Warning: Failed to process page {page_no}: {err}")
                    yield {"event": "page_error", "page": page_no, "error": err}
                    continue

        except Exception as e:
            # Fatal error during OCR processing: optionally restart server
            print(f"Fatal error during OCR processing: {e}")
            if os.getenv("RESTART_ON_ERROR", "1") == "1":
                try:
                    print("Restarting server due to fatal OCR error...")
                    time.sleep(1)
                    python = sys.executable
                    os.execv(python, [python] + sys.argv)
                except Exception as re:
                    print(f"Failed to restart process programmatically: {re}")
                    os._exit(1)
            raise
    finally:
        try:
            if doc is not None:
                doc.close()
        except Exception:
            pass
        try:
            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass


def extract_text_with_ocr(pdf_path: str) -> str:
    """
    Extract plain text from PDF using DeepSeek-OCR-2.

    Returns:
        Extracted text as a single string (all pages combined).
    """
    parts = []
    for msg in iter_ocr_pages(pdf_path):
        if msg.get("event") == "page":
            text = (msg.get("text") or "").strip()
            if text:
                parts.append(text)

    combined = "\n\n".join(parts)
    if not combined.strip():
        raise RuntimeError("OCR extraction produced no text from any page")
    return combined
