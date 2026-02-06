"""
Entry point — run with:

    uv run python main.py

Or directly:

    uv run uvicorn src.app:create_app --factory --host 0.0.0.0 --port 8080 --reload
"""

import uvicorn

from src.config import APP_HOST, APP_PORT

if __name__ == "__main__":
    uvicorn.run(
        "src.app:create_app",
        factory=True,
        host=APP_HOST,
        port=APP_PORT,
        reload=True,
    )
