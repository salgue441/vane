from pathlib import Path

import pytest

from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.errors import SourceError


def test_reads_a_mapping(tmp_path: Path) -> None:
    file = tmp_path / "settings.yaml"
    file.write_text("interval_seconds: 5\nprovider: ollama\n")

    assert YamlFileSource(file).read() == {"interval_seconds": 5, "provider": "ollama"}


def test_missing_file_is_a_source_error(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match=r"settings\.yaml"):
        YamlFileSource(tmp_path / "settings.yaml").read()


def test_malformed_yaml_is_a_source_error(tmp_path: Path) -> None:
    file = tmp_path / "settings.yaml"
    file.write_text("interval_seconds: [unclosed\n")

    with pytest.raises(SourceError, match="not valid YAML"):
        YamlFileSource(file).read()


@pytest.mark.parametrize("content", ["", "- a\n- b\n", "just text\n", "42\n"])
def test_non_mapping_document_is_a_source_error(tmp_path: Path, content: str) -> None:
    file = tmp_path / "settings.yaml"
    file.write_text(content)

    with pytest.raises(SourceError, match="mapping"):
        YamlFileSource(file).read()


def test_yaml_tags_cannot_construct_python_objects(tmp_path: Path) -> None:
    file = tmp_path / "settings.yaml"
    file.write_text("x: !!python/object/apply:os.getcwd []\n")

    with pytest.raises(SourceError, match="not valid YAML"):
        YamlFileSource(file).read()
