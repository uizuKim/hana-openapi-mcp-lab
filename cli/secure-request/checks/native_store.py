"""Opt-in interop check on an unlocked OS vault, using one throwaway profile."""

import argparse
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from auth import KST, Manager
from limits import Limits
from protocol import TOKEN_PATH, sha256
from vault import Vault


def check(binary):
    name = "check-" + secrets.token_hex(16)
    key, secret, sample = [secrets.token_hex(20) for _ in range(3)]
    names = ["p-" + name, "p-" + name + ".010", "t-" + sha256(key.encode())]
    vault = Vault()
    if any(vault.read(n) is not None for n in names):
        raise RuntimeError("Name collision")

    def offline(path, values, form):
        assert path == TOKEN_PATH
        stamp = datetime.fromtimestamp(int(time.time()) + 86400, KST)
        return 200, dict(
            access_token=sample,
            token_type="Bearer",
            scope="login",
            expires_in=86400,
            expires_date=stamp.strftime("%Y-%m-%d %H:%M:%S"),
        )

    with tempfile.TemporaryDirectory() as directory:
        home = "USERPROFILE" if os.name == "nt" else "HOME"
        env = dict(os.environ, **{home: directory})
        limits = Limits(Path(directory) / ".hana-secure-v1")
        cli = Manager(name, vault, limits, offline)

        def rust(*args):
            proc = subprocess.run(
                [str(binary), "--profile", name, *args],
                env=env,
                capture_output=True,
                timeout=60,
            )
            assert not proc.stderr and proc.returncode == 0
            assert all(v.encode() not in proc.stdout for v in (key, secret, sample))
            return json.loads(proc.stdout)

        try:
            vault.write(
                "p-" + name, {"v": 1, "client_id": key, "client_secret": secret}
            )
            assert rust("status")["migration_required"]
            assert rust("migrate", "--product", "010", "--yes")["migrated"]
            assert vault.read("p-" + name) is None
            summary = rust("status")
            assert not summary["migration_required"]
            assert [a["configured"] for a in summary["accounts"]] == [
                True,
                False,
                False,
            ]
            assert rust("status", "--product", "010")["token"] == "missing"
            expected = cli.token()
            status = rust("status", "--product", "010")
            assert (
                status["token"] == "valid"
                and status["expires_at"] == expected["expires_at"]
            )
            assert rust("forget", "--product", "010", "--yes")["forgotten"]
            assert all(vault.read(n) is None for n in names)
            for f in limits.root.iterdir():
                assert all(
                    v.encode() not in f.read_bytes() for v in (key, secret, sample)
                )
        finally:
            for n in names:
                if vault.read(n) is not None:
                    vault.delete(n)
    print(
        "Temporary credential and token shared, metadata matched, both entries removed"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("rust", type=Path)
    check(parser.parse_args().rust.resolve())
