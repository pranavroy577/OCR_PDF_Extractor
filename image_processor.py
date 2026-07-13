"""Image preprocessing pipeline used before OCR: grayscale, denoise, contrast,
sharpen, orientation fix, deskew."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from utils import get_logger

logger = get_logger(__name__)


class ImageProcessor:
    def __init__(
        self,
        denoise_strength: int = 7,
        clahe_clip_limit: float = 2.0,
        sharpen_amount: float = 1.0,
    ) -> None:
        self.denoise_strength = denoise_strength
        self.clahe_clip_limit = clahe_clip_limit
        self.sharpen_amount = sharpen_amount

    def load_image(self, path: str | Path) -> np.ndarray:
        """Load an image file into a BGR numpy array (Pillow handles more formats reliably)."""
        try:
            with Image.open(path) as pil_img:
                pil_img = pil_img.convert("RGB")
                rgb_array = np.array(pil_img)
                return cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Unable to read image '{path}': {exc}") from exc

    def preprocess(self, image: np.ndarray) -> np.ndarray:
        gray = self.to_grayscale(image)
        denoised = self.remove_noise(gray)
        contrasted = self.increase_contrast(denoised)
        sharpened = self.sharpen(contrasted)
        rotated = self.correct_orientation(sharpened)
        return self.deskew(rotated)

    def to_grayscale(self, image: np.ndarray) -> np.ndarray:
        if len(image.shape) == 2:
            return image
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    def remove_noise(self, gray_image: np.ndarray) -> np.ndarray:
        return cv2.fastNlMeansDenoising(
            gray_image, None, h=self.denoise_strength, templateWindowSize=7, searchWindowSize=21
        )

    def increase_contrast(self, gray_image: np.ndarray) -> np.ndarray:
        clahe = cv2.createCLAHE(clipLimit=self.clahe_clip_limit, tileGridSize=(8, 8))
        return clahe.apply(gray_image)

    def sharpen(self, gray_image: np.ndarray) -> np.ndarray:
        kernel = np.array([
            [0, -1, 0],
            [-1, 5 + self.sharpen_amount, -1],
            [0, -1, 0],
        ])
        return cv2.filter2D(gray_image, -1, kernel)

    def correct_orientation(self, gray_image: np.ndarray) -> np.ndarray:
        """Fix gross 0/90/180/270 rotation using Tesseract's OSD, if available."""
        try:
            import pytesseract

            osd = pytesseract.image_to_osd(gray_image)
            rotate_match = [line for line in osd.splitlines() if "Rotate:" in line]
            if not rotate_match:
                return gray_image
            angle = int(rotate_match[0].split(":")[1].strip())
            if angle == 0:
                return gray_image
            return self._rotate_bound(gray_image, -angle)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Orientation detection skipped: %s", exc)
            return gray_image

    def deskew(self, gray_image: np.ndarray) -> np.ndarray:
        """Correct small skew angles using the min-area rect of foreground pixels."""
        try:
            binary = cv2.threshold(gray_image, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
            coords = np.column_stack(np.where(binary > 0))
            if coords.shape[0] < 20:
                return gray_image  # not enough foreground pixels to estimate skew reliably

            angle = cv2.minAreaRect(coords)[-1]
            if angle < -45:
                angle = -(90 + angle)
            else:
                angle = -angle

            if abs(angle) < 0.3:
                return gray_image  # negligible skew, not worth the quality loss

            return self._rotate_bound(gray_image, angle)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Deskew skipped: %s", exc)
            return gray_image

    @staticmethod
    def _rotate_bound(image: np.ndarray, angle: float) -> np.ndarray:
        """Rotate without cropping corners, resizing the canvas to fit the rotated content."""
        (h, w) = image.shape[:2]
        (cx, cy) = (w / 2, h / 2)

        matrix = cv2.getRotationMatrix2D((cx, cy), angle, 1.0)
        cos = abs(matrix[0, 0])
        sin = abs(matrix[0, 1])

        new_w = int((h * sin) + (w * cos))
        new_h = int((h * cos) + (w * sin))

        matrix[0, 2] += (new_w / 2) - cx
        matrix[1, 2] += (new_h / 2) - cy

        border_value = 255 if len(image.shape) == 2 else (255, 255, 255)
        return cv2.warpAffine(
            image, matrix, (new_w, new_h), borderValue=border_value, flags=cv2.INTER_CUBIC
        )

    def save_debug_image(self, image: np.ndarray, path: str | Path) -> None:
        cv2.imwrite(str(path), image)
