from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import requests


DEFAULT_API_BASE_URL = "http://127.0.0.1:8000"
TRAINING_ENDPOINTS = {
    ("regression", "linreg"): "/training/regression/linreg",
    ("regression", "randomforest"): "/training/regression/randomforest",
    ("regression", "catboost"): "/training/regression/catboost",
    ("classification", "logreg"): "/training/classification/logreg",
    ("classification", "randomforest"): "/training/classification/randomforest",
    ("classification", "catboost"): "/training/classification/catboost",
}


class TabbyApiError(RuntimeError):
    """Raised when the API returns an error or an invalid response."""


@dataclass(frozen=True)
class UploadedDatasetFile:
    filename: str
    content: bytes
    content_type: str


@dataclass(frozen=True)
class DownloadedFile:
    filename: str
    content: bytes
    content_type: str


class TabbyApiClient:
    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = (base_url or api_base_url_from_env()).rstrip("/")
        self.token = token
        self.session = session or requests.Session()

    def with_token(self, token: str | None) -> "TabbyApiClient":
        return TabbyApiClient(
            base_url=self.base_url,
            token=token,
            session=self.session,
        )

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health", auth_required=False)

    def register(self, email: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/register",
            auth_required=False,
            json={"email": email, "password": password},
        )

    def login(self, email: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/auth/login",
            auth_required=False,
            json={"email": email, "password": password},
        )

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/auth/me")

    def upload_dataset(self, dataset_file: UploadedDatasetFile) -> dict[str, Any]:
        files = {
            "file": (
                dataset_file.filename,
                dataset_file.content,
                dataset_file.content_type,
            )
        }
        return self._request("POST", "/datasets", files=files)

    def enqueue_training(
        self,
        *,
        task_type: str,
        model_type: str,
        dataset_id: int,
        target_column: str,
    ) -> dict[str, Any]:
        path = training_endpoint(task_type, model_type)
        return self._request(
            "POST",
            path,
            json={
                "dataset_id": dataset_id,
                "target_column": target_column,
                "test_size": 0.2,
                "random_state": 42,
            },
        )

    def training_feasibility(
        self,
        *,
        task_type: str,
        model_type: str,
        dataset_id: int,
        target_column: str,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            "/training/feasibility",
            json={
                "dataset_id": dataset_id,
                "target_column": target_column,
                "task_type": task_type,
                "model_types": [model_type],
                "random_state": 42,
            },
        )

    def training_job(self, job_id: int) -> dict[str, Any]:
        return self._request("GET", f"/training/jobs/{job_id}")

    def predict_single(
        self,
        *,
        job_id: int,
        features: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/inference/jobs/{job_id}/predict",
            json={
                "idempotency_key": idempotency_key,
                "features": features,
            },
        )

    def predict_batch(
        self,
        *,
        job_id: int,
        dataset_file: UploadedDatasetFile,
        idempotency_key: str,
    ) -> dict[str, Any]:
        files = {
            "file": (
                dataset_file.filename,
                dataset_file.content,
                dataset_file.content_type,
            )
        }
        return self._request(
            "POST",
            f"/inference/jobs/{job_id}/batch",
            data={"idempotency_key": idempotency_key},
            files=files,
        )

    def predict_batch_csv(
        self,
        *,
        job_id: int,
        dataset_file: UploadedDatasetFile,
        idempotency_key: str,
    ) -> DownloadedFile:
        files = {
            "file": (
                dataset_file.filename,
                dataset_file.content,
                dataset_file.content_type,
            )
        }
        return self._request_file(
            "POST",
            f"/inference/jobs/{job_id}/batch.csv",
            data={"idempotency_key": idempotency_key},
            files=files,
        )

    def download_model(self, job_id: int) -> DownloadedFile:
        return self._request_file("GET", f"/inference/jobs/{job_id}/model")

    def wallet(self) -> dict[str, Any]:
        return self._request("GET", "/wallet")

    def ledger(self) -> list[dict[str, Any]]:
        return self._request("GET", "/wallet/ledger")

    def redeem_promo(self, code: str) -> dict[str, Any]:
        return self._request("POST", "/promo/redeem", json={"code": code})

    def topup(self, amount: int, idempotency_key: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/wallet/topup",
            json={"amount": amount, "idempotency_key": idempotency_key},
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        auth_required: bool = True,
        **kwargs: Any,
    ) -> Any:
        headers = dict(kwargs.pop("headers", {}) or {})
        if auth_required:
            if not self.token:
                raise TabbyApiError("Требуется авторизация.")
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=30,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise TabbyApiError(f"API недоступен: {exc}") from exc

        if response.status_code >= 400:
            raise TabbyApiError(_error_message(response))

        if response.status_code == 204 or not response.content:
            return None

        try:
            return response.json()
        except ValueError as exc:
            raise TabbyApiError("API вернул некорректный JSON.") from exc

    def _request_file(
        self,
        method: str,
        path: str,
        *,
        auth_required: bool = True,
        **kwargs: Any,
    ) -> DownloadedFile:
        headers = dict(kwargs.pop("headers", {}) or {})
        if auth_required:
            if not self.token:
                raise TabbyApiError("Требуется авторизация.")
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            response = self.session.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=30,
                **kwargs,
            )
        except requests.RequestException as exc:
            raise TabbyApiError(f"API недоступен: {exc}") from exc

        if response.status_code >= 400:
            raise TabbyApiError(_error_message(response))

        return DownloadedFile(
            filename=_filename_from_content_disposition(
                response.headers.get("Content-Disposition", "")
            ),
            content=response.content,
            content_type=response.headers.get(
                "Content-Type",
                "application/octet-stream",
            ),
        )


def api_base_url_from_env() -> str:
    return os.getenv("TABBY_API_BASE_URL", DEFAULT_API_BASE_URL)


def training_endpoint(task_type: str, model_type: str) -> str:
    try:
        return TRAINING_ENDPOINTS[(task_type, model_type)]
    except KeyError as exc:
        raise TabbyApiError(f"Неподдерживаемая модель: {task_type}/{model_type}") from exc


def _error_message(response: requests.Response) -> str:
    detail: Any
    try:
        payload = response.json()
        detail = payload.get("detail", payload)
    except ValueError:
        detail = response.text.strip()

    if isinstance(detail, list):
        detail = "; ".join(str(item) for item in detail)
    if isinstance(detail, Mapping):
        detail = ", ".join(f"{key}: {value}" for key, value in detail.items())

    text = str(detail or response.reason or "Unknown error")
    return f"API error {response.status_code}: {text}"


def _filename_from_content_disposition(value: str) -> str:
    for part in value.split(";"):
        key, _, raw_value = part.strip().partition("=")
        if key.lower() == "filename" and raw_value:
            return raw_value.strip('"')
    return "download.bin"
