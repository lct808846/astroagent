"""Sandbox display regression; persisted text must not contain raw NUL bytes."""

import base64
import hashlib
from types import SimpleNamespace
from unittest.mock import patch

from astroagent.sandbox_service import SandboxService


def test_console_escapes_nul_without_changing_file_bytes_or_execution_status():
    raw = b"%PDF-1.7\x00binary"
    expected_hash = hashlib.sha256(raw).hexdigest()
    sandbox = SandboxService(SimpleNamespace(), SimpleNamespace())
    reply = {
        "stdout": "中文项目符号后\x00仍可复制",
        "stderr": "stderr\x00diagnostic",
        "status": {"exit_code": 0},
        "files": {"report.pdf": {"base64": base64.b64encode(raw).decode()}},
    }
    with patch("astroagent.sandbox_service._call_executor", return_value=reply):
        result = sandbox.execute_tool(
            "sandbox_execute",
            {"language": "python", "code": "print('demo')", "save_outputs": False},
            project_id=None,
            conversation_id="demo",
            run_id=None,
            step_id=None,
        )
    assert result["status"] == "success"
    assert result["stdout"] == "中文项目符号后␀仍可复制"
    assert result["stderr"] == "stderr␀diagnostic"
    assert result["outputs"][0]["sha256"] == expected_hash
    assert result["outputs"][0]["size_bytes"] == len(raw)
