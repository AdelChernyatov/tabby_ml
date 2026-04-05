import os
import socket
import time


def wait_for_service(name: str, host: str, port: int) -> None:
    while True:
        try:
            with socket.create_connection((host, port), timeout=2):
                print(f"[worker] {name} is reachable at {host}:{port}")
                return
        except OSError as exc:
            print(f"[worker] Waiting for {name} at {host}:{port}: {exc}")
            time.sleep(2)


def main() -> None:
    dependencies = [
        ("postgres", os.getenv("POSTGRES_HOST", "postgres"), int(os.getenv("POSTGRES_PORT", "5432"))),
        ("redis", os.getenv("REDIS_HOST", "redis"), int(os.getenv("REDIS_PORT", "6379"))),
        ("minio", os.getenv("MINIO_HOST", "minio"), int(os.getenv("MINIO_API_PORT", "9000"))),
    ]

    for name, host, port in dependencies:
        wait_for_service(name, host, port)

    interval = int(os.getenv("WORKER_POLL_INTERVAL", "10"))
    print("[worker] Ready. Placeholder loop started.")

    while True:
        print("[worker] Heartbeat. Replace this loop with your queue consumer.")
        time.sleep(interval)


if __name__ == "__main__":
    main()
