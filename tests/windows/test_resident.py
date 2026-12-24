"""A widget's PID file and socket as one ends and the next starts (widgets/common/resident.py)."""
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets"))

try:
    from common import resident
except (ImportError, ValueError) as e:
    print(f"skipped: no GTK here ({e})")
    raise SystemExit(0) from None


def main() -> None:
    """The next one starts between the look at whose the files are and their removal."""
    with tempfile.TemporaryDirectory() as t:
        os.environ["XDG_RUNTIME_DIR"] = t
        sock, up, unlink = Path(t) / "digitalis" / "w.sock", [], Path.unlink

        def successor() -> None:
            resident.write_pid("w")
            up.append(resident.listen(sock))
        after = threading.Thread(target=successor)

        def slow(self, *a, **k):
            if after.ident is None:
                after.start()
                time.sleep(0.1)
            unlink(self, *a, **k)
        resident.write_pid("w")
        before = resident.listen(sock)
        Path.unlink = slow
        try:
            resident.drop_pid("w", sock)
        finally:
            Path.unlink = unlink
        after.join(3)
        assert (Path(t) / "digitalis" / "w.pid").exists(), "its pid file went"
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(sock))                 # gone, had the old one taken it along
        up[0].settimeout(1)
        up[0].accept()[0].close()
        before.close()
        up[0].close()


if __name__ == "__main__":
    main()
