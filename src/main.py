import os
import json
from pathlib import Path
from pdf_converter import convert_pdf_to_png
from ocr_engine import run_ocr_on_images
from llm_formatter import format_with_llm

BASE_DIR = Path(__file__).resolve().parent.parent
IMAGE_DIR = BASE_DIR / "paddle_images"
OUTPUT_DIR = BASE_DIR / "output"
INPUT_DIR  = BASE_DIR / "input"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def process_pdf(pdf_path):
    pdf_path = Path(pdf_path)
    doc_image_dir = IMAGE_DIR / pdf_path.stem
    doc_image_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*50}")
    print(f"Processing: {pdf_path.name}")

    print("  [1/3] Converting PDF to PNG...")
    convert_pdf_to_png(pdf_path, doc_image_dir)

    print("  [2/3] Running OCR (spatial row reconstruction)...")
    flat_lines, structured_rows = run_ocr_on_images(doc_image_dir, OUTPUT_DIR)

    print("  [3/3] Sending to LLM for structuring...")
    structured = format_with_llm(flat_lines, structured_rows)

    output_file = OUTPUT_DIR / f"{pdf_path.stem}_structured.json"
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(structured, f, indent=4)

    print(f"  Done → {output_file}")
    return structured


def main():
    pdf_files = sorted(INPUT_DIR.glob("*.pdf"))

    if not pdf_files:
        print("No PDF files found in input/ folder")
        return

    print(f"Found {len(pdf_files)} PDF(s): {[p.name for p in pdf_files]}")

    for pdf_path in pdf_files:
        try:
            process_pdf(pdf_path)
        except Exception as e:
            print(f"  ERROR processing {pdf_path.name}: {e}")
            import traceback
            traceback.print_exc()

    print("\nAll done.")


if __name__ == "__main__":
    main()