from dataclasses import dataclass


@dataclass(frozen=True)
class TrainingModelSpec:
    task_type: str
    model_type: str


TRAINING_MODEL_SPECS = {
    ("regression", "linreg"): TrainingModelSpec("regression", "linreg"),
    ("regression", "randomforest"): TrainingModelSpec("regression", "randomforest"),
    ("regression", "catboost"): TrainingModelSpec("regression", "catboost"),
    ("classification", "logreg"): TrainingModelSpec("classification", "logreg"),
    ("classification", "randomforest"): TrainingModelSpec(
        "classification",
        "randomforest",
    ),
    ("classification", "catboost"): TrainingModelSpec(
        "classification",
        "catboost",
    ),
}

