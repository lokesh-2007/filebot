"""Natural-language tasks stage commands; package names cannot add shell syntax."""
import unittest
from pathlib import Path
from agent.task_commands import command_for_task
from executor.policy_engine import PolicyEngine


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
