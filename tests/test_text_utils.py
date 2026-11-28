from backend.services.text_utils import normalize_text, split_notes


def test_collapses_spaces_and_trims_lines():
    assert normalize_text("  Met   Rahul  \n   Mehta   ") == "Met Rahul\nMehta"


def test_converts_line_endings():
    assert normalize_text("a\r\nb\rc") == "a\nb\nc"


def test_removes_zero_width_and_nbsp():
    assert normalize_text("Rahul\u200b Mehta\u00a0Northwind\ufeff") == "Rahul Mehta Northwind"


def test_tabs_become_spaces():
    assert normalize_text("a\tb") == "a b"
    assert normalize_text("a\t\tb") == "a b"


def test_collapses_excess_blank_lines():
    assert normalize_text("a\n\n\n\n\nb") == "a\n\nb"
    assert normalize_text("a\n   \n   \nb") == "a\n\nb"


def test_keeps_wording_typos_and_abbreviations():
    s = "Preya Shaw from Northwnd - wants demo by Fri, qtr end. Rob (HelioGrid) abt mobile app!!"
    assert normalize_text(s) == s


def test_unicode_is_nfc_normalized():
    assert normalize_text("Cafe\u0301") == "Caf\u00e9"


def test_is_idempotent():
    s = "  A\t\tb \r\n\r\n\r\n\r\n c\u200b  "
    once = normalize_text(s)
    assert normalize_text(once) == once


def test_empty_input():
    assert normalize_text("") == ""
    assert normalize_text("  \n\t ") == ""


def test_split_without_separator_is_one_note():
    assert split_notes("one note only") == ["one note only"]


def test_split_on_separator_lines():
    assert split_notes("a\n---\nb\n  ---  \nc") == ["a", "b", "c"]


def test_split_ignores_empty_chunks():
    assert split_notes("---\n\na\n---\n---\n   \n---\nb\n---") == ["a", "b"]
    assert split_notes("   \n---\n  ") == []


def test_inline_dashes_are_not_separators():
    text = "a --- b\n----\nc"
    assert split_notes(text) == [text]