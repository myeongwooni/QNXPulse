"""QNXPulse — QNX SDP 8.0 readiness analysis and porting toolkit.

Public API::

    from qnxpulse import scan_project
    report = scan_project("path/to/project")
    report["score"]["total"]      # 0-100
"""

from .scanner import VERSION, scan_project  # noqa: F401

__all__ = ["scan_project", "VERSION"]
__version__ = VERSION
