# import os
# import fitz 
# from PIL import Image
# import torch
# from transformers import AutoModel, AutoTokenizer

# os.environ["CUDA_VISIBLE_DEVICES"] = "0"
# model_name = "deepseek-ai/DeepSeek-OCR-2"

# tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
# # model = AutoModel.from_pretrained(
# #     model_name,
# #     trust_remote_code=True,
# #     use_safetensors=True,
# #     _attn_implementation="flash_attention_2",
# # ).eval().cuda()

# # model = AutoModel.from_pretrained(
# #     model_name,
# #     trust_remote_code=True,
# #     use_safetensors=True,
# #     dtype=torch.float16,              # use dtype (not torch_dtype)
# #     attn_implementation="eager",      # IMPORTANT: not sdpa
# # ).eval().cuda()

# model = AutoModel.from_pretrained(
#     model_name,
#     trust_remote_code=True,
#     use_safetensors=True,
#     attn_implementation="eager",   # <--- important
#     torch_dtype=torch.bfloat16,    # or torch.float16 if bf16 fails
# ).eval().cuda()

# # model.config.use_cache = False
# model.config.use_cache = False
# if hasattr(model, "generation_config"):
#     model.generation_config.use_cache = False
# model.generation_config.use_cache = False



# # bfloat16 is ideal on Ampere/Hopper; if it errors, switch to float16.
# model = model.to(torch.bfloat16)

# # prompt = "<image>\n<|grounding|>Convert the document to markdown. "
# prompt = "<image>\nFree OCR."

# pdf_path = "./AKROLEN PP-GFM 25-15 - Supplier.pdf"
# out_dir = "./output"
# os.makedirs(out_dir, exist_ok=True)

# doc = fitz.open(pdf_path)
# for i in range(len(doc)):
#     print(f"Processing page {i+1}/{len(doc)}")
#     page = doc[i]
#     # pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)  # ~144 DPI
#     pix = page.get_pixmap(dpi=250, alpha=False)  # try 250 first
#     img_path = os.path.join(out_dir, f"page_{i:04d}.png")
#     Image.frombytes("RGB", [pix.width, pix.height], pix.samples).save(img_path)

#     # res = model.infer(
#     #     tokenizer,
#     #     prompt=prompt,
#     #     image_file=img_path,
#     #     output_path=out_dir,
#     #     base_size=768,
#     #     image_size=512,
#     #     crop_mode=False,
#     #     save_results=True,
#     # )

#     res = model.infer(
#     tokenizer,
#     prompt=prompt,
#     image_file=img_path,
#     output_path=out_dir,
#     base_size=1024,
#     image_size=768,
#     crop_mode=True,
#     save_results=True,
#     )

#     # Save unique output per page
#     with open(os.path.join(out_dir, f"page_{i:04d}.md"), "w", encoding="utf-8") as f:
#         f.write(res if isinstance(res, str) else str(res))

#     torch.cuda.empty_cache()


#     # res usually contains the text too; results are also saved when save_results=True



#! new code:
import os
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image
import torch
from transformers import AutoModel, AutoTokenizer

# -------------------
# Settings
# -------------------
os.environ["CUDA_VISIBLE_DEVICES"] = "0"
MODEL_NAME = "deepseek-ai/DeepSeek-OCR-2"

PDF_PATH = "./AKROLEN PP-GFM 25-15 - Supplier.pdf"

OUT_DIR = Path("./output")
IMG_DIR = OUT_DIR / "images"
PAGE_MD_DIR = OUT_DIR / "pages"
RAW_DIR = OUT_DIR / "raw"  # per-page deepseek output_path goes here
COMBINED_MD = OUT_DIR / "combined_result.md"

# Prompt options:
# PROMPT = "<image>\n<|grounding|>Convert the document to markdown."
PROMPT = "<image>\nFree OCR."
# PROMPT = (    "<image>\n"
#     "Free OCR.\n"
#     "Output ONLY plain text.\n"
#     "Do NOT use LaTeX/MathJax (no \\(\\), \\[\\], \\text{}, \\, \\degree).\n"
#     "Do NOT put values in math blocks; keep them inline.\n"
#     "Write ranges like: 0-3 h\n"
#     "Write temperatures like: 80 °C\n")

DPI = 250  # 200–300 usually good for OCR

# -------------------
# Helpers
# -------------------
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

        # Last resort: sometimes repr contains useful content, usually it doesn't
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

    # Best-effort read (json/jsonl will just be raw text; still better than empty)
    try:
        return latest.read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        return ""


# -------------------
# Load model
# -------------------
tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, trust_remote_code=True)
# Helps reduce warnings/odd masking behavior
if tokenizer.pad_token is None:
    tokenizer.pad_token = tokenizer.eos_token

model = AutoModel.from_pretrained(
    MODEL_NAME,
    trust_remote_code=True,
    use_safetensors=True,
    attn_implementation="eager",     # avoids sdpa errors for this architecture
    torch_dtype=torch.bfloat16,      # switch to torch.float16 if bf16 is problematic
).eval().cuda()

# Disable cache to avoid DynamicCache-related breakage you hit earlier
model.config.use_cache = False
if hasattr(model, "generation_config"):
    model.generation_config.do_sample = False    #!added later 
    model.generation_config.temperature = 0.0    #!added later 
    model.generation_config.top_p = 1.0          #!added later
    model.generation_config.use_cache = False
    model.generation_config.pad_token_id = tokenizer.eos_token_id

# -------------------
# Prepare output dirs
# -------------------
OUT_DIR.mkdir(parents=True, exist_ok=True)
IMG_DIR.mkdir(parents=True, exist_ok=True)
PAGE_MD_DIR.mkdir(parents=True, exist_ok=True)
RAW_DIR.mkdir(parents=True, exist_ok=True)

# Start fresh combined file
COMBINED_MD.write_text(
    f"# OCR Output\n\nSource: `{Path(PDF_PATH).name}`\n",
    encoding="utf-8"
)

# -------------------
# Process PDF
# -------------------
doc = fitz.open(PDF_PATH)

for i in range(len(doc)):
    page_num = i + 1
    print(f"Processing page {page_num}/{len(doc)}")

    # Render to image
    page = doc[i]
    pix = page.get_pixmap(dpi=DPI, alpha=False)
    img_path = IMG_DIR / f"page_{i:04d}.png"
    Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(img_path)

    # Each page gets its own output_path to avoid overwrites
    page_raw_dir = RAW_DIR / f"page_{i:04d}"
    page_raw_dir.mkdir(parents=True, exist_ok=True)

    # ---- KEY FIX: eval_mode=True so infer() returns output ----
    res = model.infer(
        tokenizer,
        prompt=PROMPT,
        image_file=str(img_path),
        output_path=str(page_raw_dir),
        base_size=1024,
        image_size=768,
        crop_mode=True,
        save_results=True,    # ok now because output_path is per-page
        eval_mode=True,       # <-- without this you can get empty return
    )

    page_text = extract_text_any(res)

    # Fallback: if return is empty, try reading whatever got saved
    if not page_text.strip():
        page_text = read_latest_text_file(page_raw_dir)

    # If still empty, write a visible marker so you can detect failures per page
    if not page_text.strip():
        page_text = f"[EMPTY OUTPUT] Page {page_num} produced no text. Check {page_raw_dir}"

    # Write per-page md
    page_md_path = PAGE_MD_DIR / f"page_{i:04d}.md"
    page_md_path.write_text(page_text + "\n", encoding="utf-8")

    # Append to combined
    with COMBINED_MD.open("a", encoding="utf-8") as f:
        f.write(f"\n\n---\n\n## Page {page_num}\n\n")
        f.write(page_text + "\n")

    torch.cuda.empty_cache()

print("\nDone.")
print("Per-page MD:", PAGE_MD_DIR)
print("Combined MD:", COMBINED_MD)
print("Raw per-page outputs:", RAW_DIR)
