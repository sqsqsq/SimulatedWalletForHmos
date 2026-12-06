"""Test-only child-Python hook that forwards eligible node invocations to the parent worker's node_host."""
from __future__ import annotations

import codecs
import json
import locale
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

_ADDR = os.environ.get("STORY_TEST_NODE_HOST_ADDR", "")
_TOKEN = os.environ.get("STORY_TEST_NODE_HOST_TOKEN", "")
_DEPTH = int(os.environ.get("STORY_TEST_NODE_HOST_DEPTH", "0") or "0")
_ENABLED = bool(_ADDR and _TOKEN and os.environ.get("STORY_TEST_NODE_HOST", "1") != "0")

if _ENABLED:
    _real_run = subprocess.run
    _FREE_STREAMS = (None, subprocess.PIPE, subprocess.STDOUT, subprocess.DEVNULL)
    _STRIP_ENV = frozenset({"STORY_TEST_NODE_HOST_ADDR", "STORY_TEST_NODE_HOST_TOKEN", "STORY_TEST_NODE_HOST_DEPTH"})
    _INJECT_DIR = str(Path(__file__).resolve().parent)

    def _text_mode(kwargs: dict) -> bool:
        return bool(kwargs.get("text") or kwargs.get("universal_newlines") or kwargs.get("encoding") or kwargs.get("errors"))

    def _encoding(kwargs: dict) -> str:
        return kwargs.get("encoding") or ("utf-8" if sys.flags.utf8_mode else locale.getencoding())

    def _decodable(kwargs: dict) -> bool:
        if not _text_mode(kwargs):
            return True
        try:
            utf8 = codecs.lookup(_encoding(kwargs)).name == "utf-8"
        except LookupError:
            return False
        return utf8 or (kwargs.get("errors") or "strict") != "strict"

    def _clean_env(raw_env: dict) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, v in raw_env.items():
            ks = str(k)
            if ks in _STRIP_ENV:
                continue
            if ks == "PYTHONPATH":
                parts = [p for p in str(v).split(os.pathsep) if p and os.path.normcase(p) != os.path.normcase(_INJECT_DIR)]
                if parts:
                    out[ks] = os.pathsep.join(parts)
                continue
            out[ks] = str(v)
        return out

    def _request(args, kwargs: dict) -> dict | None:
        if not isinstance(args, (list, tuple)) or len(args) < 2:
            return None
        if Path(str(args[0])).name.lower() not in ("node", "node.exe"):
            return None
        if kwargs.get("input") is not None or kwargs.get("stdin") is not None or kwargs.get("shell"):
            return None
        if kwargs.get("stdout") not in _FREE_STREAMS or kwargs.get("stderr") not in _FREE_STREAMS:
            return None
        env = kwargs.get("env")
        if env is not None and env.get("NODE_OPTIONS") != os.environ.get("NODE_OPTIONS"):
            return None
        if not _decodable(kwargs):
            return None
        a = [str(x) for x in args]
        if a[1] == "--input-type=module" and len(a) >= 4 and a[2] == "-e":
            rest = a[4:]
            if rest[:1] == ["--"]:
                rest = rest[1:]
            req = {"kind": "eval", "source": a[3], "argv": rest}
        elif a[1].startswith("-") or not a[1].endswith(".mjs") or "node_modules" in a[1].replace("\\", "/"):
            return None
        else:
            req = {"kind": "script", "argv": a[1:]}
        req["cwd"] = str(kwargs.get("cwd") or os.getcwd())
        req["env"] = _clean_env(env if env is not None else os.environ)
        return req

    def _completed(args, kwargs: dict, got: dict) -> subprocess.CompletedProcess:
        text = _text_mode(kwargs)
        out, err = got["stdout"], got["stderr"]
        so, se = kwargs.get("stdout"), kwargs.get("stderr")
        if kwargs.get("capture_output"):
            so = se = subprocess.PIPE
        if se == subprocess.STDOUT:
            out, err, se = out + err, "", None
            so = so if so is not None else subprocess.PIPE
        if text:
            encoding, errors = _encoding(kwargs), kwargs.get("errors") or "strict"

            def conv(s: str) -> str:
                return s.encode("utf-8").decode(encoding, errors).replace("\r\n", "\n").replace("\r", "\n")
        else:
            def conv(s: str) -> bytes:
                return s.encode("utf-8")
        stdout = conv(out) if so == subprocess.PIPE else None
        stderr = conv(err) if se == subprocess.PIPE else None
        if so is None and out:
            sys.stdout.write(out)
        if se is None and err:
            sys.stderr.write(err)
        proc = subprocess.CompletedProcess(args, got["returncode"], stdout, stderr)
        if kwargs.get("check") and proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, args, stdout, stderr)
        return proc

    def _ask_proxy(req: dict, timeout: float | None) -> dict:
        host, port_s = _ADDR.rsplit(":", 1)
        payload = json.dumps({"token": _TOKEN, "depth": _DEPTH, "request": req, "timeout": timeout}, ensure_ascii=False) + "\n"
        sock_timeout = (timeout + 5.0) if timeout is not None else 605.0
        with socket.create_connection((host, int(port_s)), timeout=sock_timeout) as sock:
            sock.sendall(payload.encode("utf-8"))
            line = sock.makefile("r", encoding="utf-8", errors="replace").readline()
        if not line:
            raise RuntimeError("empty response from node_host proxy")
        return json.loads(line)

    def _proxied_run(args, *popenargs, **kwargs):
        req = None if popenargs else _request(args, kwargs)
        if req is None or threading.current_thread() is not threading.main_thread():
            return _real_run(args, *popenargs, **kwargs)
        timeout = kwargs.get("timeout")
        try:
            got = _ask_proxy(req, timeout)
        except Exception:  # noqa: BLE001 —— 连接或协议异常回退真实进程，不改被测行为
            return _real_run(args, *popenargs, **kwargs)
        if got.get("error") == "timeout":
            raise subprocess.TimeoutExpired(args, timeout or 600)
        if "returncode" not in got:
            return _real_run(args, *popenargs, **kwargs)
        return _completed(args, kwargs, got)

    subprocess.run = _proxied_run
