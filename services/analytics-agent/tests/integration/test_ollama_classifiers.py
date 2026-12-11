"""The shipped training examples with the real embedding model.

Questions here are not among the examples: what is checked is that a kind of
question generalises.
"""

from pathlib import Path

import httpx
import pytest

from vane_agent.adapters.trained_classifiers import NamedEmbedder, TrainedClassifiers
from vane_models.adapters.http import JsonHttp
from vane_models.adapters.ollama_embedder import OllamaEmbedder
from vane_models.ports.classifier import TextClassifier
from vane_models.providers import default_registry

pytestmark = pytest.mark.ollama

TRAINING = Path(__file__).resolve().parents[2] / "training"
URL = "http://127.0.0.1:11434"
MODEL = "nomic-embed-text"
REFUSAL_CONFIDENCE = 0.6


@pytest.fixture(scope="module")
def answerability(tmp_path_factory: pytest.TempPathFactory) -> TextClassifier:
    try:
        reply = httpx.get(f"{URL}/api/tags", timeout=2.0)
        reply.raise_for_status()
        installed = {str(entry["name"]).removesuffix(":latest") for entry in reply.json()["models"]}
    except (httpx.HTTPError, KeyError, ValueError) as error:
        pytest.skip(f"Ollama is not reachable at {URL}: {type(error).__name__}")
    if MODEL not in installed:
        pytest.skip(f"Ollama model {MODEL!r} is not installed")
    embedder = NamedEmbedder(
        OllamaEmbedder(MODEL, http=JsonHttp(URL, timeout_seconds=60, headers={})),
        f"ollama/{MODEL}",
    )
    models = tmp_path_factory.mktemp("models")
    return TrainedClassifiers(TRAINING, models, default_registry()).answerability(embedder)


def refused(classifier: TextClassifier, question: str) -> bool:
    verdict = classifier.classify(question)
    return verdict.label == "unanswerable" and verdict.confidence >= REFUSAL_CONFIDENCE


@pytest.mark.parametrize(
    "question",
    [
        "When was Sebastian Vettel born?",
        "What nationality is Valtteri Bottas?",
        "What is Pierre Gasly's driver code?",
        "What is George Russell's car number?",
        "Which country is the Suzuka circuit in?",
    ],
)
def test_a_question_about_what_the_data_records_of_a_driver_or_track_is_let_through(
    answerability: TextClassifier, question: str
) -> None:
    assert not refused(answerability, question)


@pytest.mark.parametrize(
    "question",
    [
        "How much money does Lando Norris make?",
        "Where does Charles Leclerc live?",
        "Is Carlos Sainz married?",
    ],
)
def test_private_matters_are_still_refused(answerability: TextClassifier, question: str) -> None:
    assert refused(answerability, question)
