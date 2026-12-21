from types import SimpleNamespace
import pytest
from PIL import Image, ImageDraw, ImageFont
import ui
from actions.screen_vision import ScreenAnswer


def row(words, xs):
    return dict(text=words, left=xs, top=[20]*len(xs), width=[20]*len(xs), height=[18]*len(xs))


def test_ambiguous_target():
    data = row(["D)", "20", "D)", "20"], [2,30,302,330])
    assert ui._find_ocr_target_bbox(data,"D) 20") is None
    assert ui._find_ocr_target_bbox(data,"D) 20",estimate=(345,30)) == (340,29)
    assert ui._find_ocr_target_bbox(data,"20",estimate=(170,25)) is None
    assert ui._find_ocr_target_bbox(row(["D)", "20"],[0,600]),"D) 20") is None


def test_numbers():
    for value in ("20,5", "20.5", "20/5", "-20", "2024"):
        assert ui._find_ocr_target_bbox(row([value],[25]),"20") is None
    assert ui._find_ocr_target_bbox(row(["20,5"],[25]),"20.5") == (35,29)


def test_moved_target():
    image = Image.new("RGB",(500,250),"white")
    frame = image.copy()
    bounds = (-600,10,1000,500)
    assert ui._answer_region_unchanged(frame,image,(-100,210),bounds)
    ImageDraw.Draw(frame).rectangle((240,90,260,110),fill="black")
    assert not ui._answer_region_unchanged(frame,image,(-100,210),bounds)


@pytest.mark.parametrize("scale", [1, 1.25, 1.5])
def test_real_question(scale):
    if not ui.pytesseract:
        pytest.skip("Tesseract unavailable")
    try:
        ui.pytesseract.get_tesseract_version()
    except OSError:
        pytest.skip("Tesseract unavailable")
    font = ImageFont.truetype("arial.ttf",round(28*scale))
    img = Image.new("RGB",(round(860*scale),round(480*scale)),"white")
    draw = ImageDraw.Draw(img)
    for n,line in enumerate(["Hangisi 20 sayısına eşittir?", "A) 5","B) 10","C) 15","D) 20","E) 25"]):
        draw.text((round(100*scale),round((40+n*65)*scale)),line,font=font,fill="black")
    bounds=(-1250,125,860,480)
    ans=ScreenAnswer("CURSOR_TARGET: D) 20\nCURSOR_POINT: 800,100",1,bounds,img)
    x,y = ui.DexUI._find_screen_answer_target(SimpleNamespace(write_debug=print),ans,img,bounds)
    assert 124 <= x + 1250 <= 177 and 300 <= y - 125 <= 337
