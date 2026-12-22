import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def invoke_cli(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "sakust", *arguments],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class ExampleProgramTests(unittest.TestCase):
    def test_every_shipped_example_typechecks(self):
        for source in sorted((PROJECT_ROOT / "examples").glob("*.sak")):
            with self.subTest(source=source.name):
                result = invoke_cli("check", str(source))

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), f"checked {source}")

    def test_recursive_function_compiles_to_an_executable(self):
        source = PROJECT_ROOT / "examples" / "fibonacci.sak"
        with self.subTest(example=source.name):
            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "55\n")

    def test_unit_returning_function_compiles_to_an_executable(self):
        source = PROJECT_ROOT / "examples" / "unit_and_strings.sak"
        with self.subTest(example=source.name):
            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Unit-returning functions work too.\n")

    def test_integer_array_example_compiles_to_an_executable(self):
        source = PROJECT_ROOT / "examples" / "collections.sak"
        result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "2\n4\n6\n8\n")

    def test_struct_example_compiles_to_an_executable(self):
        source = PROJECT_ROOT / "examples" / "structs.sak"
        result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "7\n9\n")

    def test_generic_array_example_compiles_to_an_executable(self):
        source = PROJECT_ROOT / "examples" / "generics.sak"
        result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "42\nready\nmissing\n")

    def test_word_count_preserves_first_occurrence_and_reports_input_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = Path(directory) / "words.exe"
            result = invoke_cli("build", "examples/word_count.sak", "-o", str(exe))
            self.assertEqual(result.returncode, 0, result.stderr)
            text = Path(directory) / "мой текст.txt"
            for data, expected in [
                ("", b""), (" \t\r\n\v\f", b""),
                ("ёж ёж\tA\r\n42  a\vA\f🐈\u00a0b 42", "ёж\t2\nA\t2\n42\t2\na\t1\n🐈\u00a0b\t1\n".encode()),
            ]:
                text.write_bytes(data.encode())
                result = subprocess.run([exe, text], capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (0, expected), result.stderr)
            text.unlink()
            for args, status in [([], 2), ([text, text], 2), ([text], 1)]:
                result = subprocess.run([exe, *args], capture_output=True, timeout=10)
                self.assertEqual(result.returncode, status)
                self.assertIn(b"usage:" if status == 2 else b"could not open", result.stdout)


if __name__ == "__main__":
    unittest.main()
