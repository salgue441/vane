"""``Classifiers`` backed by logistic-regression models kept on disk.

A model is trained from the labelled examples the first time it is needed and
saved under a name that includes the embedding model and a digest of the
examples, so changing either trains a new one.
"""

import hashlib
import logging
import re
import threading
from collections.abc import Sequence
from pathlib import Path

from vane_agent.app.training import format_report, read_examples, score, split
from vane_models.adapters.sklearn_classifier import SklearnTextClassifier
from vane_models.domain.embedding import Embedding
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder

logger = logging.getLogger(__name__)

_REGULARISATION = 0.1


class NamedEmbedder:
    """An embedder that carries the name of its model.

    Vectors of one model mean nothing to a classifier trained on another, so
    the name travels with the object that produces them.
    """

    def __init__(self, inner: Embedder, name: str) -> None:
        """Wrap ``inner``, which serves the model ``name``."""
        self._inner = inner
        self.name = name

    @property
    def dimension(self) -> int:
        """Dimension of the wrapped embedder."""
        return self._inner.dimension

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Delegate to the wrapped embedder."""
        return self._inner.embed(texts)


class TrainedClassifiers:
    """Loads, or trains and saves, the injection and answerability classifiers."""

    def __init__(self, training_dir: Path, models_dir: Path) -> None:
        """Train from ``training_dir`` and keep models in ``models_dir``."""
        self._training_dir = training_dir
        self._models_dir = models_dir
        self._lock = threading.Lock()
        self._loaded: dict[Path, tuple[Embedder, TextClassifier]] = {}

    def injection(self, embedder: Embedder) -> TextClassifier:
        """Return the injection classifier for ``embedder``."""
        return self._get("injection", embedder)

    def answerability(self, embedder: Embedder) -> TextClassifier:
        """Return the answerability classifier for ``embedder``."""
        return self._get("answerability", embedder)

    def train(self, task: str, embedder: Embedder) -> str:
        """Train ``task``, save the model and report scores on a held-out split.

        The scores come from a model fitted without the held-out examples; the
        model that is saved is then fitted on all of them.

        Returns:
            The report, ready to print.

        """
        examples = read_examples(self._data(task))
        train, held = split(examples)
        trial = _fit(embedder, [e.text for e in train], [e.label for e in train])
        report = format_report(task, score(trial, held), trained=len(train), held=len(held))
        final = _fit(embedder, [e.text for e in examples], [e.label for e in examples])
        path = self._path(task, embedder)
        path.parent.mkdir(parents=True, exist_ok=True)
        final.save(path)
        with self._lock:
            self._loaded[path] = (embedder, final)
        return report

    def _get(self, task: str, embedder: Embedder) -> TextClassifier:
        path = self._path(task, embedder)
        with self._lock:
            held = self._loaded.get(path)
        if held is not None and held[0] is embedder:
            return held[1]
        try:
            model: TextClassifier = SklearnTextClassifier.load(path, embedder)
        except ValueError:
            logger.info("training the %s classifier", task)
            logger.info(self.train(task, embedder))
            return self._get(task, embedder)
        with self._lock:
            self._loaded[path] = (embedder, model)
        return model

    def _data(self, task: str) -> Path:
        return self._training_dir / f"{task}.jsonl"

    def _path(self, task: str, embedder: Embedder) -> Path:
        name = getattr(embedder, "name", type(embedder).__name__)
        digest = hashlib.sha256(self._data(task).read_bytes()).hexdigest()[:12]
        return self._models_dir / re.sub(r"[^A-Za-z0-9._-]+", "_", name) / f"{task}-{digest}.npz"


def _fit(embedder: Embedder, texts: list[str], labels: list[str]) -> SklearnTextClassifier:
    classifier = SklearnTextClassifier(embedder, alpha=_REGULARISATION)
    classifier.fit(texts, labels)
    return classifier
