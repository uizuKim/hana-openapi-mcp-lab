"""Generate single-run engine grants. Keep each private input pipe with its owner."""

import hashlib
import json
import re
import secrets

PERMISSIONS = frozenset(("read", "order", "fills", "account", "stop"))


class EngineGrants:
    """One independent token for each local client. Instantiate again on restart."""

    def __init__(self, permissions):
        if not isinstance(permissions, dict) or not 1 <= len(permissions) <= 64:
            raise ValueError("invalid_grants")
        self._tokens = {}
        clients = []
        for name, roles in permissions.items():
            if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", name)
                    or not isinstance(roles, (tuple, list, set, frozenset)) or not roles
                    or not all(isinstance(role, str) and role in PERMISSIONS for role in roles)
                    or len(set(roles)) != len(roles) or ("account" in roles and "fills" not in roles)):
                raise ValueError("invalid_grants")
            token = secrets.token_hex(32).encode("ascii")
            self._tokens[name] = token
            clients.append(dict(name=name, token_sha256=hashlib.sha256(token).hexdigest(),
                                permissions=sorted(roles)))
        self.start_input = json.dumps({"clients": clients}, separators=(",", ":")).encode() + b"\n"

    def cli_input(self, name, body=b""):
        """For --auth-stdin, followed by the original optional --body - or --batch -."""
        return self._tokens[name] + b"\n" + body

    def authenticate(self, name, pipe):
        """Authorize a fresh binary, bidirectional IPC file before sending a command."""
        packet = b'{"op":"auth","token":"' + self._tokens[name] + b'"}\n'
        if pipe.write(packet) != len(packet):
            raise ConnectionError("engine_disconnected")
        pipe.flush()
        if json.loads(pipe.readline(1024)) != {"ok": True, "event": "authorized"}:
            raise PermissionError("permission_denied")
