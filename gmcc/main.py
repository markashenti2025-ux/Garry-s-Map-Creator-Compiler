"""Starts GMCC: a window (pywebview) or, if that can't start, your web browser."""
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .backend import Api

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "web")


def run_browser(api, port=0, open_it=True):
    """Fallback (and test mode): the same window, served on this PC only."""
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                path = "/index.html"
            f = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
            if not f.startswith(WEB) or not os.path.isfile(f):
                self.send_error(404)
                return
            types = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon"}
            with open(f, "rb") as fh:
                data = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", types.get(os.path.splitext(f)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            name = self.path.split("/api/", 1)[-1]
            n = int(self.headers.get("Content-Length") or 0)
            args = json.loads(self.rfile.read(n) or b"[]")
            fn = getattr(api, name, None)
            if name.startswith("_") or not callable(fn):
                self.send_error(404)
                return
            try:
                res = fn(*args)
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            data = json.dumps(res).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    url = "http://127.0.0.1:%d/" % srv.server_address[1]
    print("GMCC is running at", url)
    if open_it:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


def main():
    fake = "--fake-tools" in sys.argv
    api = Api(fake_tools=fake)
    if "--browser" in sys.argv:
        port = 0
        for a in sys.argv:
            if a.startswith("--port="):
                port = int(a.split("=", 1)[1])
        run_browser(api, port, "--no-open" not in sys.argv)
        return
    try:
        import webview
    except ImportError:
        run_browser(api)
        return
    win = webview.create_window("GMCC - Garry's Map Creator Compiler", os.path.join(WEB, "index.html"), js_api=api,
                                width=1100, height=720, min_size=(820, 560), background_color="#ECE9D8")
    api._window = win  # names starting with _ stay hidden from the page
    try:
        webview.start()
    except Exception:
        run_browser(api)


if __name__ == "__main__":
    main()
