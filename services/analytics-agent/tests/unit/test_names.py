from vane_agent.domain.names import fold


def test_ascii_letters_are_lowercased() -> None:
    assert fold("Dim_DRIVERS1") == "dim_drivers1"


def test_other_characters_are_left_alone() -> None:
    for text in (
        "\N{KELVIN SIGN}",
        "\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}",
        "\N{FULLWIDTH LATIN CAPITAL LETTER D}",
        "a \N{LATIN CAPITAL LETTER E WITH ACUTE}",
    ):
        assert fold(text) == text
