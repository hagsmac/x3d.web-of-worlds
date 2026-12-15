"""Static dev server for Web of Worlds with caching disabled (so edits show on reload).

    python3 -I server/serve.py --port 8976 --dir .
"""
import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class NoStore(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8976)
    ap.add_argument("--dir", default=".")
    a = ap.parse_args()
    ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(NoStore, directory=a.dir)).serve_forever()
