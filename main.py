import os
import signal
import socket
import sys
import threading
import time

from app import access, config, localization
from app.logging_setup import remove_old_logs, setup


def from_the_shell():
    """A desktop shell sends a one-time launch code and a value to answer its
    health check with, down a pipe: not on the command line or in the
    environment, where other programs could look, and never in a file."""
    if os.environ.get("MC_OPEN_CODE_STDIN") != "1":
        return False
    access.add_code(sys.stdin.readline().strip())
    access.set_instance(sys.stdin.readline().strip())
    return True


def show_link(port, link_file):
    """Run from source: show the one-time link in the terminal, or put it in a
    file only you can read when there is no terminal."""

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
        return
    link_file.unlink(missing_ok=True)
    with os.fdopen(os.open(link_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        handle.write(link() + "\n")
    print(localization.message("open_link_file") % link_file, flush=True)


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
    desktop = from_the_shell()
    link_file = config.DATA_DIR / "open-link.txt"

    def remove_link_and_end(signum, _frame):
        # After shutting down, uvicorn raises the signal again and the default
        # action ends the process before the clean-up below. Take the link file
        # away first, then end the same way.
        link_file.unlink(missing_ok=True)
        signal.signal(signum, signal.SIG_DFL)
        signal.raise_signal(signum)

    if not desktop:
        signal.signal(signal.SIGTERM, remove_link_and_end)
    pipeline.boot()
    log.info("http://127.0.0.1:%s", cfg["port"])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=cfg["port"], log_level="warning",
                                           access_log=False, timeout_graceful_shutdown=3, log_config=None))

    def announce():
        # Only once the port is ours: a link followed earlier could reach
        # another program that took the port first.
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        show_link(cfg["port"], link_file)

    if not desktop:
        threading.Thread(target=announce, daemon=True).start()
    try:
        server.run()
    finally:
        link_file.unlink(missing_ok=True)
        instance.release()


if __name__ == "__main__":
    main()
