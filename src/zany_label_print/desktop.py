"""The designer in its own window (Windows WebView2), with the browser as a fallback."""
from __future__ import annotations

import sys
import threading
import time
import webbrowser


def _start_server(port: int):
    import uvicorn

    from .app import create_app

    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if server.started:
            return server
        time.sleep(0.05)
    raise RuntimeError("The app could not start its local server")


def _message_box(text: str):
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Zany Label Print", 0x40)
    else:
        print(text)
        try:
            input("Press Enter to quit. ")
        except EOFError:
            threading.Event().wait()


def main(port: int = 8765):
    from .app import _free_port

    port = _free_port(port)
    url = f"http://127.0.0.1:{port}/"
    server = _start_server(port)
    try:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window("Zany Label Print", url, width=1480, height=940, min_size=(1100, 680))
        webview.start()
    except Exception:
        # no WebView2 runtime (older Windows) or not on Windows: use the default browser
        webbrowser.open(url)
        _message_box(
            "Zany Label Print is open in your web browser.\n\n"
            f"If it did not open, go to {url}\n\nClick OK here when you are finished to close the program."
        )
    server.should_exit = True


if __name__ == "__main__":
    main()
