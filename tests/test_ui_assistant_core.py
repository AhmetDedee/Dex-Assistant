from ui import DexUI


class CanvasRecorder:
    def __init__(self):
        self.ovals = []
        self.arcs = []
        self.text = []

    def create_oval(self, *args, **kwargs):
        self.ovals.append((args, kwargs))

    def create_arc(self, *args, **kwargs):
        self.arcs.append((args, kwargs))

    def create_text(self, *args, **kwargs):
        self.text.append((args, kwargs))


def test_assistant_core_draws_a_round_dex_emblem():
    ui = object.__new__(DexUI)
    ui.paused = False
    ui._dex_state = "LISTENING"
    ui.FCX = 320
    ui.FCY = 240
    ui.FACE = 360
    ui.tick = 0
    ui._state_color = lambda state: "#00ff88" if state == "LISTENING" else "#ff3344"
    canvas = CanvasRecorder()

    DexUI._draw_assistant_core(ui, canvas)

    assert len(canvas.ovals) == 3
    assert len(canvas.arcs) == 1
    assert any(item[1].get("text") == "D" for item in canvas.text)
    assert any(item[1].get("text") == "DEX  ·  PERSONAL AI" for item in canvas.text)
