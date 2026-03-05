# DeepSeek-OCR-2 Integration

This repository contains an integration of DeepSeek-OCR-2 for PDF and image OCR processing, along with additional utilities for processing extracted text.

## 📋 Table of Contents

- [Overview](#overview)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Project Structure](#project-structure)
- [Usage](#usage)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [License](#license)

## 🎯 Overview

This project provides:
- **PDF OCR Processing**: Extract text from PDF documents using DeepSeek-OCR-2
- **Image OCR Processing**: Process individual images for text extraction
- **Text Processing**: Additional utilities for processing extracted OCR text (e.g., `processR1.py` for structured data extraction)

The main script (`ocr_pdf_hf.py`) processes PDF files page by page, extracts text using the DeepSeek-OCR-2 model, and saves results in markdown format.

## 🔧 Prerequisites

### System Requirements
- **OS**: Linux, Windows, or macOS
- **Python**: 3.8 or higher (3.12.9 recommended as per original setup)
- **CUDA**: CUDA 11.8+ (for GPU acceleration)
- **GPU**: NVIDIA GPU with sufficient VRAM (recommended: 8GB+ for model inference)

### Software Requirements
- Git
- Conda or Miniconda (recommended) or Python virtual environment
- CUDA Toolkit 11.8+ (if using GPU)

## 📦 Installation

### Step 1: Clone the Repository

```bash
git clone <your-repository-url>
cd material_ai_deepseek_integration/DeepSeek-OCR-2
```

### Step 2: Set Up Python Environment

#### Option A: Using Conda (Recommended)

```bash
# Create conda environment
conda create -n deepseek-ocr2 python=3.12.9 -y
conda activate deepseek-ocr2
```

#### Option B: Using Python venv

```bash
# Create virtual environment
python -m venv venv

# Activate virtual environment
# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate
```

### Step 3: Install PyTorch with CUDA Support

```bash
# Install PyTorch with CUDA 11.8 support
pip install torch==2.6.0 torchvision==0.21.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu118
```

**Note**: If you don't have CUDA or want CPU-only version, install PyTorch from the official website with appropriate settings.

### Step 4: Install Core Dependencies

```bash
# Install all required packages
pip install -r requirements.txt
```

### Step 5: Install Flash Attention (Optional but Recommended)

Flash Attention improves performance and memory efficiency:

```bash
pip install flash-attn==2.7.3 --no-build-isolation
```

**Note**: If installation fails, you can skip this step. The model will use eager attention instead.

### Step 6: Install vLLM (Optional - Only if using vLLM inference)

If you plan to use vLLM for faster inference:

1. Download the vLLM wheel file from [vLLM releases](https://github.com/vllm-project/vllm/releases/tag/v0.8.5)
2. Install it:
```bash
pip install vllm-0.8.5+cu118-cp38-abi3-manylinux1_x86_64.whl
```

**Note**: vLLM is optional. The main script (`ocr_pdf_hf.py`) uses Transformers library, which doesn't require vLLM.

### Step 7: Verify Installation

```bash
python -c "import torch; print(f'PyTorch version: {torch.__version__}'); print(f'CUDA available: {torch.cuda.is_available()}')"
```

Expected output:
```
PyTorch version: 2.6.0
CUDA available: True
```

## 📁 Project Structure

```
DeepSeek-OCR-2/
├── ocr_pdf_hf.py              # Main PDF OCR processing script
├── processR1.py               # Text processing utilities (Ollama integration)
├── requirements.txt           # Python dependencies
├── README.md                  # This file
├── .gitignore                 # Git ignore rules
├── assets/                    # Assets (logos, images)
├── output/                    # Output directory (generated)
│   ├── images/               # Extracted page images
│   ├── pages/                # Per-page markdown files
│   ├── raw/                  # Raw model outputs
│   └── combined_result.md    # Combined OCR result
└── DeepSeek-OCR2-master/     # Original DeepSeek-OCR-2 codebase
    ├── DeepSeek-OCR2-hf/     # HuggingFace Transformers inference
    └── DeepSeek-OCR2-vllm/   # vLLM inference (optional)
```

## 🚀 Usage

### Basic PDF OCR Processing

1. **Place your PDF file** in the project directory or update the path in the script.

2. **Configure the script** (optional):
   - Open `ocr_pdf_hf.py`
   - Modify `PDF_PATH` to point to your PDF file
   - Adjust `OUT_DIR` if you want a different output directory
   - Modify `PROMPT` to change OCR behavior:
     - `"<image>\nFree OCR."` - Simple text extraction
     - `"<image>\n<|grounding|>Convert the document to markdown."` - Structured markdown output

3. **Run the script**:
```bash
python ocr_pdf_hf.py
```

4. **Check results**:
   - Individual page markdown files: `output/pages/page_XXXX.md`
   - Combined result: `output/combined_result.md`
   - Extracted images: `output/images/page_XXXX.png`

### Using Transformers Inference (HuggingFace)

The main script (`ocr_pdf_hf.py`) uses Transformers. To use the example script:

```bash
cd DeepSeek-OCR2-master/DeepSeek-OCR2-hf
python run_dpsk_ocr2.py
```

**Note**: Update the image path and output path in the script before running.

### Using vLLM Inference (Optional - Faster)

For faster inference with vLLM:

1. Configure settings in `DeepSeek-OCR2-master/DeepSeek-OCR2-vllm/config.py`
2. Run the appropriate script:
```bash
cd DeepSeek-OCR2-master/DeepSeek-OCR2-vllm

# For single image processing
python run_dpsk_ocr2_image.py

# For PDF processing
python run_dpsk_ocr2_pdf.py

# For batch evaluation
python run_dpsk_ocr2_eval_batch.py
```

### Text Processing with Ollama (processR1.py)

The `processR1.py` script processes OCR text using Ollama. To use it:

1. **Install and run Ollama**:
   - Download from [ollama.ai](https://ollama.ai)
   - Pull the model: `ollama pull deepseek-r1:7b`

2. **Run the script**:
```bash
python processR1.py
```

**Note**: Make sure Ollama is running on `localhost:11434` before running the script.

## ⚙️ Configuration

### Environment Variables

You can set the following environment variables:

- `CUDA_VISIBLE_DEVICES`: Specify which GPU to use (e.g., `"0"` for first GPU)
```bash
export CUDA_VISIBLE_DEVICES=0  # Linux/macOS
set CUDA_VISIBLE_DEVICES=0     # Windows
```

### Script Configuration (ocr_pdf_hf.py)

Key settings in `ocr_pdf_hf.py`:

```python
# Model settings
MODEL_NAME = "deepseek-ai/DeepSeek-OCR-2"
os.environ["CUDA_VISIBLE_DEVICES"] = "0"

# Input/Output paths
PDF_PATH = "./your_document.pdf"
OUT_DIR = Path("./output")

# OCR settings
PROMPT = "<image>\nFree OCR."  # or "<image>\n<|grounding|>Convert the document to markdown."
DPI = 250  # Resolution for PDF to image conversion (200-300 recommended)

# Model inference settings
base_size = 1024
image_size = 768
crop_mode = True
```

## 🔍 Troubleshooting

### Common Issues

#### 1. CUDA Out of Memory
**Error**: `RuntimeError: CUDA out of memory`

**Solutions**:
- Reduce `image_size` or `base_size` in the script
- Process fewer pages at a time
- Use a GPU with more VRAM
- Enable CPU fallback (not recommended for performance)

#### 2. Model Download Issues
**Error**: Connection errors when downloading model

**Solutions**:
- Check internet connection
- Use HuggingFace CLI to login: `huggingface-cli login`
- Set `HF_HOME` environment variable for custom cache location

#### 3. Flash Attention Installation Fails
**Error**: `flash-attn` installation errors

**Solutions**:
- Skip flash-attn installation (model will use eager attention)
- Ensure CUDA toolkit is properly installed
- Try installing from source: `pip install flash-attn --no-build-isolation --no-cache-dir`

#### 4. Import Errors
**Error**: `ModuleNotFoundError`

**Solutions**:
- Ensure virtual environment is activated
- Reinstall requirements: `pip install -r requirements.txt --upgrade`
- Check Python version compatibility (3.8+)

#### 5. Empty Output
**Error**: Empty or no text extracted

**Solutions**:
- Check that `eval_mode=True` is set in `model.infer()` call
- Verify PDF is not corrupted
- Try different DPI settings (200-300)
- Check output directory permissions

### Getting Help

- Check the [original DeepSeek-OCR-2 repository](https://github.com/deepseek-ai/DeepSeek-OCR-2)
- Review [HuggingFace model page](https://huggingface.co/deepseek-ai/DeepSeek-OCR-2)
- Open an issue in the repository

## 📝 Notes

- **First Run**: The model will be downloaded from HuggingFace on first use (~several GB). Ensure sufficient disk space.
- **GPU Memory**: The model requires significant GPU memory. 8GB+ VRAM recommended.
- **Processing Time**: Processing time depends on PDF size, GPU, and settings. Typical: 10-30 seconds per page.
- **Output Format**: Results are saved in Markdown format for easy viewing and further processing.

## 📄 License

Please refer to the `LICENSE.txt` file for license information. This project integrates DeepSeek-OCR-2, which has its own license terms.

## 🙏 Acknowledgments

- [DeepSeek-OCR-2](https://github.com/deepseek-ai/DeepSeek-OCR-2) - Original OCR model
- [HuggingFace](https://huggingface.co/) - Model hosting and Transformers library
- [PyMuPDF](https://github.com/pymupdf/PyMuPDF) - PDF processing

---

**Last Updated**: January 2026
