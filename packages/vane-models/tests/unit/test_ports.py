from collections.abc import Sequence

from vane_models.domain.anomaly import AnomalyScore
from vane_models.domain.chat import ChatRequest, ChatResult
from vane_models.domain.classification import Classification
from vane_models.domain.embedding import Embedding
from vane_models.domain.usage import UsageEvent
from vane_models.ports.anomaly import AnomalyDetector
from vane_models.ports.chat import ChatModel
from vane_models.ports.classifier import TextClassifier
from vane_models.ports.embedder import Embedder
from vane_models.ports.usage import UsageRecorder


class _Chat:
    def complete(self, request: ChatRequest) -> ChatResult:
        raise NotImplementedError


class _Embedder:
    @property
    def dimension(self) -> int:
        return 1

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        return [() for _ in texts]


class _Classifier:
    @property
    def labels(self) -> tuple[str, ...]:
        return ("a",)

    def classify(self, text: str) -> Classification:
        raise NotImplementedError


class _Detector:
    def score(self, values: Sequence[Sequence[float]]) -> list[AnomalyScore]:
        return [AnomalyScore(i, 0.0, False) for i, _ in enumerate(values)]


class _Recorder:
    def record(self, event: UsageEvent) -> None:
        self.last = event


def test_structural_conformance() -> None:
    assert isinstance(_Chat(), ChatModel)
    assert isinstance(_Embedder(), Embedder)
    assert isinstance(_Classifier(), TextClassifier)
    assert isinstance(_Detector(), AnomalyDetector)
    assert isinstance(_Recorder(), UsageRecorder)


def test_unrelated_objects_do_not_conform() -> None:
    assert not isinstance(object(), ChatModel)
