import pytest


@pytest.fixture(scope="session")
def tk_session():
    """Share the Tk interpreter, isolating each test in its own Toplevel."""
    import tkinter as tk

    app = tk.Tk()
    app.withdraw()
    try:
        yield app
    finally:
        app.destroy()
