import ctypes
import html
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path


def get_bundle_and_data_dirs() -> tuple[Path, Path]:
    if getattr(sys, "frozen", False):
        bundle_dir = Path(sys._MEIPASS)
        data_dir = Path(sys.executable).resolve().parent
    else:
        bundle_dir = Path(__file__).resolve().parent
        data_dir = bundle_dir
    return bundle_dir, data_dir


def find_free_port(preferred: int = 8501) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_internal_server(port: int) -> None:
    bundle_dir, data_dir = get_bundle_and_data_dirs()
    log_dir = data_dir / "data"
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = (log_dir / "server.log").open("w", encoding="utf-8", buffering=1)
    sys.stdout = log_file
    sys.stderr = log_file

    if str(bundle_dir) not in sys.path:
        sys.path.insert(0, str(bundle_dir))

    from streamlit.web import cli as stcli

    app_script = bundle_dir / "apps" / "desktop_streamlit" / "app.py"
    sys.argv = [
        "streamlit",
        "run",
        str(app_script),
        "--server.port",
        str(port),
        "--server.address",
        "127.0.0.1",
        "--server.headless",
        "true",
        "--server.fileWatcherType",
        "none",
        "--browser.gatherUsageStats",
        "false",
        "--global.developmentMode",
        "false",
    ]
    stcli.main(standalone_mode=False)


def wait_for_server(url: str, proc: subprocess.Popen, timeout_s: float = 40.0) -> bool:
    deadline = time.time() + timeout_s
    health_url = f"{url}/_stcore/health"
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--internal-server":
        run_internal_server(int(sys.argv[2]))
        return

    _, data_dir = get_bundle_and_data_dirs()
    (data_dir / "data" / "raw").mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "data" / "server.log"

    port = find_free_port(8501)
    url = f"http://127.0.0.1:{port}"

    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--internal-server", str(port)]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--internal-server", str(port)]

    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, creationflags=creation_flags)

    ready = wait_for_server(url, proc, timeout_s=40.0)

    if ready:
        try:
            import webview

            webview.create_window(
                title="HIMF - How Is My Ford",
                url=url,
                width=1420,
                height=900,
                min_size=(1024, 700),
            )
            webview.start()
        except Exception:
            webbrowser.open(url)
            if os.name == "nt":
                ctypes.windll.user32.MessageBoxW(
                    0,
                    "HIMF se ha abierto en tu navegador predeterminado.\n\nPulsa Aceptar cuando termines de usarlo para cerrar el programa.",
                    "HIMF - How Is My Ford",
                    0x40,
                )
    else:
        log_text = (
            log_path.read_text(encoding="utf-8", errors="replace")
            if log_path.exists()
            else "No se generó archivo data/server.log."
        )
        try:
            import webview

            error_html = f"""
            <html><body style="font-family:Segoe UI,sans-serif;background:#1e1e1e;color:#f0f0f0;padding:24px;">
            <h2>No se pudo iniciar el motor interno de telemetría</h2>
            <p>Detalle registrado en <code>data/server.log</code>:</p>
            <pre style="background:#111;padding:16px;border-radius:8px;overflow:auto;color:#ff8a8a;">{html.escape(log_text)}</pre>
            </body></html>
            """
            webview.create_window(
                title="HIMF - How Is My Ford - Diagnóstico",
                html=error_html,
                width=950,
                height=650,
            )
            webview.start()
        except Exception:
            if os.name == "nt":
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"No se pudo iniciar el motor interno:\n\n{log_text[:1000]}",
                    "HIMF - How Is My Ford - Error",
                    0x10,
                )

    if proc.poll() is None:
        proc.terminate()
    os._exit(0)


if __name__ == "__main__":
    main()