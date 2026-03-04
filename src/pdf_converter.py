from pdf2image import convert_from_path
from pathlib import Path
import cv2
import numpy as np

def convert_pdf_to_png(pdf_path, output_dir, dpi=350, max_width=2800):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    pages = convert_from_path(pdf_path, dpi=dpi)
    saved_images = []

    for i, page in enumerate(pages):
        image = np.array(page)
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

        h, w = image.shape[:2]
        if w > max_width:
            scale = max_width / w
            image = cv2.resize(image, (int(w * scale), int(h * scale)))

        img_path = output_dir / f"page_{i+1}.png"
        cv2.imwrite(str(img_path), image)
        saved_images.append(img_path)
        print(f"Saved {img_path.name}")

    return saved_images