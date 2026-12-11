"""Logistic-regression text classifier over an injected embedder.

Training uses scikit-learn; the trained parameters are stored as plain arrays
in an ``.npz`` archive (never pickle) and evaluated with numpy, so loading a
model file from disk cannot execute code.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Self

import numpy as np
from sklearn.linear_model import LogisticRegression

from vane_models.domain.classification import Classification
from vane_models.domain.linear import Array, LinearModel
from vane_models.ports.embedder import Embedder

FORMAT_VERSION = 1
_REQUIRED = ("version", "classes", "coef", "intercept")
_BINARY = 2


class SklearnTextClassifier:
    """``TextClassifier`` using logistic regression over embeddings."""

    def __init__(
        self,
        embedder: Embedder,
        *,
        regularization: float = 1.0,
        max_iter: int = 1000,
        random_state: int = 0,
    ) -> None:
        """Create an unfitted classifier.

        Args:
            embedder: Turns text into feature vectors.
            regularization: Inverse regularisation strength (``C``).
            max_iter: Solver iteration cap.
            random_state: Seed, for reproducible fits.

        """
        self._embedder = embedder
        self._regularization = regularization
        self._max_iter = max_iter
        self._random_state = random_state
        self._model: LinearModel | None = None

    @classmethod
    def load(cls, path: Path, embedder: Embedder) -> Self:
        """Load a model saved by ``save``.

        Raises:
            ValueError: The file is unreadable, of an unknown version, holds
                arrays of the wrong shape or type, or its feature count differs
                from the embedder's dimension.

        """
        classifier = cls(embedder)
        model = _read_model(path)
        if model.features != embedder.dimension:
            raise ValueError(
                f"model expects dimension {model.features}, embedder gives {embedder.dimension}"
            )
        classifier._model = model  # noqa: SLF001 - same class
        return classifier

    @property
    def labels(self) -> tuple[str, ...]:
        """Class labels in sorted order."""
        return self._fitted().classes

    def fit(self, texts: Sequence[str], labels: Sequence[str]) -> None:
        """Train on labelled texts.

        Raises:
            ValueError: Inputs are empty, differ in length or hold one class.

        """
        if not texts or len(texts) != len(labels) or len(set(labels)) < _BINARY:
            raise ValueError("fit needs matching texts and labels with at least two classes")
        features = np.array(self._embedder.embed(texts), dtype=np.float64)
        regression = LogisticRegression(
            C=self._regularization, max_iter=self._max_iter, random_state=self._random_state
        )
        regression.fit(features, list(labels))
        self._model = _to_linear_model(regression)

    def classify(self, text: str) -> Classification:
        """Classify ``text``; confidence is the largest class probability."""
        model = self._fitted()
        vector = np.array(self._embedder.embed([text])[0], dtype=np.float64)
        probabilities = model.predict_proba(vector)
        scores = {label: float(p) for label, p in zip(model.classes, probabilities, strict=True)}
        best = int(probabilities.argmax())
        return Classification(model.classes[best], float(probabilities[best]), scores)

    def save(self, path: Path) -> None:
        """Write the model parameters to ``path`` as an ``.npz`` archive."""
        model = self._fitted()
        with path.open("wb") as handle:
            np.savez(
                handle,
                version=np.array(FORMAT_VERSION),
                classes=np.array(model.classes),
                coef=model.coef,
                intercept=model.intercept,
            )

    def _fitted(self) -> LinearModel:
        if self._model is None:
            raise RuntimeError("the classifier must be fit or loaded before use")
        return self._model


def _to_linear_model(regression: LogisticRegression) -> LinearModel:
    classes = tuple(str(c) for c in regression.classes_)
    coef: Array = np.asarray(regression.coef_, dtype=np.float64)
    intercept: Array = np.asarray(regression.intercept_, dtype=np.float64)
    if len(classes) == _BINARY:
        coef = np.vstack([-coef[0], coef[0]]) / 2.0
        intercept = np.array([-intercept[0], intercept[0]]) / 2.0
    return LinearModel(classes, coef, intercept)


def _read_model(path: Path) -> LinearModel:
    try:
        with np.load(path, allow_pickle=False) as archive:
            arrays = {name: archive[name] for name in archive.files}
    except (OSError, ValueError, EOFError) as error:
        raise ValueError(f"model file is not a readable archive: {error}") from error
    missing = [name for name in _REQUIRED if name not in arrays]
    if missing:
        raise ValueError(f"model file is missing arrays: {missing}")
    if int(arrays["version"]) != FORMAT_VERSION:
        raise ValueError(f"unsupported model file version {int(arrays['version'])}")
    if arrays["classes"].dtype.kind != "U":
        raise ValueError("model file classes must be strings")
    return LinearModel(
        tuple(str(c) for c in arrays["classes"]),
        arrays["coef"].astype(np.float64),
        arrays["intercept"].astype(np.float64),
    )
