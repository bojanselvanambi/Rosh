"""Pinned standalone tools for x86-64 Linux / Ubuntu on WSL."""
from pathlib import Path
import hashlib
import platform
import subprocess
import zipfile

TOOLS = Path.home() / ".cache" / "flow-lab"
CLICKHOUSE = TOOLS / "usr/bin/clickhouse"
ZIG = TOOLS / "ziglang/zig"


def get(name, url, digest):
    package = TOOLS / name
    if not package.exists():
        subprocess.run(["curl", "-fLSs", "--retry", "2", "--max-time", "300",
                        "-o", str(package), url], check=True)
    with package.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != digest:
            package.unlink()
            raise ValueError("Checksum mismatch. Retry setup.")
    return package


def setup():
    if platform.machine() != "x86_64" or platform.system() != "Linux":
        raise RuntimeError("Use x86-64 Linux or WSL Ubuntu")
    TOOLS.mkdir(parents=True, exist_ok=True)
    if not ZIG.exists():
        print("Setting up Zig C++ compiler", flush=True)
        wheel = get("zig.whl", "https://files.pythonhosted.org/packages/9d/ef/"
                    "494f128ea7ec3345850bbd75d2cb7b987006fb5601c37543e8fa83e5e3d4/"
                    "ziglang-0.14.1-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl",
                    "6eb9d4d759b292c83810dbee2e9e8e3fbfbf01d864e6e9811bae711fd74e1c2f")
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(TOOLS)
        ZIG.chmod(0o755)
        wheel.unlink()
    if not CLICKHOUSE.exists():
        print("Setting up ClickHouse Local", flush=True)
        package = get("ch.deb", "https://packages.clickhouse.com/deb/pool/main/c/clickhouse/"
                      "clickhouse-common-static_26.12.11.7_amd64.deb",
                      "eb3bb1a8a6fe5f14a3da8857435c66b847d3ff75e9cc1806347fe2690a75531f")
        subprocess.run(["dpkg-deb", "-x", package, TOOLS], check=True)
        package.unlink()
    subprocess.run([ZIG, "version"], check=True)
    subprocess.run([CLICKHOUSE, "local", "-q", "SELECT version()"], check=True)


if __name__ == "__main__":
    setup()
