import sys
import threading
import webbrowser
from urllib.request import urlopen

import uvicorn

from fandazi.app import create_app
from fandazi.db import Config

if __name__ == "__main__":
    cfg = Config.load()
    if cfg.local and "--open" in sys.argv:
        try:
            with urlopen(cfg.base + "/health", timeout=1) as reply:
                if reply.status == 200:
                    webbrowser.open(cfg.base)
                    sys.exit(0)
        except OSError:
            pass
        threading.Timer(1.5, webbrowser.open, args=[cfg.base]).start()
    print("饭搭子   " + cfg.base, flush=True)
    uvicorn.run(
        create_app(cfg),
        host="127.0.0.1" if cfg.local else "0.0.0.0",
        port=8765,
        access_log=False,
        log_level="warning",
        proxy_headers=False,
    )
