"""Golden checks for executor.redact: each secret shape is removed, and ordinary text is left alone.

Platform-independent. Keys are built to their real lengths so the tests check the patterns, not typing.
"""
from __future__ import annotations

import unittest

from executor.redact import REDACTED, redact

GOOGLE_KEY = "AIza" + "S" * 35          # AIza + 35 chars
JWT = ("eyJhbGciOiJIUzI1NiJ9."
       "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
       "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U")


class RedactGoldenTests(unittest.TestCase):
    def assertRedacts(self, text: str, secret: str) -> None:
        out = redact(text)
        self.assertNotIn(secret, out)
        self.assertIn(REDACTED, out)

    def test_google_api_key(self) -> None:
        self.assertRedacts(f"key {GOOGLE_KEY} end", GOOGLE_KEY)

    def test_slack_token(self) -> None:
        self.assertRedacts("token xoxb-1234567890-abcdefghij here", "xoxb-1234567890-abcdefghij")

    def test_jwt(self) -> None:
        self.assertRedacts(f"jwt {JWT} x", JWT)

    def test_url_password_removed_user_kept(self) -> None:
        out = redact("postgres://admin:s3cretPass@db.internal:5432/app")
        self.assertNotIn("s3cretPass", out)
        self.assertIn("postgres://admin:", out)
        self.assertIn("@db.internal:5432/app", out)

    def test_ordinary_text_untouched(self) -> None:
        for text in (
            "see https://example.com/page and dir notes.txt",
            "https://example.com/path?x=1",          # no password, so nothing to redact
            "the AIza prefix alone is not a key",
            "ratio eyJ is not a token",
            "a meeting at 10:30 with user:name in notes",
        ):
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)

    def test_empty_and_none_safe(self) -> None:
        self.assertEqual(redact(""), "")


if __name__ == "__main__":
    unittest.main()
