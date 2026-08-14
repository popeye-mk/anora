"""Routine manager for Anora smart-home integration.

Defines named routines (sequences of smart-home steps) that can be
created, listed, deleted, and executed.  Persists to JSON via atomic
writes.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anora_core.utils import load_json, save_json

logger = logging.getLogger(__name__)


@dataclass
class RoutineStep:
    """Single step inside a routine.

    Attributes:
        action: Short verb describing the operation,
            e.g. ``"turn_off"``, ``"lock"``, ``"set_temperature"``.
        target: Device or entity identifier,
            e.g. ``"light.living_room"``, ``"lock.front_door"``.
        params: Optional extra parameters for the action,
            e.g. ``{"temperature": 18}``.
    """

    action: str
    target: str
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Routine:
    """Named sequence of smart-home steps."""

    name: str
    steps: List[RoutineStep] = field(default_factory=list)


class RoutineManager:
    """Manage named routines backed by a JSON file.

    Args:
        filepath: Path (relative to data dir or absolute) to the
            JSON persistence file, e.g.
            ``"data/runtime/routines.json"``.
    """

    def __init__(self, filepath: str) -> None:
        self._filepath = filepath
        self._routines: Dict[str, Routine] = {}
        self._load()

    # ── public API ────────────────────────────────────────────────

    def create(self, name: str, steps: List[Dict[str, Any]]) -> Routine:
        """Create (or overwrite) a routine.

        Args:
            name: Human-friendly routine name (stored lower-cased).
            steps: List of dicts, each with keys ``action``, ``target``,
                and optionally ``params``.

        Returns:
            The created :class:`Routine`.

        Raises:
            ValueError: If *name* is empty or *steps* is empty.
        """
        if not name or not name.strip():
            raise ValueError("Routine name must not be empty")
        if not steps:
            raise ValueError("Routine must have at least one step")

        key = name.strip().lower()
        parsed_steps = [
            RoutineStep(
                action=s["action"],
                target=s["target"],
                params=s.get("params", {}),
            )
            for s in steps
        ]
        routine = Routine(name=key, steps=parsed_steps)
        self._routines[key] = routine
        self._save()
        logger.info("Created routine %r with %d step(s)", key, len(parsed_steps))
        return routine

    def run(
        self,
        name: str,
        dispatch_fn: Callable[[RoutineStep], Any],
    ) -> List[Dict[str, Any]]:
        """Execute a routine by dispatching each step sequentially.

        Args:
            name: Routine name (case-insensitive).
            dispatch_fn: Callback invoked for every step.  Receives a
                :class:`RoutineStep` and may return an arbitrary result.
                If it raises, the error is captured and execution
                continues with the next step.

        Returns:
            A list of result dicts, one per step:
            ``{"step": <step_dict>, "ok": bool, "result": ...,
            "error": ...}``.

        Raises:
            KeyError: If no routine with *name* exists.
        """
        key = name.strip().lower()
        routine = self._routines.get(key)
        if routine is None:
            raise KeyError(f"Routine {name!r} not found")

        results: List[Dict[str, Any]] = []
        for step in routine.steps:
            entry: Dict[str, Any] = {"step": asdict(step), "ok": False}
            try:
                entry["result"] = dispatch_fn(step)
                entry["ok"] = True
            except Exception as exc:
                entry["error"] = str(exc)
                logger.warning(
                    "Routine %r step %s/%s failed: %s",
                    key, step.action, step.target, exc,
                )
            results.append(entry)

        logger.info(
            "Routine %r executed: %d/%d steps succeeded",
            key,
            sum(1 for r in results if r["ok"]),
            len(results),
        )
        return results

    def list_all(self) -> List[Routine]:
        """Return every stored routine."""
        return list(self._routines.values())

    def get(self, name: str) -> Optional[Routine]:
        """Return a single routine by name, or ``None``."""
        return self._routines.get(name.strip().lower())

    def delete(self, name: str) -> bool:
        """Delete a routine. Returns ``True`` if it existed."""
        key = name.strip().lower()
        if key in self._routines:
            del self._routines[key]
            self._save()
            logger.info("Deleted routine %r", key)
            return True
        return False

    # ── persistence ───────────────────────────────────────────────

    def _load(self) -> None:
        raw: Dict[str, Any] = load_json(self._filepath, {"routines": []})
        for entry in raw.get("routines", []):
            try:
                name = entry["name"].strip().lower()
                steps = [
                    RoutineStep(
                        action=s["action"],
                        target=s["target"],
                        params=s.get("params", {}),
                    )
                    for s in entry.get("steps", [])
                ]
                self._routines[name] = Routine(name=name, steps=steps)
            except (KeyError, TypeError) as exc:
                logger.warning("Skipping corrupt routine entry: %s", exc)

    def _save(self) -> None:
        data = {
            "routines": [asdict(r) for r in self._routines.values()]
        }
        save_json(self._filepath, data)
