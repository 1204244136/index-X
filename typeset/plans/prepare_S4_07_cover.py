"""Register the S4_07 clean art to the Japanese front-cover canvas."""

import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from config import INBOX_DIR, JP_CACHE_DIR


def main() -> None:
    source_path = INBOX_DIR / "S4_07-Cover-source.png"
    reference_path = next(JP_CACHE_DIR.glob("【S4_07】*/item/image/S4_07-cover.jpg"))
    with Image.open(source_path) as image:
        source = np.asarray(image.convert("RGB"))
    with Image.open(reference_path) as image:
        if image.size != (1443, 2048) or source.shape[:2] != (4096, 2886):
            raise ValueError("S4_07 封面输入尺寸与已核对的裁切参数不符")
        canvas_size = (2886, 4096)
        reference = np.asarray(image.convert("RGB").resize(canvas_size, Image.Resampling.LANCZOS))

    # Coordinates map from the 2× Japanese canvas to the supplied clean art.
    inverse = np.array([
        [0.942947475, 0.000109410, 232.006839],
        [-0.000109410, 0.942947475, 140.878073],
    ])
    aligned = cv2.warpAffine(
        source, inverse, canvas_size,
        flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )

    # The last 36 px at Japanese scale are missing in the supplied art.
    # Blend from the reference only along its text-free right edge.
    y, x = np.ogrid[:canvas_size[1], :canvas_size[0]]
    source_x = inverse[0, 0] * x + inverse[0, 1] * y + inverse[0, 2]
    reference_weight = np.clip((source_x - (source.shape[1] - 18)) / 15, 0, 1)[..., None]
    blended = np.rint(aligned * (1 - reference_weight) + reference * reference_weight)
    Image.fromarray(blended.astype(np.uint8)).save(INBOX_DIR / "S4_07-Cover.png")


if __name__ == "__main__":
    main()
