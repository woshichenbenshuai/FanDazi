"""Generate tenant-specific credentials on the deployment host, once."""

import base64
import os
import re
import secrets
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 2 or not re.fullmatch(
        r"(?=.{4,253}$)(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,63}", sys.argv[1]
    ):
        sys.exit(
            "请输入指向服务器的真实域名，例如 python3 init_deploy.py cook.example.org"
        )
    target = Path(__file__).resolve().parent / ".env"
    if target.exists():
        sys.exit("已有 .env，未覆盖。请在原文件中检查域名和密码。")
    with open(
        os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
        "w",
        encoding="utf8",
    ) as f:
        f.write("DOMAIN=" + sys.argv[1] + "\n")
        f.write("OWNER_PASSWORD=" + secrets.token_urlsafe(24) + "\n")
        f.write(
            "MASTER_KEY="
            + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
            + "\n"
        )
        f.write("POSTGRES_PASSWORD=" + secrets.token_urlsafe(32) + "\n")
    print("已生成 .env。请私下保存其中的 OWNER_PASSWORD 和主密钥，不要公开此文件。")


if __name__ == "__main__":
    main()
