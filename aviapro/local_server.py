from argparse import ArgumentParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import uvicorn

from aviapro.config import PROJECT_ROOT
from aviapro.local_tls import ensure_local_certificate


def redirect_handler(port: int):
    origin = f"https://127.0.0.1:{port}"

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path)
            location = origin + "/" + path.path.lstrip("/")
            if path.query:
                location += "?" + path.query
            self.send_response(308)
            self.send_header("Location", location)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        do_HEAD = do_GET

    return Redirect


def main():
    parser = ArgumentParser()
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--redirect-port", type=int, default=8000)
    parser.add_argument("--cert-dir", type=Path, default=PROJECT_ROOT / ".local" / "tls")
    args = parser.parse_args()
    certificate, key, authority = ensure_local_certificate(args.cert_dir)
    print(f"АвиаПро: https://127.0.0.1:{args.port}", flush=True)
    print(f"Сертификат центра сертификации: {authority}", flush=True)

    with ThreadingHTTPServer(("127.0.0.1", args.redirect_port), redirect_handler(args.port)) as redirect:
        worker = Thread(target=redirect.serve_forever, daemon=True)
        worker.start()
        try:
            uvicorn.run(
                "aviapro.main:create_app", factory=True, host="127.0.0.1", port=args.port,
                ssl_certfile=str(certificate), ssl_keyfile=str(key),
            )
        finally:
            redirect.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
