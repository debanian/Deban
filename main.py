import os
import signal
import socket
import sys
import threading

from app import access, config, localization
from app.logging_setup import remove_old_logs, setup


def let_the_window_in(port):
    """Arrange for one window or browser to receive this run's access token.

    The desktop shells send a one-time code down a pipe: not on the command
    line or in the environment, where other programs could look, and never in
    a file. Run from source, the link is shown in the terminal; without one it
    goes to a file only you can read, whose path is returned.
    """
    if os.environ.get("MC_OPEN_CODE_STDIN") == "1":
        access.add_code(sys.stdin.readline().strip())
        return None

    def link():
        return f"http://127.0.0.1:{port}/open?code={access.add_code()}"

    message = localization.message("open_link")
    if sys.stdout and sys.stdout.isatty():
        print(message % link(), flush=True)

        def another():
            for _ in sys.stdin:   # Enter gives a link for one more browser
                print(message % link(), flush=True)

        if sys.stdin and sys.stdin.isatty():
            threading.Thread(target=another, daemon=True).start()
        return None
    path = config.DATA_DIR / "open-link.txt"
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        handle.write(link() + "\n")
    print(localization.message("open_link_file") % path, flush=True)
    return path


def main():
    config.ensure_dirs()
    from app.instance import InstanceLock
    instance = InstanceLock(config.DATA_DIR)
    if not instance.acquire():
        setup().error("Deban is already using this data directory.")
        sys.exit(1)
    remove_old_logs()  # only with the lock held: no other instance is writing
    log = setup()
    cfg = config.load()
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", cfg["port"])) == 0:
            log.error(localization.message("port_in_use"), cfg["port"])
            sys.exit(1)
    from app.pipeline import pipeline
    from app.server import app
    import uvicorn
    # After shutting down, uvicorn raises the signal again. Turn it into an exit,
    # so that the clean-up below still runs.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    launch_link = let_the_window_in(cfg["port"])
    pipeline.boot()
    log.info("http://127.0.0.1:%s", cfg["port"])
    try:
        uvicorn.run(app, host="127.0.0.1", port=cfg["port"], log_level="warning",
                    access_log=False, timeout_graceful_shutdown=3, log_config=None)
    finally:
        if launch_link:
            launch_link.unlink(missing_ok=True)
        instance.release()


if __name__ == "__main__":
    main()
