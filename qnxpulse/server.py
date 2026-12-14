"""Local web dashboard for QNXPulse.

A ``ThreadingHTTPServer`` with a tiny JSON API and three static assets.  No
framework, no build step, no external CDN: the dashboard works offline on any
machine with Python 3.9+.

Project ids are resolved against a fixed table built at start-up, so a request
can never walk outside the repository (no path traversal through the API).
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import buildfile as B
from . import report as REP
from . import rules as R
from . import scanner as SC
from . import validate as V

WEB_DIR = Path(__file__).parent / "web"


class ProjectRegistry:
    """Maps a stable project id to a directory inside the repository."""

    def __init__(self, root: Path, extra: list[Path] | None = None) -> None:
        self.root = root.resolve()
        self._projects: dict[str, Path] = {".": self.root}
        examples = self.root / "examples"
        if examples.is_dir():
            for child in sorted(examples.iterdir()):
                if child.is_dir() and not child.name.startswith("."):
                    self._projects[f"examples/{child.name}"] = child.resolve()
        for path in extra or []:
            resolved = Path(path).resolve()
            if resolved.is_dir():
                self._projects[resolved.name] = resolved

    def ids(self) -> list[str]:
        return list(self._projects)

    def get(self, project_id: str) -> Path | None:
        return self._projects.get(project_id)

    def describe(self) -> list[dict]:
        out = []
        for name, path in self._projects.items():
            label = "QNXPulse itself" if name == "." else name.split("/", 1)[-1]
            out.append({"id": name, "label": label, "path": str(path)})
        return out


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "QNXPulse/1.0"
    registry: ProjectRegistry
    cache: dict[str, dict]
    codelab_path: Path
    version: str

    # -- helpers ---------------------------------------------------------
    def log_message(self, fmt: str, *args: Any) -> None:  # keep the console calm
        if str(self.path).startswith("/api/"):
            return
        super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _error(self, status: int, code: str, message: str) -> None:
        self._json({"ok": False, "code": code, "message": message}, status)

    def _scan(self, project_id: str, refresh: bool = False) -> dict:
        if not refresh and project_id in self.cache:
            return self.cache[project_id]
        path = self.registry.get(project_id)
        if path is None:
            raise KeyError(project_id)
        result = SC.scan_project(path)
        result["project"]["id"] = project_id
        self.cache[project_id] = result
        return result

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        route = parsed.path

        if route in ("/", "/index.html"):
            return self._serve_index(query)
        if route == "/static/style.css":
            return self._serve_asset("style.css", "text/css; charset=utf-8")
        if route == "/static/app.js":
            return self._serve_asset("app.js", "application/javascript; charset=utf-8")
        if route == "/favicon.ico":
            return self._send(200, _FAVICON, "image/svg+xml")

        if route == "/api/meta":
            return self._json({
                "ok": True,
                "version": self.version,
                "target": "QNX SDP 8.0",
                "rules": len(R.ALL_RULES),
                "projects": self.registry.describe(),
                "demo": query.get("demo", ["0"])[0] == "1",
            })
        if route == "/api/rules":
            return self._json({"ok": True, "rules": R.rule_table()})
        if route == "/api/scan":
            project_id = query.get("project", ["."])[0]
            try:
                return self._json({"ok": True, "report": self._scan(project_id, "refresh" in query)})
            except KeyError:
                return self._error(404, "unknown_project", f"unknown project '{project_id}'")
        if route == "/api/buildfile":
            return self._buildfile(query)
        if route == "/api/validate":
            project_id = query.get("project", ["."])[0]
            path = self.registry.get(project_id)
            if path is None:
                return self._error(404, "unknown_project", f"unknown project '{project_id}'")
            return self._json({"ok": True, "validation": V.validate_project(path)})
        if route == "/api/compare":
            return self._compare(query)
        if route == "/api/codelab":
            try:
                text = self.codelab_path.read_text(encoding="utf-8")
            except OSError:
                return self._error(404, "no_codelab", "codelab not found")
            return self._json({"ok": True, "markdown": text})
        if route == "/api/report":
            project_id = query.get("project", ["."])[0]
            try:
                report = self._scan(project_id)
            except KeyError:
                return self._error(404, "unknown_project", f"unknown project '{project_id}'")
            return self._send(200, REP.render_html(report).encode("utf-8"), "text/html; charset=utf-8")
        return self._error(404, "not_found", f"no route for {route}")

    # -- route implementations -------------------------------------------
    def _serve_index(self, query: dict) -> None:
        index = WEB_DIR / "index.html"
        if not index.is_file():
            return self._error(500, "missing_ui", "dashboard assets are missing")
        text = index.read_text(encoding="utf-8")
        text = text.replace("__VERSION__", self.version)
        text = text.replace("__PROJECTS__", json.dumps(self.registry.describe(), ensure_ascii=False))
        text = text.replace("__DEMO__", "true" if query.get("demo", ["0"])[0] == "1" else "false")
        return self._send(200, text.encode("utf-8"), "text/html; charset=utf-8")

    def _serve_asset(self, name: str, content_type: str) -> None:
        path = WEB_DIR / name
        if not path.is_file():
            return self._error(404, "missing_asset", name)
        return self._send(200, path.read_bytes(), content_type)

    def _buildfile(self, query: dict) -> None:
        project_id = query.get("project", ["."])[0]
        root = self.registry.get(project_id)
        if root is None:
            return self._error(404, "unknown_project", f"unknown project '{project_id}'")
        arch = query.get("arch", ["aarch64le"])[0]
        profile = query.get("profile", ["qemu-aarch64"])[0]
        if arch not in B.QCC_TARGETS:
            return self._error(400, "bad_arch", f"unsupported arch '{arch}'")
        if profile not in B.PROFILES:
            profile = next((k for k, v in B.PROFILES.items() if v["arch"] == arch), "qemu-aarch64")
        with_secpol = query.get("secpol", ["1"])[0] != "0"
        instrumented = query.get("instrument", ["0"])[0] == "1"
        name = query.get("name", [None])[0]

        spec = B.infer_spec(
            root, name=name, arch=arch, profile=profile,
            instrumented=instrumented, with_secpol=with_secpol,
        )
        files = {
            "buildfile": B.render_buildfile(spec),
            "toolchain": B.render_toolchain(spec.arch),
            "script": B.render_build_script(spec),
        }
        if with_secpol:
            files["secpol"] = B.render_secpol(spec)
        validation = V.validate_buildfile_text(
            files["buildfile"], path=f"images/{spec.name}.build",
            policy_text=files.get("secpol"),
        )
        toolchain_validation = V.validate_toolchain_text(
            files["toolchain"], path="cmake/qnx800-toolchain.cmake")
        policy_validation = (V.validate_secpol_text(files["secpol"], path=f"secpol/{spec.name}.pol")
                             if "secpol" in files else None)
        return self._json({
            "ok": True,
            "spec": {
                "name": spec.name,
                "arch": spec.arch,
                "profile": spec.profile,
                "startup": spec.resolved_startup(),
                "services": [
                    {"binary": s.binary, "path": s.path, "type": s.type_name, "uid": s.uid}
                    for s in spec.services
                ],
            },
            "files": files,
            "validation": {
                "buildfile": validation,
                "toolchain": toolchain_validation,
                "secpol": policy_validation,
            },
        })

    def _compare(self, query: dict) -> None:
        before_id = query.get("before", ["examples/legacy-linux-daemon"])[0]
        after_id = query.get("after", ["examples/legacy-linux-daemon-qnx"])[0]
        try:
            before = self._scan(before_id)
            after = self._scan(after_id)
        except KeyError as error:
            return self._error(404, "unknown_project", f"unknown project '{error.args[0]}'")
        rules_fixed = sorted(
            {f["rule"] for f in before["findings"]} - {f["rule"] for f in after["findings"]}
        )
        return self._json({
            "ok": True,
            "before": {
                "id": before_id,
                "score": before["score"],
                "summary": before["summary"],
                "findings": len(before["findings"]),
            },
            "after": {
                "id": after_id,
                "score": after["score"],
                "summary": after["summary"],
                "findings": len(after["findings"]),
            },
            "delta": after["score"]["total"] - before["score"]["total"],
            "rules_fixed": rules_fixed,
        })

    def do_POST(self) -> None:  # noqa: N802
        return self._error(405, "read_only", "the dashboard API is read-only")


_FAVICON = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    b'<rect width="64" height="64" rx="14" fill="#0b1218"/>'
    b'<path d="M14 40 L26 22 L38 40 L50 22" fill="none" stroke="#3ddc97" stroke-width="6" '
    b'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)


def make_server(
    root: str | Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8787,
    extra_projects: list[str] | None = None,
    codelab: str | Path | None = None,
) -> ThreadingHTTPServer:
    root_path = Path(root).resolve()
    registry = ProjectRegistry(root_path, [Path(p) for p in (extra_projects or [])])
    codelab_path = Path(codelab).resolve() if codelab else root_path / "codelab" / "README.md"

    handler = type(
        "BoundDashboardHandler",
        (DashboardHandler,),
        {
            "registry": registry,
            "cache": {},
            "codelab_path": codelab_path,
            "version": SC.VERSION,
        },
    )
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def serve(root: str | Path, *, host: str = "127.0.0.1", port: int = 8787,
          extra_projects: list[str] | None = None, codelab: str | Path | None = None) -> None:
    server = make_server(root, host=host, port=port, extra_projects=extra_projects, codelab=codelab)
    actual_port = server.server_address[1]
    print(f"QNXPulse dashboard: http://{host}:{actual_port}/")
    print(f"  demo mode:        http://{host}:{actual_port}/?demo=1")
    print("  Ctrl-C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
