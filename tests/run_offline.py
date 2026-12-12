"""Offline test runner: only loopback sockets, no real credentials, project-local temp files."""
import ipaddress
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
os.chdir(root)
sys.dont_write_bytecode = True
for key in list(os.environ):
    if key.startswith(("OPENROUTER_", "COINGECKO_", "LIQUIDITY_")):
        os.environ.pop(key)
os.environ["RUN_LIVE_API_TESTS"] = "0"
temp = root / ".test-tmp"
temp.mkdir(exist_ok=True)
tempfile.tempdir = str(temp)
blocked = []

def allowed(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

original_connect = socket.socket.connect
original_connect_ex = socket.socket.connect_ex
original_resolve = socket.getaddrinfo

def guard_connect(sock, address):
    if not isinstance(address, tuple) or not allowed(address[0]):
        blocked.append("connect")
        raise RuntimeError("External networking forbidden by offline test runner")
    return original_connect(sock, address)

def guard_connect_ex(sock, address):
    if not isinstance(address, tuple) or not allowed(address[0]):
        blocked.append("connect_ex")
        raise RuntimeError("External networking forbidden by offline test runner")
    return original_connect_ex(sock, address)

def guard_resolve(host, *args, **kwargs):
    if not allowed(host):
        blocked.append("resolve")
        raise RuntimeError("External DNS forbidden by offline test runner")
    return original_resolve(host, *args, **kwargs)

socket.socket.connect = guard_connect
socket.socket.connect_ex = guard_connect_ex
socket.getaddrinfo = guard_resolve
suite = unittest.defaultTestLoader.discover(str(root / "tests"), pattern="test*.py")
result = unittest.TextTestRunner(verbosity=1).run(suite)
print("External network attempts blocked:", len(blocked))
raise SystemExit(0 if result.wasSuccessful() and not blocked else 1)
