import sys
from pathlib import Path
import pytest

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

from server import main


@pytest.fixture(autouse=True)
def reset_server_state():
    """Ensure global server state such as _canvas_sockets is cleared between test runs."""
    main._canvas_sockets.clear()
    yield
    main._canvas_sockets.clear()
