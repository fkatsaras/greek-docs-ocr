"""Start the app:  python run.py   (or: uv run run.py)

Listens on all network interfaces so phones on the same Wi-Fi can connect.
Environment variables are described in README.md.
"""
import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
        log_level="info",
    )
