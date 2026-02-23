from paddleocr import PaddleOCR
from pathlib import Path
import json

ocr = PaddleOCR(lang="en", use_angle_cls=False, use_gpu=False)


def get_center(bbox):
    """Get center x, y of a bounding box."""
    xs = [p[0] for p in bbox]
    ys = [p[1] for p in bbox]
    return sum(xs) / 4, sum(ys) / 4


def group_into_rows(words, y_tolerance=12):
    """
    Group OCR word detections into rows based on Y coordinate proximity.
    Returns list of rows, each row is a list of (x, text) tuples sorted left-to-right.
    """
    if not words:
        return []

    # Sort all words by Y center
    words_sorted = sorted(words, key=lambda w: w[1])  # w = (x, y, text)

    rows = []
    current_row = [words_sorted[0]]

    for word in words_sorted[1:]:
        # If this word's Y is close to the current row's average Y, add to row
        avg_y = sum(w[1] for w in current_row) / len(current_row)
        if abs(word[1] - avg_y) <= y_tolerance:
            current_row.append(word)
        else:
            rows.append(current_row)
            current_row = [word]

    if current_row:
        rows.append(current_row)

    # Sort each row left-to-right by X
    rows = [sorted(row, key=lambda w: w[0]) for row in rows]

    return rows


def run_ocr_on_images(image_dir, output_dir, y_tolerance=12):
    """
    Run OCR and return both:
    1. flat_lines: simple list of text strings (for LLM)
    2. structured_rows: spatially reconstructed rows (for table parsing)
    """
    image_dir = Path(image_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    images = sorted(image_dir.glob("*.png"))

    all_flat_lines = []
    all_structured_rows = []  # list of row strings with tab separation

    for img_path in images:
        result = ocr.ocr(str(img_path), cls=False)

        if not result or not result[0]:
            continue

        # Collect all words with their center coordinates
        words = []
        for line in result[0]:
            bbox, (text, score) = line
            text = (text or "").strip()
            if not text:
                continue
            cx, cy = get_center(bbox)
            words.append((cx, cy, text))

        # Group into spatial rows
        rows = group_into_rows(words, y_tolerance=y_tolerance)

        page_structured = []
        for row in rows:
            # Join words in the row with tab (preserves column separation)
            row_text = "\t".join(w[2] for w in row)
            page_structured.append(row_text)

            # Also add individual words to flat list
            for _, _, text in row:
                all_flat_lines.append(text)

        all_structured_rows.extend(page_structured)

        # Save structured rows to file
        out_file = output_dir / f"{img_path.stem}_rows.txt"
        out_file.write_text("\n".join(page_structured) + "\n", encoding="utf-8")

    # Save combined structured output
    combined_file = output_dir / "combined_rows.txt"
    combined_file.write_text("\n".join(all_structured_rows) + "\n", encoding="utf-8")

    print(f"        Structured rows: {len(all_structured_rows)}")
    print(f"        Flat lines: {len(all_flat_lines)}")

    return all_flat_lines, all_structured_rows