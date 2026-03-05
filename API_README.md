# FastAPI PDF OCR Extraction Server

This FastAPI server provides an endpoint to extract text from PDFs using DeepSeek-OCR-2 and fill JSON templates using DeepSeek R1 API.

## Quick Start

### 1. Install Dependencies

```bash
cd DeepSeek-OCR-2
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `env.example` to `.env` and fill in your API keys:

```bash
cp env.example .env
# Edit .env and set DEEPSEEK_R1_API_KEY
```

Required environment variables:
- `DEEPSEEK_R1_API_KEY`: Your DeepSeek R1 API key

### 3. Run the Server

```bash
python api_server.py
```

Or using uvicorn directly:

```bash
uvicorn api_server:app --host 0.0.0.0 --port 8000
```

### 4. Test the API

```bash
curl -X POST "http://localhost:8000/extract" \
  -H "Content-Type: application/json" \
  -d '{"pdf_url": "https://example.com/document.pdf"}'
```

## API Endpoints

### POST `/extract`

Extract text from PDF and fill JSON template.

**Request Body:**
```json
{
  "pdf_url": "https://example.com/document.pdf"
}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "source": "...",
    "general": { ... },
    "mechanical": { ... },
    ...
  },
  "message": "Extraction completed successfully"
}
```

## Environment Variables

See `env.example` for all available configuration options.

Key variables:
- `DEEPSEEK_R1_API_KEY`: DeepSeek R1 API key (required)
- `DEEPSEEK_R1_API_URL`: API endpoint URL (default: https://api.deepseek.com/v1/chat/completions)
- `CUDA_VISIBLE_DEVICES`: GPU device ID (default: 0)
- `API_HOST`: Server host (default: 0.0.0.0)
- `API_PORT`: Server port (default: 8000)

## Architecture

The server consists of:

1. **api_server.py**: FastAPI server with `/extract` endpoint
2. **ocr_service.py**: OCR text extraction using DeepSeek-OCR-2
3. **r1_service.py**: DeepSeek R1 API integration for JSON filling
4. **template_loader.py**: Loads JSON template from `.sample` file

## Error Handling

The API handles:
- PDF download failures (with retries)
- OCR processing errors
- R1 API failures (with retries and timeouts)
- Invalid JSON responses
- Template structure validation

All errors return appropriate HTTP status codes with descriptive messages.

