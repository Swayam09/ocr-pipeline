import os
import time
import zipfile
import re
from pathlib import Path
from sarvamai import SarvamAI

TIMEOUT_SECONDS = 900
POLL_INTERVAL   = 10


def _clean_markdown(text):
    # Remove base64 image data
    text = re.sub(r'data:[a-zA-Z]+/[a-zA-Z]+;base64,[A-Za-z0-9+/=]+', '', text)
    # Remove markdown image tags
    text = re.sub(r'!\[.*?\]\(.*?\)', '', text)
    # Remove HTML img tags
    text = re.sub(r'<img[^>]*>', '', text)
    # Remove Sarvam's auto-generated italic image descriptions
    text = re.sub(r'\*[^*]{20,}\*', '', text)
    # Collapse extra blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text


def _markdown_to_rows(markdown_text):
    flat_lines = []
    structured_rows = []

    markdown_text = _clean_markdown(markdown_text)

    for line in markdown_text.splitlines():
        line = line.strip()
        if not line:
            continue

        flat_lines.append(line)

        if line.startswith("|") and line.endswith("|"):
            inner = line.replace("|", "").replace("-", "").replace(":", "").replace(" ", "")
            if not inner:
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            structured_rows.append("\t".join(cells))
        else:
            structured_rows.append(line)

    return flat_lines, structured_rows


def run_ocr_on_images(image_dir, output_dir, y_tolerance=12):
    """
    Drop-in replacement for the PaddleOCR version.
    image_dir is ignored — we use the PDF path instead.
    The PDF path is inferred from image_dir (paddle_images/<stem>).
    """
    image_dir  = Path(image_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Infer the PDF path from the image directory name
    pdf_stem = image_dir.name
    pdf_path = image_dir.parent.parent / "input" / f"{pdf_stem}.pdf"

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found at expected path: {pdf_path}")

    api_key = os.environ.get("SARVAM_API_KEY")
    if not api_key:
        raise EnvironmentError("SARVAM_API_KEY environment variable not set.")

    client = SarvamAI(api_subscription_key=api_key)

    print(f"        Submitting to Sarvam Vision: {pdf_path.name}")

    job = client.document_intelligence.create_job(language="en-IN", output_format="md")
    print(f"        Job created: {job.job_id}")

    job.upload_file(str(pdf_path))
    print(f"        File uploaded")

    job.start()
    print(f"        Processing started...")

    elapsed = 0
    raw_state = ""
    while elapsed < TIMEOUT_SECONDS:
        status    = job.get_status()
        raw_state = status.job_state or ""
        state     = raw_state.strip().upper()

        print(f"        [{elapsed:>3}s] {raw_state}", flush=True)

        if state == "COMPLETED":
            print(f"        Job complete ✓ — downloading output...")
            break
        if state in ("FAILED", "CANCELLED", "ERROR"):
            raise RuntimeError(f"Sarvam job ended with state: {raw_state}")

        time.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL
    else:
        raise TimeoutError(f"Job did not complete within {TIMEOUT_SECONDS}s. Last state: {raw_state}")

    zip_path = output_dir / f"{pdf_stem}_sarvam_output.zip"
    job.download_output(str(zip_path))

    all_markdown = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for name in sorted(zf.namelist()):
            if name.endswith(".md"):
                content = zf.read(name).decode("utf-8", errors="replace")
                all_markdown.append(content)

    full_markdown = "\n\n".join(all_markdown)

    md_file = output_dir / f"{pdf_stem}_raw.md"
    md_file.write_text(full_markdown, encoding="utf-8")
    print(f"        Raw markdown → {md_file.name}")

    flat_lines, structured_rows = _markdown_to_rows(full_markdown)

    rows_file = output_dir / f"{pdf_stem}_rows.txt"
    rows_file.write_text("\n".join(structured_rows), encoding="utf-8")

    print(f"        Structured rows: {len(structured_rows)}")
    print(f"        Flat lines: {len(flat_lines)}")

    return flat_lines, structured_rows