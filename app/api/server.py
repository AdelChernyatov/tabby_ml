import uvicorn

from app.core.config import settings
from app.core.logging import configure_logging


def main() -> None:
    configure_logging("api")
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,
        log_level=settings.log_level.lower(),
        access_log=False,
        reload=False,
    )


if __name__ == "__main__":
    main()
