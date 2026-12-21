import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui import (
    _extract_answer_targets,
    _extract_cursor_target,
    _find_ocr_target_bbox,
    _cursor_match_tokens,
    _is_inside_dex_ui_region,
    _match_target_score,
    _remove_cursor_target_line,
    _resolve_log_cursor_target,
)


def test_resolve_log_cursor_target_uses_bbox_when_available():
    result = _resolve_log_cursor_target((12, 25, 30, 40), 100, 200)
    assert result == (100 + 12 + 15, 200 + 25 + 20)


def test_resolve_log_cursor_target_falls_back_to_widget_center():
    result = _resolve_log_cursor_target(None, 100, 200, 300, 400)
    assert result == (100 + 150, 200 + 200)


def test_resolve_log_cursor_target_handles_empty_bbox_dimensions():
    result = _resolve_log_cursor_target((10, 20, 0, 0), 100, 200, 300, 400)
    assert result == (100 + 10 + 15, 200 + 20 + 20)


def test_extract_answer_targets_parses_option_and_value():
    result = _extract_answer_targets("D) 20")
    assert result == ["d", "20"]


def test_is_inside_dex_ui_region_excludes_right_panel():
    assert _is_inside_dex_ui_region(1500, 400, 1400, 100, 500, 700) is True
    assert _is_inside_dex_ui_region(300, 400, 1400, 100, 500, 700) is False


def test_match_target_score_is_exact_not_substring():
    assert _match_target_score("2024", "20") == 0
    assert _match_target_score("20", "20") == 100


def test_extract_cursor_target_and_remove_marker_from_display_text():
    answer = "Doğru seçenek D) 20\nCURSOR_TARGET: D) 20"
    assert _extract_cursor_target(answer) == "D) 20"
    assert _remove_cursor_target_line(answer) == "Doğru seçenek D) 20"


def test_extract_cursor_target_falls_back_to_integral_answer_line():
    answer = "**Net Cevap:** **B) n - 3/2**\n\nAyrıntılı çözüm..."
    assert _extract_cursor_target(answer) == "B) n - 3/2"


def test_extract_cursor_target_accepts_markdown_formatting():
    assert _extract_cursor_target("**CURSOR_TARGET: D) 20**") == "D) 20"


def test_cursor_match_tokens_normalizes_latex_fraction():
    assert _cursor_match_tokens(r"\frac{16}{3}") == ["16/3"]
    assert _cursor_match_tokens("16 / 3") == ["16/3"]
    assert _cursor_match_tokens("B) n - 3/2") == ["b", "n", "-", "3/2"]


def test_find_ocr_target_bbox_selects_value_of_exact_option():
    ocr_data = {
        "text": ["Soru", "20", "A)", "5", "B)", "10", "C)", "15", "D)", "20", "E)", "25"],
        "left": [0, 10, 10, 30, 45, 65, 80, 100, 115, 135, 150, 170],
        "top": [0] * 12,
        "width": [20] * 12,
        "height": [12] * 12,
        "block_num": [1] * 12,
        "par_num": [1] * 12,
        "line_num": [1] + [2] * 11,
    }
    assert _find_ocr_target_bbox(ocr_data, "D) 20", 100, 200) == (245.0, 206.0)


def test_find_ocr_target_bbox_groups_words_from_separate_blocks():
    ocr_data = {
        "text": ["D)", "20"],
        "left": [10, 35],
        "top": [0, 0],
        "width": [18, 20],
        "height": [12, 12],
        "block_num": [1, 2],
        "par_num": [1, 1],
        "line_num": [1, 1],
    }
    assert _find_ocr_target_bbox(ocr_data, "D) 20") == (45.0, 6.0)


def test_find_ocr_target_bbox_finds_integral_option_value():
    ocr_data = {
        "text": ["A)", "m", "+", "3/2", "B)", "n", "-", "3/2"],
        "left": [0, 18, 30, 38, 75, 93, 105, 113],
        "top": [0] * 8,
        "width": [16, 10, 8, 25, 16, 10, 8, 25],
        "height": [12] * 8,
        "block_num": [1, 1, 1, 1, 2, 2, 2, 2],
        "par_num": [1] * 8,
        "line_num": [1] * 8,
    }
    assert _find_ocr_target_bbox(ocr_data, "B) n - 3/2") == (115.5, 6.0)


def test_find_ocr_target_bbox_does_not_match_answer_value_alone():
    ocr_data = {
        "text": ["20", "2024"],
        "left": [10, 40],
        "top": [0, 0],
        "width": [20, 40],
        "height": [12, 12],
        "block_num": [1, 1],
        "par_num": [1, 1],
        "line_num": [1, 2],
    }
    assert _find_ocr_target_bbox(ocr_data, "D) 20") is None


def test_screen_point_on_left_hand_monitor_without_ocr(monkeypatch):
    import ui
    from actions.screen_vision import ScreenAnswer
    bounds = (-1600, 100, 1001, 501)
    answer = ScreenAnswer("Sonuç\n**CURSOR_TARGET:** D) 20\nCURSOR_POINT: 250,800", 3, bounds, None)
    monkeypatch.setattr(ui, "pytesseract", None)
    assert answer.point == (-1350, 500)
    assert ui.DexUI._find_screen_answer_target(None, answer, None, bounds) is None
    assert ui._remove_cursor_target_line(answer) == "Sonuç"


def test_no_motion_for_none_or_invalid_point(monkeypatch):
    import ui
    from actions.screen_vision import ScreenAnswer
    bounds = (0, 0, 1920, 1080)
    answer = ScreenAnswer("CURSOR_TARGET: NONE\nCURSOR_POINT: 1001,200", 1, bounds, None)
    assert answer.point is None
    assert ui.DexUI._find_screen_answer_target(None, answer, None, bounds) is None


def test_glide_has_intermediate_steps_and_never_clicks(monkeypatch):
    from types import SimpleNamespace
    import ui
    moves = [(10, 20)]
    bounds = (0, 0, 1200, 900)
    mouse = SimpleNamespace(position=lambda: moves[-1],
                            moveTo=lambda x, y, **kw: moves.append((x, y)))
    monkeypatch.setattr(ui, "pyautogui", mouse)
    monkeypatch.setattr(ui, "active_bounds", lambda: (1, bounds))
    ticks = iter(i / 60 for i in range(100))
    monkeypatch.setattr(ui, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None))
    assert ui._glide_cursor((910, 20), 1, bounds)
    assert moves[-1] == (910, 20)
    assert len(set(moves)) > 30
    assert moves == sorted(moves)
    assert not ui._glide_cursor((300, 400), 2, bounds)
    assert moves[-1] == (910, 20)


def test_ocr_uses_horizontal_order_even_if_letters_have_different_heights():
    data = dict(text=["D)", "20"], left=[25, 70], top=[13, 10], width=[20, 28], height=[14, 16])
    assert _find_ocr_target_bbox(data, "D) 20") == (84, 18)
