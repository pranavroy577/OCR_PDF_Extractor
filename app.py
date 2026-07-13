"""Entry point. Run with: python app.py"""

from __future__ import annotations

import sys

from gui import launch_app
from utils import APP_NAME, cleanup_temp_files, get_logger

logger = get_logger(__name__)


def main() -> int:
    logger.info("Starting %s", APP_NAME)

    try:
        launch_app()
    except Exception:  # noqa: BLE001
        logger.exception("Fatal error while running the application.")
        return 1
    finally:
        cleanup_temp_files()
        logger.info("%s closed.", APP_NAME)

    return 0


if __name__ == "__main__":
    sys.exit(main())
