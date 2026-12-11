from vane_agent.domain.names import fold


def test_ascii_letters_are_lowercased() -> None:
    assert fold("Dim_DRIVERS1") == "dim_drivers1"


def test_other_characters_are_left_alone() -> None:
    assert fold("K") == "K"
    assert fold("İ") == "İ"
    assert fold("Ｄ") == "Ｄ"
    assert fold("a É") == "a É"
