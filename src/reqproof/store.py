"""File-based workspace state under ``.reqproof/`` (no database required).

Layout::

    .reqproof/
      spec.json              current specification (source of truth for IDs)
      SPEC.md                human-readable rendering
      evidence.json          latest verification evidence
      EVIDENCE.md
      runs/<run-id>/...      immutable history of every analyze / verify run
"""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from pathlib import Path

from .config import STATE_DIRNAME
from .models import Evidence, Spec
from .report import evidence_markdown, spec_markdown


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / STATE_DIRNAME

    # paths
    @property
    def spec_path(self) -> Path:
        return self.dir / "spec.json"

    @property
    def evidence_path(self) -> Path:
        return self.dir / "evidence.json"

    def ensure(self) -> None:
        (self.dir / "runs").mkdir(parents=True, exist_ok=True)
        gitignore = self.dir / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(
                "# Run history is local; commit spec.json, SPEC.md and evidence files.\nruns/\n",
                encoding="utf-8",
            )

    # spec
    def load_spec(self) -> Spec | None:
        if not self.spec_path.is_file():
            return None
        return Spec.model_validate_json(self.spec_path.read_text(encoding="utf-8"))

    def save_spec(self, spec: Spec, kind: str = "analyze") -> str:
        self.ensure()
        self.spec_path.write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        (self.dir / "SPEC.md").write_text(spec_markdown(spec), encoding="utf-8")
        run_id = self._new_run_id(kind)
        run = self.dir / "runs" / run_id
        run.mkdir(parents=True)
        (run / "spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
        return run_id

    # evidence
    def load_evidence(self) -> Evidence | None:
        if not self.evidence_path.is_file():
            return None
        return Evidence.model_validate_json(self.evidence_path.read_text(encoding="utf-8"))

    def save_evidence(self, ev: Evidence) -> str:
        self.ensure()
        self.evidence_path.write_text(ev.model_dump_json(indent=2), encoding="utf-8")
        (self.dir / "EVIDENCE.md").write_text(evidence_markdown(ev), encoding="utf-8")
        run_id = self._new_run_id("verify")
        run = self.dir / "runs" / run_id
        run.mkdir(parents=True)
        (run / "evidence.json").write_text(ev.model_dump_json(indent=2), encoding="utf-8")
        return run_id

    # history
    def runs(self) -> list[dict[str, str]]:
        base = self.dir / "runs"
        if not base.is_dir():
            return []
        out = []
        for d in sorted(base.iterdir(), reverse=True):
            if not d.is_dir():
                continue
            kind = "verify" if (d / "evidence.json").exists() else "analyze"
            summary: dict[str, str] = {"id": d.name, "kind": kind}
            try:
                if kind == "verify":
                    data = json.loads((d / "evidence.json").read_text(encoding="utf-8"))
                    summary["verdict"] = data.get("verdict", "")
                else:
                    data = json.loads((d / "spec.json").read_text(encoding="utf-8"))
                    summary["verdict"] = (data.get("quality") or {}).get("verdict", "")
            except (OSError, ValueError):
                summary["verdict"] = "unreadable"
            out.append(summary)
        return out

    def load_run(self, run_id: str) -> dict[str, object]:
        if not run_id or "/" in run_id or "\\" in run_id or run_id.startswith("."):
            raise ValueError("invalid run id")
        d = self.dir / "runs" / run_id
        if not d.is_dir():
            raise FileNotFoundError(run_id)
        result: dict[str, object] = {"id": run_id}
        for name in ("spec.json", "evidence.json"):
            if (d / name).exists():
                result[name.removesuffix(".json")] = json.loads((d / name).read_text(encoding="utf-8"))
        return result

    @staticmethod
    def _new_run_id(kind: str) -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return f"{stamp}-{kind}-{secrets.token_hex(3)}"
