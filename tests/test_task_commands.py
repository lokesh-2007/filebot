"""Natural-language tasks stage commands; package names cannot add shell syntax."""
import unittest
from pathlib import Path
from agent.task_commands import command_for_task
from executor.policy_engine import PolicyEngine
from executor.cmd_runner import _package_argv
import tempfile


class TaskCommandTests(unittest.TestCase):
    def test_install_is_a_gated_binary_package_proposal(self):
        policy = PolicyEngine(Path(__file__).resolve().parents[1] / "config/cmd_policy.yaml")
        for prompt in ("install pandas", "please install python library numpy", "install requests library"):
            command = command_for_task(prompt)
            self.assertIsNotNone(command)
            self.assertEqual(policy.classify(command), "gated")
        for prompt in ("install pandas & whoami", "install https://evil/a", "install --editable", "install ../x"):
            self.assertIsNone(command_for_task(prompt))
        for command in ("pip install pandas", "python -m pip install --user --only-binary=:all: -- pandas & whoami"):
            self.assertEqual(policy.classify(command), "blocked")

    def test_common_tasks_need_no_model(self):
        self.assertEqual(command_for_task("show my ip address"), "ipconfig")
        self.assertIsNone(command_for_task("explain how networks work"))

    def test_approved_package_uses_explicit_interpreter_argv(self):
        with tempfile.TemporaryDirectory() as directory:
            interpreter = Path(directory) / "python.exe"
            interpreter.touch()
            command = command_for_task("install pandas")
            argv = _package_argv(command, directory)
            self.assertEqual(argv[0], str(interpreter))
            self.assertEqual(argv[-2:], ["--", "pandas"])
            self.assertIsNone(_package_argv("whoami", directory))
