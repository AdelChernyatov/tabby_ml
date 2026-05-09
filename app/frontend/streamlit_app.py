from __future__ import annotations

import time
from uuid import uuid4

import pandas as pd
import streamlit as st

from app.frontend.api_client import (
    TabbyApiClient,
    TabbyApiError,
    UploadedDatasetFile,
    api_base_url_from_env,
)
from app.services.billing import (
    calculate_feasibility_probe_price,
    calculate_training_price,
)


TASK_LABELS = {
    "regression": "Регрессия",
    "classification": "Классификация",
}
MODEL_OPTIONS = {
    "regression": {
        "linreg": "Linear Regression",
        "randomforest": "Random Forest",
        "catboost": "CatBoost",
    },
    "classification": {
        "logreg": "Logistic Regression",
        "randomforest": "Random Forest",
        "catboost": "CatBoost",
    },
}
STATUS_LABELS = {
    "queued": "В очереди",
    "running": "Выполняется",
    "completed": "Завершено",
    "failed": "Ошибка",
    "PENDING": "Ожидает",
    "STARTED": "Выполняется",
    "SUCCESS": "Завершено",
    "FAILURE": "Ошибка",
}


def main() -> None:
    st.set_page_config(page_title="Tabby ML", page_icon="T", layout="wide")
    _init_state()

    api_base_url = api_base_url_from_env()
    client = TabbyApiClient(base_url=api_base_url, token=st.session_state.token)

    st.title("Tabby ML")
    st.caption(f"Streamlit MVP frontend. API: {api_base_url}")

    with st.sidebar:
        _render_sidebar()

    if not st.session_state.token:
        _render_auth(client)
        return

    _render_workspace(client)


def _init_state() -> None:
    defaults = {
        "token": None,
        "user": None,
        "dataset": None,
        "feasibility": None,
        "job": None,
        "single_prediction": None,
        "batch_prediction": None,
        "model_download": None,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _render_sidebar() -> None:
    st.header("Сессия")
    if st.session_state.token:
        user = st.session_state.user
        if user:
            st.write(user["email"])
        if st.button("Выйти", use_container_width=True):
            st.session_state.token = None
            st.session_state.user = None
            st.session_state.dataset = None
            st.session_state.feasibility = None
            st.session_state.job = None
            st.session_state.single_prediction = None
            st.session_state.batch_prediction = None
            st.session_state.model_download = None
            st.rerun()
    else:
        st.write("Не авторизован")


def _render_auth(client: TabbyApiClient) -> None:
    st.subheader("Вход или регистрация")
    login_tab, register_tab = st.tabs(["Войти", "Зарегистрироваться"])

    with login_tab:
        with st.form("login-form"):
            email = st.text_input("Email", key="login-email")
            password = st.text_input("Пароль", type="password", key="login-password")
            submitted = st.form_submit_button("Войти", use_container_width=True)
        if submitted:
            _authenticate(client, client.login, email, password)

    with register_tab:
        with st.form("register-form"):
            email = st.text_input("Email", key="register-email")
            password = st.text_input(
                "Пароль",
                type="password",
                help="Минимум 8 символов.",
                key="register-password",
            )
            submitted = st.form_submit_button(
                "Создать аккаунт",
                use_container_width=True,
            )
        if submitted:
            _authenticate(client, client.register, email, password)


def _authenticate(
    client: TabbyApiClient,
    auth_func,
    email: str,
    password: str,
) -> None:
    try:
        response = auth_func(email, password)
        st.session_state.token = response["access_token"]
        auth_client = client.with_token(st.session_state.token)
        st.session_state.user = auth_client.me()
    except (KeyError, TabbyApiError) as exc:
        st.error(str(exc))
        return
    st.rerun()


def _render_workspace(client: TabbyApiClient) -> None:
    overview_tab, dataset_tab, training_tab, inference_tab, billing_tab = st.tabs(
        ["Обзор", "Датасет", "Обучение", "Инференс", "Баланс"],
    )
    with overview_tab:
        _render_profile(client)
    with dataset_tab:
        _render_dataset_upload(client)
    with training_tab:
        _render_training(client)
    with inference_tab:
        _render_inference(client)
    with billing_tab:
        _render_billing(client)


def _render_profile(client: TabbyApiClient) -> None:
    st.subheader("Профиль")
    try:
        user = client.me()
        st.session_state.user = user
    except TabbyApiError as exc:
        st.error(str(exc))
        return

    cols = st.columns(3)
    cols[0].metric("User ID", user["id"])
    cols[1].metric("Email", user["email"])
    cols[2].metric("Активен", "Да" if user.get("is_active") else "Нет")

    if st.session_state.dataset:
        st.info(f"Текущий dataset_id: {st.session_state.dataset['dataset_id']}")
    if st.session_state.job:
        st.info(f"Текущий job_id: {st.session_state.job['job_id']}")


def _render_dataset_upload(client: TabbyApiClient) -> None:
    st.subheader("Загрузка датасета")
    uploaded = st.file_uploader("CSV или XLSX до 10 MB", type=["csv", "xlsx"])
    if uploaded and st.button("Загрузить и сохранить", use_container_width=True):
        content = uploaded.getvalue()
        dataset_file = UploadedDatasetFile(
            filename=uploaded.name,
            content=content,
            content_type=uploaded.type or "application/octet-stream",
        )
        try:
            st.session_state.dataset = client.upload_dataset(dataset_file)
            st.session_state.feasibility = None
            st.session_state.job = None
            st.session_state.single_prediction = None
            st.session_state.batch_prediction = None
            st.session_state.model_download = None
        except TabbyApiError as exc:
            st.error(str(exc))

    dataset = st.session_state.dataset
    if not dataset:
        st.info("Загрузите датасет, чтобы выбрать target и запустить обучение.")
        return

    st.success(f"Датасет сохранен: dataset_id={dataset['dataset_id']}")
    cols = st.columns(4)
    cols[0].metric("Файл", dataset["filename"])
    cols[1].metric("Тип", dataset["file_type"])
    cols[2].metric("Строк", dataset["row_count"])
    cols[3].metric("Колонок", dataset["column_count"])

    st.write("Колонки")
    st.dataframe(pd.DataFrame(dataset["columns"]), use_container_width=True)

    st.write("Preview")
    st.dataframe(pd.DataFrame(dataset["preview"]), use_container_width=True)


def _render_training(client: TabbyApiClient) -> None:
    st.subheader("Обучение")
    dataset = st.session_state.dataset
    if not dataset:
        st.warning("Сначала загрузите датасет.")
        return

    target_options = dataset.get("target_options", [])
    if not target_options:
        st.warning("В датасете нет доступных target columns.")
        return

    target_column = st.selectbox("Target column", target_options)
    task_type = st.radio(
        "Тип задачи",
        options=list(TASK_LABELS),
        format_func=lambda key: TASK_LABELS[key],
        horizontal=True,
    )
    model_type = st.selectbox(
        "Модель",
        options=list(MODEL_OPTIONS[task_type]),
        format_func=lambda key: MODEL_OPTIONS[task_type][key],
    )
    training_price = calculate_training_price(
        task_type=task_type,
        model_type=model_type,
        row_count=int(dataset["row_count"]),
        column_count=int(dataset["column_count"]),
    )
    st.metric("Стоимость", _credits_label(training_price))
    st.metric("Проверка", _credits_label(calculate_feasibility_probe_price()))

    if st.button("Проверить обучаемость", use_container_width=True):
        try:
            st.session_state.feasibility = client.training_feasibility(
                task_type=task_type,
                model_type=model_type,
                dataset_id=dataset["dataset_id"],
                target_column=target_column,
            )
        except TabbyApiError as exc:
            st.error(str(exc))

    feasibility = st.session_state.feasibility
    if feasibility:
        _render_feasibility(feasibility)

    if st.button("Запустить обучение", use_container_width=True):
        try:
            st.session_state.job = client.enqueue_training(
                task_type=task_type,
                model_type=model_type,
                dataset_id=dataset["dataset_id"],
                target_column=target_column,
            )
            st.session_state.single_prediction = None
            st.session_state.batch_prediction = None
            st.session_state.model_download = None
        except TabbyApiError as exc:
            st.error(str(exc))

    job = st.session_state.job
    if not job:
        return

    st.divider()
    _render_job_status(client, int(job["job_id"]))


def _render_job_status(client: TabbyApiClient, job_id: int) -> None:
    try:
        job = client.training_job(job_id)
        st.session_state.job = job
    except TabbyApiError as exc:
        st.error(str(exc))
        return

    status = job.get("status", "unknown")
    cols = st.columns(4)
    cols[0].metric("Job ID", job["job_id"])
    cols[1].metric("Статус", STATUS_LABELS.get(status, status))
    cols[2].metric("Task", TASK_LABELS.get(job["task_type"], job["task_type"]))
    cols[3].metric("Model", job["model_type"])

    if status in {"queued", "running"}:
        st.info("Обучение еще выполняется. Обновление статуса каждые 3 секунды.")
        time.sleep(3)
        st.rerun()

    if job.get("error"):
        st.error(job["error"])
    if job.get("metrics"):
        st.write("Метрики")
        st.dataframe(
            pd.DataFrame(
                [{"metric": key, "value": value} for key, value in job["metrics"].items()]
            ),
            use_container_width=True,
            hide_index=True,
        )


def _render_feasibility(feasibility: dict) -> None:
    if feasibility.get("feasible"):
        st.success(feasibility["reason"])
    else:
        st.warning(feasibility["reason"])

    models = feasibility.get("models", [])
    if models:
        st.dataframe(
            pd.DataFrame(models),
            use_container_width=True,
            hide_index=True,
        )


def _render_inference(client: TabbyApiClient) -> None:
    st.subheader("Инференс")
    job = st.session_state.job
    dataset = st.session_state.dataset
    if not job:
        st.warning("Сначала запустите обучение и дождитесь завершения job.")
        return

    try:
        job = client.training_job(int(job["job_id"]))
        st.session_state.job = job
    except TabbyApiError as exc:
        st.error(str(exc))
        return

    if job.get("status") != "completed":
        st.warning("Инференс доступен только для завершенной модели.")
        return
    if not dataset or dataset.get("dataset_id") != job.get("dataset_id"):
        st.warning("Для текущей job нет schema датасета в сессии.")
        return

    st.caption(
        f"job_id={job['job_id']} · {job['task_type']} · {job['model_type']}"
    )
    single_tab, batch_tab, export_tab = st.tabs(["Строка", "Batch", "Модель"])
    feature_columns = [
        column
        for column in dataset.get("columns", [])
        if column.get("name") != job.get("target_column")
    ]

    with single_tab:
        _render_single_inference(client, job, feature_columns)
    with batch_tab:
        _render_batch_inference(client, job)
    with export_tab:
        _render_model_export(client, job)


def _render_single_inference(
    client: TabbyApiClient,
    job: dict,
    feature_columns: list[dict],
) -> None:
    with st.form("single-inference-form"):
        features = {}
        for column in feature_columns:
            name = str(column["name"])
            dtype = str(column.get("inferred_dtype", ""))
            if _is_numeric_dtype(dtype):
                features[name] = st.number_input(name, value=0.0)
            else:
                features[name] = st.text_input(name)
        submitted = st.form_submit_button("Предсказать", use_container_width=True)

    if submitted:
        try:
            st.session_state.single_prediction = client.predict_single(
                job_id=int(job["job_id"]),
                features=features,
                idempotency_key=f"streamlit-single-{uuid4()}",
            )
        except TabbyApiError as exc:
            st.error(str(exc))

    prediction = st.session_state.single_prediction
    if prediction:
        result = prediction["result"]
        st.metric("Prediction", result["prediction"])
        if result.get("probabilities"):
            st.dataframe(
                pd.DataFrame(
                    [
                        {"class": key, "probability": value}
                        for key, value in result["probabilities"].items()
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )


def _render_batch_inference(client: TabbyApiClient, job: dict) -> None:
    uploaded = st.file_uploader(
        "CSV или XLSX до 10 MB, максимум 5000 строк",
        type=["csv", "xlsx"],
        key="batch-inference-upload",
    )
    if uploaded and st.button("Запустить batch inference", use_container_width=True):
        dataset_file = UploadedDatasetFile(
            filename=uploaded.name,
            content=uploaded.getvalue(),
            content_type=uploaded.type or "application/octet-stream",
        )
        try:
            st.session_state.batch_prediction = client.predict_batch(
                job_id=int(job["job_id"]),
                dataset_file=dataset_file,
                idempotency_key=f"streamlit-batch-{uuid4()}",
            )
        except TabbyApiError as exc:
            st.error(str(exc))

    prediction = st.session_state.batch_prediction
    if prediction:
        st.metric("Строк", prediction["row_count"])
        st.metric("Стоимость", _credits_label(int(prediction["price"])))
        frame = pd.DataFrame(prediction["predictions"])
        st.dataframe(frame, use_container_width=True)
        st.download_button(
            "Скачать CSV результата",
            data=frame.to_csv(index=False).encode(),
            file_name=f"predictions-job-{job['job_id']}.csv",
            mime="text/csv",
            use_container_width=True,
        )


def _render_model_export(client: TabbyApiClient, job: dict) -> None:
    if st.button("Подготовить скачивание модели", use_container_width=True):
        try:
            st.session_state.model_download = client.download_model(int(job["job_id"]))
        except TabbyApiError as exc:
            st.error(str(exc))

    downloaded = st.session_state.model_download
    if downloaded:
        st.download_button(
            "Скачать .joblib",
            data=downloaded.content,
            file_name=downloaded.filename,
            mime=downloaded.content_type,
            use_container_width=True,
        )


def _is_numeric_dtype(dtype: str) -> bool:
    return any(token in dtype for token in ("int", "float", "double"))


def _render_billing(client: TabbyApiClient) -> None:
    st.subheader("Баланс")
    try:
        wallet = client.wallet()
        ledger = client.ledger()
    except TabbyApiError as exc:
        st.error(str(exc))
        return

    st.metric("Кредиты", wallet["balance"])

    promo_col, topup_col = st.columns(2)
    with promo_col:
        with st.form("promo-form"):
            code = st.text_input("Промокод")
            submitted = st.form_submit_button("Активировать")
        if submitted:
            try:
                result = client.redeem_promo(code)
                st.success(f"Начислено {result['ledger_entry']['amount']} кредитов.")
                st.rerun()
            except TabbyApiError as exc:
                st.error(str(exc))

    with topup_col:
        with st.form("topup-form"):
            amount = st.number_input("Test topup", min_value=1, value=500, step=100)
            submitted = st.form_submit_button("Пополнить")
        if submitted:
            try:
                result = client.topup(
                    int(amount),
                    idempotency_key=f"streamlit-{uuid4()}",
                )
                st.success(f"Баланс: {result['wallet']['balance']}")
                st.rerun()
            except TabbyApiError as exc:
                st.error(str(exc))

    st.write("Ledger")
    if ledger:
        st.dataframe(pd.DataFrame(ledger), use_container_width=True)
    else:
        st.info("Операций пока нет.")


def _credits_label(amount: int) -> str:
    if amount % 10 == 1 and amount % 100 != 11:
        suffix = "кредит"
    elif amount % 10 in {2, 3, 4} and amount % 100 not in {12, 13, 14}:
        suffix = "кредита"
    else:
        suffix = "кредитов"
    return f"{amount} {suffix}"


if __name__ == "__main__":
    main()
