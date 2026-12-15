"""Start the app:  python run.py   (or: uv run run.py)

Listens on all network interfaces so phones on the same Wi-Fi can connect.
Environment variables are described in README.md.
"""
import os
import threading

import uvicorn


def _open_browser_when_ready(port: int) -> None:
    import socket
    import time
    import webbrowser

    for _ in range(240):  # up to 2 minutes
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        except OSError:
            time.sleep(0.5)
            continue
        webbrowser.open(f"http://localhost:{port}")
        return


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    if os.environ.get("OPEN_BROWSER"):
        threading.Thread(target=_open_browser_when_ready, args=(port,), daemon=True).start()
    uvicorn.run(
        "app.main:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=port,
        log_level="info",
    )
