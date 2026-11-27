"""Fail-fast checks for deploy/.env before Docker or ACME is touched."""
import ipaddress
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".env"


def values(path: Path) -> dict[str, str]:
    out = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip()
    return out


def check(path: Path = ENV) -> list[str]:
    problems = []
    if not path.exists():
        return [f"missing {path.name}: copy .env.example to .env"]
    env = values(path)
    domain = env.get("CANDLECAST_DOMAIN", "").lower().rstrip(".")
    if not re.fullmatch(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain):
        problems.append("CANDLECAST_DOMAIN must be one public DNS hostname with no scheme, port or path")
    if domain.endswith("example.com"):
        problems.append("replace the example domain with the real production hostname")
    try:
        ipaddress.ip_address(domain)
        problems.append("use a DNS hostname, not an IP address")
    except ValueError:
        pass
    email = env.get("ACME_EMAIL", "")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or email.endswith("@example.com"):
        problems.append("ACME_EMAIL must be the real certificate-contact email")
    forbidden = {key for key in env if any(word in key for word in ("PASSWORD", "SECRET", "API_KEY", "TOKEN"))}
    if forbidden:
        problems.append("do not store application secrets in .env: " + ", ".join(sorted(forbidden)))
    for name in ("Dockerfile", "compose.yml", "Caddyfile"):
        if not (ROOT / name).is_file():
            problems.append(f"missing deployment file {name}")
    return problems


if __name__ == "__main__":
    found = check(Path(sys.argv[1]) if len(sys.argv) > 1 else ENV)
    if found:
        print("Preflight failed:\n- " + "\n- ".join(found))
        raise SystemExit(1)
    print("Preflight passed: domain/email shape is valid and no secret-like env keys were found.")
