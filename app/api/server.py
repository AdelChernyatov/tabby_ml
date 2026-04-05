import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "service": "api",
                    "postgres_host": os.getenv("POSTGRES_HOST", "postgres"),
                    "redis_host": os.getenv("REDIS_HOST", "redis"),
                    "minio_host": os.getenv("MINIO_HOST", "minio"),
                },
            )
            return

        if self.path == "/":
            self._send_json(
                200,
                {
                    "message": "Tabby ML local API stub is running.",
                    "healthcheck": "/health",
                },
            )
            return

        self._send_json(404, {"detail": "Not found"})

    def log_message(self, format: str, *args) -> None:
        print(f"[api] {self.address_string()} - {format % args}")


def main() -> None:
    host = os.getenv("API_HOST", "0.0.0.0")
    port = int(os.getenv("API_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"[api] Listening on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
