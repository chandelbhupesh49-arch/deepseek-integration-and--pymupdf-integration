"""FastAPI server for PDF extraction and OCR processing."""
import os
import json
import tempfile
from pathlib import Path
from typing import Dict, Any, Optional
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, HttpUrl
from ocr_service import extract_text_with_ocr, iter_ocr_pages
from r1_service import fill_json_with_r1
from template_loader import load_template_from_sample, get_default_template
from fastapi.concurrency import run_in_threadpool
from starlette.concurrency import iterate_in_threadpool
from ul_service import iter_ul_pages
from urllib.parse import urlparse, unquote

# Load environment variables from .env file
load_dotenv()

app = FastAPI(
    title="PDF OCR Extraction API",
    description="Extract text from PDFs using DeepSeek-OCR-2",
    version="1.0.0",
)


class ExtractRequest(BaseModel):
    """Request model for PDF extraction."""
    pdf_filename: Optional[str] = None 
    pdf_url: HttpUrl


class ExtractResponse(BaseModel):
    """Response model for extraction result."""
    success: bool
    # data: Dict[str, Any]
    data: str
    message: str = ""


@app.get("/")
async def root():
    """Health check endpoint."""
    return {"status": "ok", "service": "PDF OCR Extraction API"}


@app.get("/health")
async def health():
    """Detailed health check."""
    return {
        "status": "healthy",
        "ocr_model_loaded": True,  # Model is loaded lazily
    }


@app.post("/extract", response_model=ExtractResponse)
async def extract(request: ExtractRequest) -> ExtractResponse:
    """
    Extract text from PDF and fill JSON template.
    
    Flow:
    1. Download PDF from URL
    2. Run DeepSeek-OCR-2 to extract plain text
    3. Load JSON template from .sample
    4. Call DeepSeek R1 API to fill template
    5. Return filled JSON
    """
    pdf_url = str(request.pdf_url)
    temp_pdf_path = None
    
    try:
        # Step 1: Download PDF from URL
        print(f"Downloading PDF from: {pdf_url}")
        temp_pdf_path = await _download_pdf(pdf_url)
        print(f"PDF downloaded to: {temp_pdf_path}")
        
        # Step 2: Extract text using OCR
        print("Running OCR extraction...")
        extracted_text = await run_in_threadpool(extract_text_with_ocr, temp_pdf_path)
        print(f"OCR extraction completed. Text length: {len(extracted_text)} characters")
        
        if not extracted_text.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="OCR extraction produced no text"
            )
        
        # # Step 3: Load JSON template
        # print("Loading JSON template...")
        # try:
        #     template = load_template_from_sample(".sample")
        # except (FileNotFoundError, ValueError) as e:
        #     print(f"Warning: Could not load .sample file: {e}. Using default template.")
        #     template = get_default_template()
        
        # # Step 4: Fill template using R1 API
        # print("Calling DeepSeek R1 API...")
        # filled_json = fill_json_with_r1(extracted_text, template)
        # print("R1 API call completed successfully")
        
        # Step 5: Return filled JSON
        return ExtractResponse(
            success=True,
            data=extracted_text,
            message="Extraction completed successfully"
        )
        
    except FileNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File not found: {str(e)}"
        )
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"HTTP error during PDF download or R1 API call: {str(e)}"
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid data or configuration: {str(e)}"
        )
    except RuntimeError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OCR processing error: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unexpected error: {str(e)}"
        )
    finally:
        # Cleanup temporary PDF file
        if temp_pdf_path and Path(temp_pdf_path).exists():
            try:
                Path(temp_pdf_path).unlink()
                print(f"Cleaned up temporary file: {temp_pdf_path}")
            except Exception as e:
                print(f"Warning: Failed to cleanup temp file: {e}")


# @app.post("/extract/ul/stream")
# async def extract_ul_stream(request: ExtractRequest):
#     pdf_url = str(request.pdf_url)

#     filename_hint = request.pdf_filename
#     if not filename_hint:
#         filename_hint = unquote(Path(urlparse(pdf_url).path).name)

#     async def gen():
#         temp_pdf_path = None
#         try:
#             yield json.dumps({"event": "start", "pdf_url": pdf_url, "mode": "ul_single_material_column"}) + "\n"

#             temp_pdf_path = await _download_pdf(pdf_url)
#             yield json.dumps({"event": "downloaded", "pdf_filename": filename_hint}) + "\n"

#             async for msg in iterate_in_threadpool(iter_ul_pages(temp_pdf_path, filename_hint=filename_hint)):
#                 yield json.dumps(msg, ensure_ascii=False) + "\n"

#             yield json.dumps({"event": "done"}) + "\n"
#         except Exception as e:
#             yield json.dumps({"event": "error", "error": str(e)}) + "\n"
#         finally:
#             if temp_pdf_path and Path(temp_pdf_path).exists():
#                 try:
#                     Path(temp_pdf_path).unlink()
#                 except Exception:
#                     pass

#     headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
#     return StreamingResponse(gen(), media_type="application/x-ndjson", headers=headers)


@app.post("/extract/ul/stream")
async def extract_ul_stream(request: ExtractRequest):
    """
    UL Prospector mode: parse the PDF text with coordinates and DROP the Generic column.
    Streams NDJSON page-by-page (same shape as /extract/stream).
    """
    pdf_url = str(request.pdf_url)

    filename_hint = request.pdf_filename
    if not filename_hint:
        filename_hint = unquote(Path(urlparse(pdf_url).path).name)

    async def gen():
        temp_pdf_path = None
        try:
            yield json.dumps({"event": "start", "pdf_url": pdf_url, "mode": "ul_product_only"}) + "\n"

            temp_pdf_path = await _download_pdf(pdf_url)
            yield json.dumps({"event": "downloaded"}) + "\n"

            async for msg in iterate_in_threadpool(iter_ul_pages(temp_pdf_path ,filename_hint=request.pdf_filename)):
                yield json.dumps(msg, ensure_ascii=False) + "\n"

            yield json.dumps({"event": "done"}) + "\n"
        except Exception as e:
            yield json.dumps({"event": "error", "error": str(e)}) + "\n"
        finally:
            if temp_pdf_path and Path(temp_pdf_path).exists():
                try:
                    Path(temp_pdf_path).unlink()
                except Exception:
                    pass

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(gen(), media_type="application/x-ndjson", headers=headers)


@app.post("/extract/stream")
async def extract_stream(request: ExtractRequest):
    """
    Stream OCR extraction page-by-page as NDJSON (newline-delimited JSON).

    This avoids long "time to first byte" waits on large PDFs, which can trigger
    upstream/proxy/client header timeouts. Clients should read the response as a
    stream and concatenate `event == "page"` texts in order.
    """
    pdf_url = str(request.pdf_url)

    async def gen():
        temp_pdf_path = None
        try:
            # Emit something immediately so clients/proxies see activity right away.
            yield json.dumps({"event": "start", "pdf_url": pdf_url}) + "\n"

            # Download PDF from URL
            temp_pdf_path = await _download_pdf(pdf_url)
            yield json.dumps({"event": "downloaded"}) + "\n"

            # OCR per page (runs in a threadpool; yields dicts from iter_ocr_pages)
            async for msg in iterate_in_threadpool(iter_ocr_pages(temp_pdf_path)):
                yield json.dumps(msg, ensure_ascii=False) + "\n"

            yield json.dumps({"event": "done"}) + "\n"
        except Exception as e:
            # Once streaming has begun, surface errors as an event.
            yield json.dumps({"event": "error", "error": str(e)}) + "\n"
        finally:
            if temp_pdf_path and Path(temp_pdf_path).exists():
                try:
                    Path(temp_pdf_path).unlink()
                except Exception:
                    pass

    headers = {
        "Cache-Control": "no-cache",
        # If behind nginx, disable response buffering so chunks flush as we yield.
        "X-Accel-Buffering": "no",
    }
    return StreamingResponse(gen(), media_type="application/x-ndjson", headers=headers)

async def _download_pdf(url: str, timeout: float = 60.0) -> str:
    """
    Download PDF from URL to temporary file.
    
    Args:
        url: URL to download from
        timeout: Request timeout in seconds
        
    Returns:
        Path to downloaded temporary file
        
    Raises:
        httpx.HTTPError: If download fails
        ValueError: If downloaded file is not a valid PDF
    """
    # Create temporary file
    temp_dir = Path(tempfile.gettempdir())
    temp_file = temp_dir / f"pdf_{os.getpid()}_{os.urandom(8).hex()}.pdf"
    
    # Download with retries
    max_retries = int(os.getenv("PDF_DOWNLOAD_MAX_RETRIES", "3"))
    last_exception = None
    
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        follow_redirects=True,
    ) as client:
        for attempt in range(max_retries):
            try:
                response = await client.get(url)
                response.raise_for_status()
                
                # Validate content type (optional, some servers don't set it correctly)
                content_type = response.headers.get("content-type", "").lower()
                if content_type and "pdf" not in content_type and content_type != "application/octet-stream":
                    print(f"Warning: Unexpected content type: {content_type}")
                
                # Save to file
                temp_file.write_bytes(response.content)
                
                # Basic validation: check PDF magic bytes
                if temp_file.read_bytes()[:4] != b"%PDF":
                    raise ValueError("Downloaded file does not appear to be a valid PDF")
                
                return str(temp_file)
                
            except (httpx.HTTPError, httpx.TimeoutException) as e:
                last_exception = e
                if attempt < max_retries - 1:
                    import asyncio
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff
                else:
                    raise
    
    if last_exception:
        raise last_exception
    raise httpx.HTTPError("PDF download failed after retries")


if __name__ == "__main__":
    import uvicorn
    
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "3002"))
    
    uvicorn.run(app, host=host, port=port)

