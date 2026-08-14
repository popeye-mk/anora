"""Evolution Scheduler — runs Anora's nightly self-evolution cycle.

Triggers DiagnosisEngine + RepairEngine every night automatically at a
configured time (default 03:00). Generates an EvolutionReport that can
be read by the morning brief skill.

Example::

    scheduler = EvolutionScheduler(
        coordinator=evolution_coordinator,
        config_path="data/anora_config.json",
        speaker_cb=speaker.speak,
    )
    scheduler.start()

    # Manual trigger:
    report = scheduler.run_now()
    print(report.summary_text())

    # Graceful shutdown:
    scheduler.stop()

Config keys (anora_config.json):
    evolution_scheduler_enabled       – bool, default True
    evolution_schedule_hour            – int, default 3
    evolution_schedule_minute          – int, default 0
    evolution_max_issues_per_night     – int, default 10
    evolution_claude_budget_per_night  – int, default 5
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


def _project_root() -> str:
    """Repo root (parent of anora_core/) — never hardcode OS paths."""
    import os
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@dataclass
class EvolutionReport:
    """Summary of a nightly evolution cycle."""

    date: str = ""
    issues_found: int = 0
    issues_fixed_by_anora: int = 0
    issues_fixed_by_claude: int = 0
    issues_unresolved: int = 0
    new_skills_built: int = 0
    tests_before: int = 0
    tests_after: int = 0
    duration_seconds: float = 0.0
    fix_summaries: List[str] = field(default_factory=list)
    unresolved_details: List[str] = field(default_factory=list)
    quality_issues_found: int = 0
    quality_issues_fixed: int = 0
    cycle_skipped: bool = False
    skip_reason: str = ""

    def __post_init__(self):
        if not self.date:
            self.date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "EvolutionReport":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def summary_text(self, language: str = "en") -> str:
        """Human-readable summary of the report."""
        if self.cycle_skipped:
            return f"Evolution cycle skipped: {self.skip_reason}"

        if language == "nl":
            return self._summary_nl()
        elif language == "fr":
            return self._summary_fr()
        return self._summary_en()

    def _summary_en(self) -> str:
        lines = [f"Evolution report for {self.date}:"]
        lines.append(f"  Issues found: {self.issues_found}")
        if self.issues_found > 0:
            lines.append(f"  Fixed by Anora: {self.issues_fixed_by_anora}")
            if self.issues_fixed_by_claude > 0:
                lines.append(f"  Fixed by Claude: {self.issues_fixed_by_claude}")
            if self.issues_unresolved > 0:
                lines.append(f"  Unresolved: {self.issues_unresolved}")
        if self.quality_issues_found > 0:
            lines.append(f"  Quality issues: {self.quality_issues_found} found, {self.quality_issues_fixed} fixed")
        if self.new_skills_built > 0:
            lines.append(f"  New skills built: {self.new_skills_built}")
        lines.append(f"  Tests: {self.tests_before} → {self.tests_after}")
        lines.append(f"  Duration: {self.duration_seconds:.1f}s")
        if self.issues_found == 0:
            lines.append("  All healthy! Nothing to fix.")
        return "\n".join(lines)

    def _summary_nl(self) -> str:
        lines = [f"Evolutierapport voor {self.date}:"]
        if self.issues_found == 0:
            lines.append("  Vannacht waren er geen problemen. Alles werkt goed.")
        else:
            lines.append(f"  Problemen gevonden: {self.issues_found}")
            lines.append(f"  Zelf opgelost: {self.issues_fixed_by_anora}")
            if self.issues_fixed_by_claude > 0:
                lines.append(f"  Door Claude opgelost: {self.issues_fixed_by_claude}")
            if self.issues_unresolved > 0:
                lines.append(f"  Niet opgelost: {self.issues_unresolved}")
        lines.append(f"  Tests: {self.tests_before} → {self.tests_after}")
        lines.append(f"  Duur: {self.duration_seconds:.1f}s")
        return "\n".join(lines)

    def _summary_fr(self) -> str:
        lines = [f"Rapport d'évolution pour {self.date}:"]
        if self.issues_found == 0:
            lines.append("  Cette nuit, aucun problème. Tout fonctionne bien.")
        else:
            lines.append(f"  Problèmes trouvés: {self.issues_found}")
            lines.append(f"  Résolus par Anora: {self.issues_fixed_by_anora}")
            if self.issues_fixed_by_claude > 0:
                lines.append(f"  Résolus par Claude: {self.issues_fixed_by_claude}")
            if self.issues_unresolved > 0:
                lines.append(f"  Non résolus: {self.issues_unresolved}")
        lines.append(f"  Tests: {self.tests_before} → {self.tests_after}")
        lines.append(f"  Durée: {self.duration_seconds:.1f}s")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# EvolutionScheduler
# ---------------------------------------------------------------------------


class EvolutionScheduler:
    """Runs Anora's nightly self-evolution cycle on a schedule.

    Args:
        coordinator: EvolutionCoordinator instance (or any object with
            the required methods for diagnosis/repair).
        config_path: Path to anora_config.json.
        speaker_cb: Optional callback to speak results via Piper TTS.
        diagnosis_engine: Optional DiagnosisEngine override.
        repair_engine: Optional RepairEngine override.
        quality_tracker: Optional QualityTracker override.
    """

    def __init__(
        self,
        coordinator=None,
        config_path: str = "data/anora_config.json",
        speaker_cb: Optional[Callable[[str], None]] = None,
        diagnosis_engine=None,
        repair_engine=None,
        quality_tracker=None,
    ):
        self._coordinator = coordinator
        self._config_path = config_path
        self._speaker_cb = speaker_cb
        self._diagnosis_engine = diagnosis_engine
        self._repair_engine = repair_engine
        self._quality_tracker = quality_tracker
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._stop_event = threading.Event()
        self._last_report: Optional[EvolutionReport] = None
        self._reports_dir = "data/self_evolving/reports"

    # ------------------------------------------------------------------
    # Configuration helpers
    # ------------------------------------------------------------------

    def _load_config(self) -> Dict[str, Any]:
        """Load config from disk."""
        try:
            if os.path.isfile(self._config_path):
                with open(self._config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as exc:
            _log.warning("Failed to load config: %s", exc)
        return {}

    def _is_enabled(self) -> bool:
        """Check if scheduler is enabled in config."""
        cfg = self._load_config()
        return cfg.get("evolution_scheduler_enabled", True)

    def _get_schedule_hour(self) -> int:
        cfg = self._load_config()
        return int(cfg.get("evolution_schedule_hour", 3))

    def _get_schedule_minute(self) -> int:
        cfg = self._load_config()
        return int(cfg.get("evolution_schedule_minute", 0))

    def _get_max_issues(self) -> int:
        cfg = self._load_config()
        return int(cfg.get("evolution_max_issues_per_night", 10))

    def _get_claude_budget(self) -> int:
        cfg = self._load_config()
        return int(cfg.get("evolution_claude_budget_per_night", 5))

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start background scheduler thread."""
        if self._running:
            _log.warning("Scheduler already running")
            return

        if not self._is_enabled():
            _log.info("Evolution scheduler disabled by config")
            return

        self._running = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="EvolutionScheduler",
            daemon=True,
        )
        self._thread.start()
        _log.info("Evolution scheduler started (schedule: %02d:%02d)",
                   self._get_schedule_hour(), self._get_schedule_minute())

    def stop(self) -> None:
        """Stop scheduler gracefully."""
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        self._thread = None
        _log.info("Evolution scheduler stopped")

    @property
    def is_running(self) -> bool:
        return self._running

    # ------------------------------------------------------------------
    # Manual trigger
    # ------------------------------------------------------------------

    def run_now(self) -> EvolutionReport:
        """Trigger a cycle immediately (for testing / manual trigger)."""
        _log.info("Manual evolution cycle triggered")
        return self._run_cycle()

    # ------------------------------------------------------------------
    # Background loop
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        """Background thread: sleep until scheduled time, then run."""
        _log.info("Evolution scheduler loop started")
        while self._running and not self._stop_event.is_set():
            try:
                if self._should_run_tonight():
                    _log.info("Nightly evolution cycle starting")
                    report = self._run_cycle()
                    self._last_report = report
                    _log.info(
                        "Nightly cycle complete: %d found, %d fixed, %d unresolved",
                        report.issues_found,
                        report.issues_fixed_by_anora + report.issues_fixed_by_claude,
                        report.issues_unresolved,
                    )
                    if self._speaker_cb and report.issues_found > 0:
                        try:
                            self._speaker_cb(
                                f"Evolution cycle complete. "
                                f"Found {report.issues_found} issues, "
                                f"fixed {report.issues_fixed_by_anora + report.issues_fixed_by_claude}."
                            )
                        except Exception:
                            pass
            except Exception as exc:
                _log.error("Evolution scheduler error: %s", exc, exc_info=True)

            # Sleep for 60 seconds between checks
            self._stop_event.wait(timeout=60.0)

    def _should_run_tonight(self) -> bool:
        """Check if cycle should run (not already run today, correct time)."""
        now = datetime.now()
        target_hour = self._get_schedule_hour()
        target_minute = self._get_schedule_minute()

        # Check if we're within the target window (±2 minutes)
        if now.hour != target_hour:
            return False
        if abs(now.minute - target_minute) > 2:
            return False

        # Check if we already ran today
        today = now.strftime("%Y-%m-%d")
        last_report = self.get_last_report()
        if last_report and last_report.date == today:
            return False

        return True

    # ------------------------------------------------------------------
    # Core cycle
    # ------------------------------------------------------------------

    def _run_cycle(self) -> EvolutionReport:
        """Full cycle: diagnose → repair → report."""
        t0 = time.perf_counter()
        report = EvolutionReport()

        # Check if enabled
        if not self._is_enabled():
            report.cycle_skipped = True
            report.skip_reason = "scheduler disabled by config"
            return report

        max_issues = self._get_max_issues()
        claude_budget = self._get_claude_budget()
        claude_calls_used = 0

        try:
            # 1. Run diagnosis
            diagnosis_engine = self._get_diagnosis_engine()
            if diagnosis_engine is None:
                report.cycle_skipped = True
                report.skip_reason = "diagnosis engine not available"
                report.duration_seconds = time.perf_counter() - t0
                return report

            diagnosis_report = diagnosis_engine.run_full_check()
            issues = diagnosis_report.issues if hasattr(diagnosis_report, 'issues') else []

            # 2. Add quality issues if tracker available
            quality_tracker = self._get_quality_tracker()
            quality_issues = []
            if quality_tracker:
                try:
                    quality_issues = quality_tracker.generate_issues()
                    report.quality_issues_found = len(quality_issues)
                except Exception as exc:
                    _log.warning("Quality tracker failed: %s", exc)

            # Quality issues are handled separately below — don't
            # include them in the main repair loop to avoid double-repair.
            all_issues = list(issues)

            report.issues_found = len(issues) + len(quality_issues)

            # Limit diagnosis issues per night
            if len(all_issues) > max_issues:
                all_issues = all_issues[:max_issues]

            # 3. Get test count before
            try:
                from anora_core.self_evolving.test_runner import TestRunner
                runner = TestRunner(_project_root())
                pre_result = runner.count_tests()
                report.tests_before = pre_result
            except Exception:
                report.tests_before = 0

            # 4. Repair each issue
            repair_engine = self._get_repair_engine()
            if repair_engine and all_issues:
                for issue in all_issues:
                    try:
                        repair_result = repair_engine.repair_issue(issue)
                        if hasattr(repair_result, 'success') and repair_result.success:
                            model = getattr(repair_result, 'model_used', '')
                            if 'claude' in str(model).lower():
                                report.issues_fixed_by_claude += 1
                                claude_calls_used += 1
                            else:
                                report.issues_fixed_by_anora += 1
                            summary = getattr(issue, 'summary', str(issue))
                            report.fix_summaries.append(f"Fixed: {summary}")
                        else:
                            # Check if we should escalate to Claude
                            if claude_calls_used < claude_budget:
                                # Escalation would happen here via coordinator
                                pass
                            report.issues_unresolved += 1
                            summary = getattr(issue, 'summary', str(issue))
                            report.unresolved_details.append(f"Unresolved: {summary}")
                    except Exception as exc:
                        _log.warning("Repair failed for issue: %s", exc)
                        report.issues_unresolved += 1

            # Handle quality issue repairs
            if quality_issues and repair_engine:
                for qi in quality_issues[:max_issues]:
                    try:
                        repair_result = repair_engine.repair_issue(qi)
                        if hasattr(repair_result, 'success') and repair_result.success:
                            report.quality_issues_fixed += 1
                    except Exception:
                        pass

            # 5. Get test count after
            try:
                post_result = runner.count_tests()
                report.tests_after = post_result
            except Exception:
                report.tests_after = report.tests_before

        except Exception as exc:
            _log.error("Evolution cycle failed: %s", exc, exc_info=True)
            report.cycle_skipped = True
            report.skip_reason = f"cycle error: {exc}"

        report.duration_seconds = time.perf_counter() - t0

        # Save report to disk
        self._save_report(report)
        self._last_report = report

        return report

    # ------------------------------------------------------------------
    # Component accessors
    # ------------------------------------------------------------------

    def _get_diagnosis_engine(self):
        """Get or create DiagnosisEngine."""
        if self._diagnosis_engine:
            return self._diagnosis_engine
        try:
            from anora_core.self_evolving.diagnosis import DiagnosisEngine
            return DiagnosisEngine(_project_root(), run_tests=True)
        except Exception as exc:
            _log.error("Failed to create DiagnosisEngine: %s", exc)
            return None

    def _get_repair_engine(self):
        """Get or create RepairEngine."""
        if self._repair_engine:
            return self._repair_engine
        try:
            from anora_core.self_evolving.repair_engine import RepairEngine
            return RepairEngine(_project_root(), run_tests=True)
        except Exception as exc:
            _log.error("Failed to create RepairEngine: %s", exc)
            return None

    def _get_quality_tracker(self):
        """Get QualityTracker if available."""
        if self._quality_tracker:
            return self._quality_tracker
        try:
            from anora_core.self_evolving.quality_tracker import QualityTracker
            return QualityTracker()
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Report persistence
    # ------------------------------------------------------------------

    def _save_report(self, report: EvolutionReport) -> None:
        """Save report to data/self_evolving/reports/."""
        try:
            os.makedirs(self._reports_dir, exist_ok=True)
            filename = f"evolution_report_{report.date}.json"
            path = os.path.join(self._reports_dir, filename)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(report.to_dict(), f, indent=2, ensure_ascii=False)
            _log.info("Evolution report saved to %s", path)
        except Exception as exc:
            _log.warning("Failed to save evolution report: %s", exc)

    def get_last_report(self) -> Optional[EvolutionReport]:
        """Load last saved report from disk (or return cached)."""
        if self._last_report:
            return self._last_report

        try:
            os.makedirs(self._reports_dir, exist_ok=True)
            files = sorted(
                [f for f in os.listdir(self._reports_dir) if f.endswith(".json")],
                reverse=True,
            )
            if not files:
                return None
            path = os.path.join(self._reports_dir, files[0])
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return EvolutionReport.from_dict(data)
        except Exception as exc:
            _log.warning("Failed to load last report: %s", exc)
            return None

    def get_all_reports(self, limit: int = 30) -> List[EvolutionReport]:
        """Load all saved reports from disk."""
        reports = []
        try:
            os.makedirs(self._reports_dir, exist_ok=True)
            files = sorted(
                [f for f in os.listdir(self._reports_dir) if f.endswith(".json")],
                reverse=True,
            )
            for fname in files[:limit]:
                path = os.path.join(self._reports_dir, fname)
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                reports.append(EvolutionReport.from_dict(data))
        except Exception as exc:
            _log.warning("Failed to load reports: %s", exc)
        return reports
