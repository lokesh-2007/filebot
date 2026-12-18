"""Table-driven command-policy checks loaded from tests/fixtures/policy_cases.json.

Runs on any platform: it classifies strings only and never launches a shell.
The same fixture file is intended for a Rust conformance test later.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from executor.policy_engine import PolicyEngine

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "policy_cases.json"
POLICY = ROOT / "config" / "cmd_policy.yaml"


class PolicyFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = PolicyEngine(POLICY)
        cls.cases = json.loads(FIXTURES.read_text(encoding="utf-8"))

    def _check(self, group: str, shell: str) -> None:
        for case in self.cases[group]:
            with self.subTest(group=group, command=case["command"]):
                self.assertEqual(
                    self.engine.classify(case["command"], shell=shell),
                    case["expect"],
                )

    def test_cmd_cases(self) -> None:
        self._check("cmd", "cmd")

    def test_cmd_filename_safety(self) -> None:
        self._check("cmd_filename_safety", "cmd")

    def test_powershell_cases(self) -> None:
        self._check("powershell", "powershell")

    def test_control_characters_are_blocked(self) -> None:
        self._check("rejected_control_characters", "cmd")

    def test_lolbins_blocked_regardless_of_case(self) -> None:
        for command in ("ROBOCOPY a b /MIR", "RoboCopy a b", "CertUtil -urlcache x", "Cmd /c dir"):
            with self.subTest(command=command):
                self.assertEqual(self.engine.classify(command), "blocked")


if __name__ == "__main__":
    unittest.main()


class RustCompatibilityTests(unittest.TestCase):
    """The Rust policy loader uses the `regex` crate, which rejects lookaround and backreferences.

    Any pattern using them would load in Python but break the Rust runtime, so forbid them here.
    """

    FORBIDDEN = ("(?=", "(?!", "(?<=", "(?<!", "\\1", "\\2", "\\k<")

    def test_policy_patterns_avoid_unsupported_regex_features(self) -> None:
        import yaml

        data = yaml.safe_load(POLICY.read_text(encoding="utf-8"))
        patterns = []
        for key in ("blocked", "read_only", "gated"):
            patterns += data.get(key, [])
        for section in ("powershell",):
            for key in ("blocked", "read_only", "gated"):
                patterns += data.get(section, {}).get(key, [])
        for pattern in patterns:
            for token in self.FORBIDDEN:
                with self.subTest(pattern=pattern, token=token):
                    self.assertNotIn(token, pattern)
