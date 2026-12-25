import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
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


class CliTests(unittest.TestCase):
    def test_generic_signature_cannot_expose_a_private_struct_in_an_array(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "common.sak").write_text(
                "struct Hidden {}\n"
                "pub func values<T>(x: T) -> Array<Hidden> { return [Hidden {}]; }\n",
                encoding="utf-8",
            )
            (root / "main.sak").write_text(
                "import common;\nfunc main() { common.values(1); }\n", encoding="utf-8"
            )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("main.sak:2:", result.stderr)
        self.assertIn("struct 'Hidden' is private", result.stderr)

    def test_check_rejects_an_imported_private_function(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import math;\nfunc main() -> Int { return math.hidden(); }\n",
                encoding="utf-8",
            )
            (root / "math.sak").write_text(
                "func hidden() -> Int { return 7; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("math.sak:1:6: error: function 'hidden' is private", result.stderr)

    def test_reports_missing_imported_module_at_its_import_site(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.sak"
            source.write_text(
                "import missing;\nfunc main() -> Int { return 0; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(source))

        self.assertEqual(result.returncode, 1)
        self.assertIn("main.sak:1:1: error: module file 'missing.sak' was not found", result.stderr)

    def test_reports_import_cycles_at_the_import_site(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import first;\nfunc main() -> Int { return 0; }\n",
                encoding="utf-8",
            )
            (root / "first.sak").write_text("import second;\n", encoding="utf-8")
            (root / "second.sak").write_text("import first;\n", encoding="utf-8")

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("second.sak:1:1: error: cyclic module import", result.stderr)

    def test_check_reports_source_location_for_type_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "bad.sak"
            source.write_text(
                "func main() -> Int {\n  let count: Int = true;\n  return 0;\n}\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(source))

        self.assertEqual(result.returncode, 1)
        self.assertIn("bad.sak:2:3: error:", result.stderr)
        self.assertIn("expected Int, found Bool", result.stderr)

    def test_invalid_command_returns_argparse_error(self):
        result = invoke_cli("not-a-command")

        self.assertEqual(result.returncode, 2)
        self.assertIn("usage:", result.stderr)

    def test_run_forwards_unicode_program_arguments(self):
        source_text = '''\
func main() -> Int {
    print(arg_count());
    print(arg_at(0));
    print(arg_at(1));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "arguments.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source), "--", "café", "two words")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "2\ncafé\ntwo words\n")

    @unittest.skipUnless(os.name == 'nt', 'Windows command wrapper')
    def test_windows_command_wrapper_prints_the_compiler_version(self):
        command_script = PROJECT_ROOT / "sakust.cmd"
        environment = os.environ.copy()
        environment["SAKUST_TEST_WRAPPER"] = str(command_script)
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "& $env:SAKUST_TEST_WRAPPER --version",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sakust 0.3.0", result.stdout)

    def test_missing_source_file_returns_a_clear_error(self):
        result = invoke_cli("check", "does-not-exist.sak")

        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read 'does-not-exist.sak'", result.stderr)

    def test_check_reports_invalid_source_syntax(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "broken.sak"
            source.write_text("func main() -> Int { let value = ; return 0; }\n", encoding="utf-8")

            result = invoke_cli("check", str(source))

        self.assertEqual(result.returncode, 1)
        self.assertIn("broken.sak:1:", result.stderr)
        self.assertIn("expected an expression", result.stderr)


class NativeCompilationTests(unittest.TestCase):
    def test_imported_generic_function_is_specialized_for_inferred_argument_types(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import common;\n"
                "func main() -> Int {\n"
                "    print(common.identity(42));\n"
                "    print(common.identity(\"ready\"));\n"
                "    return 0;\n"
                "}\n",
                encoding="utf-8",
            )
            (root / "common.sak").write_text(
                "pub func identity<T>(value: T) -> T { return value; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "42\nready\n")

    def test_generic_helpers_use_the_defining_module_and_preserve_caller_types(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "common.sak").write_text(
                "func keep<U>(value: U) -> U { let copy: U = value; return copy; }\n"
                "pub func head<T>(rows: Array<Array<T>>) -> T { return keep(rows[0][0]); }\n",
                encoding="utf-8",
            )
            (root / "main.sak").write_text(
                "import common;\n"
                "struct Item { label: String; }\n"
                "func head<T>(rows: Array<Array<T>>) -> T { return rows[0][1]; }\n"
                "func main() {\n"
                '    let rows = [[Item { label: "first" }, Item { label: "second" }]];\n'
                "    print(common.head(rows).label);\n"
                "    print(head(rows).label);\n"
                "    print(common.head([[9]]));\n"
                "}\n",
                encoding="utf-8",
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "first\nsecond\n9\n")

    def test_recursive_generic_calls_reuse_their_concrete_function(self):
        source_text = '''\
func repeat<T>(value: T, count: Int) -> T {
    if count == 0 { return value; }
    return repeat(value, count - 1);
}
func main() {
    print(repeat("done", 3));
    print(repeat([42], 2)[0]);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.sak"
            source.write_text(source_text, encoding="utf-8")
            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "done\n42\n")

    def test_imported_public_functions_compile_and_run_natively(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import math;\n"
                "func main() -> Int { print(math.double(21)); return 0; }\n",
                encoding="utf-8",
            )
            (root / "math.sak").write_text(
                "pub func double(value: Int) -> Int { return value * 2; }\n"
                "func hidden() -> Int { return 0; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "42\n")

    def test_modules_can_have_same_named_public_functions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import first;\n"
                "import second;\n"
                "func main() -> Int { print(first.value()); print(second.value()); return 0; }\n",
                encoding="utf-8",
            )
            (root / "first.sak").write_text(
                "pub func value() -> Int { return 1; }\n", encoding="utf-8"
            )
            (root / "second.sak").write_text(
                "pub func value() -> Int { return 2; }\n", encoding="utf-8"
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "1\n2\n")

    def test_build_produces_and_runs_a_native_executable(self):
        source_text = """\
func add(left: Int, right: Int) -> Int {
    return left + right;
}

func main() -> Int {
    let target = add(7, 5);
    var current = 0;
    while current < target {
        current = current + 1;
    }
    if current == 12 && true {
        print("answer:");
        print(current);
    } else {
        print("wrong");
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "control.sak"
            executable = Path(directory) / "control.exe"
            source.write_text(source_text, encoding="utf-8")

            build = invoke_cli("build", str(source), "-o", str(executable))
            self.assertEqual(build.returncode, 0, build.stderr)
            self.assertTrue(executable.is_file())
            if os.name == 'nt':
                self.assertEqual(executable.read_bytes()[:2], b"MZ")
            elif sys.platform.startswith('linux'):
                self.assertEqual(executable.read_bytes()[:4], b"\x7fELF")

            run = subprocess.run(
                [str(executable)], capture_output=True, text=True, check=False
            )

        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "answer:\n12\n")

    def test_built_executable_receives_arguments_directly(self):
        source_text = '''\
func main() -> Int {
    print(arg_count());
    print(arg_at(0));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "built-arguments.sak"
            executable = Path(directory) / "built-arguments.exe"
            source.write_text(source_text, encoding="utf-8")

            build = invoke_cli("build", str(source), "-o", str(executable))
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run(
                [str(executable), "direct café"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )

        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "1\ndirect café\n")

    def test_arg_at_reports_negative_and_out_of_range_indices(self):
        for index in (-1, 0):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "argument-bounds.sak"
                source.write_text(
                    f'func main() -> Int {{ print(arg_at({index})); return 0; }}\n',
                    encoding="utf-8",
                )

                result = invoke_cli("run", str(source))

            self.assertEqual(result.returncode, 70)
            self.assertIn("Sakust runtime error: command-line argument index out of bounds", result.stderr)

    def test_text_file_builtins_round_trip_utf8_using_unicode_paths(self):
        source_text = '''\
func main() -> Int {
    let text = read_text(arg_at(0));
    write_text(arg_at(1), text);
    print(read_text(arg_at(1)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "files.sak"
            input_file = root / "entrée.txt"
            output_file = root / "résultat.txt"
            input_file.write_text("café\nстрока", encoding="utf-8")
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli(
                "run", str(source), "--", str(input_file), str(output_file)
            )

            self.assertTrue(output_file.is_file())
            self.assertEqual(output_file.read_text(encoding="utf-8"), "café\nстрока")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "café\nстрока\n")

    def test_read_text_missing_file_reports_a_runtime_error(self):
        source_text = '''\
func main() -> Int {
    print(read_text(arg_at(0)));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "missing-file.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source), "--", str(root / "missing.txt"))

        self.assertEqual(result.returncode, 70)
        self.assertIn("Sakust runtime error: could not open file for reading", result.stderr)

    def test_read_text_rejects_invalid_utf8_and_nul_bytes(self):
        cases = (
            ("invalid-utf8.txt", b"\xff", "text file is not valid UTF-8"),
            ("nul-byte.txt", b"left\x00right", "text file contains a NUL byte"),
        )
        source_text = '''\
func main() -> Int {
    print(read_text(arg_at(0)));
    return 0;
}
'''

        for filename, contents, message in cases:
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / "read-text.sak"
                input_file = root / filename
                source.write_text(source_text, encoding="utf-8")
                input_file.write_bytes(contents)

                result = invoke_cli("run", str(source), "--", str(input_file))

            self.assertEqual(result.returncode, 70)
            self.assertIn(f"Sakust runtime error: {message}", result.stderr)

    def test_try_read_text_returns_result_for_missing_file_and_allows_recovery(self):
        source_text = '''\
func main() -> Int {
    let result = try_read_text(arg_at(0));
    if result.ok {
        print(result.value);
    } else {
        print(result.error);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "try-read.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source), "--", str(root / "missing.txt"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "could not open file for reading\n")

    def test_try_write_text_returns_result_for_failed_write(self):
        source_text = '''\
func main() -> Int {
    let result = try_write_text(arg_at(0), "content");
    if result.ok {
        print("written");
    } else {
        print(result.error);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "try-write.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli(
                "run", str(source), "--", str(root / "missing-directory" / "output.txt")
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "could not open file for writing\n")

    def test_try_read_and_write_text_succeed_and_expose_the_value(self):
        source_text = '''\
func main() -> Int {
    let read_result = try_read_text(arg_at(0));
    if !read_result.ok {
        print(read_result.error);
        return 1;
    }
    let write_result = try_write_text(arg_at(1), read_result.value);
    if !write_result.ok {
        print(write_result.error);
        return 1;
    }
    print("saved");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "try-copy.sak"
            input_file = root / "source.txt"
            output_file = root / "destination.txt"
            input_file.write_text("UTF-8: café\n", encoding="utf-8")
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli(
                "run", str(source), "--", str(input_file), str(output_file)
            )

            self.assertTrue(output_file.is_file())
            self.assertEqual(output_file.read_text(encoding="utf-8"), "UTF-8: café\n")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "saved\n")

    def test_try_read_text_returns_invalid_utf8_error_without_terminating(self):
        source_text = '''\
func main() -> Int {
    let result = try_read_text(arg_at(0));
    if result.ok {
        print("unexpected success");
    } else {
        print(result.error);
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "try-invalid-utf8.sak"
            input_file = root / "invalid.txt"
            source.write_text(source_text, encoding="utf-8")
            input_file.write_bytes(b"invalid: \xff")

            result = invoke_cli("run", str(source), "--", str(input_file))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "text file is not valid UTF-8\n")

    def test_run_compiles_float_bool_and_string_program_and_propagates_exit(self):
        source_text = """\
func main() -> Int {
    let ratio = 1.5 * 2.0;
    print(ratio);
    print(false || true);
    print("Sakust");
    return 7;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "values.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(result.stdout, "3\ntrue\nSakust\n")

    def test_integer_overflow_exits_with_a_runtime_diagnostic(self):
        source_text = """\
func main() -> Int {
    let too_large = 9223372036854775807 + 1;
    print(too_large);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "overflow.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 70)
        self.assertIn("Sakust runtime error: Int addition overflow", result.stderr)

    def test_strings_can_be_compared_and_escaped(self):
        source_text = r'''func main() -> Int {
    let first = "café";
    let second = "café";
    print(first == second);
    print("quoted: \"ok\"\\done\nnext");
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "strings.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'true\nquoted: "ok"\\done\nnext\n')

    def test_byte_at_returns_utf8_byte_values(self):
        source_text = '''\
func main() -> Int {
    let text = "Aé";
    print(len(text));
    print(byte_at(text, 0));
    print(byte_at(text, 1));
    print(byte_at(text, 2));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "string-bytes.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "3\n65\n195\n169\n")

    def test_byte_at_rejects_negative_and_out_of_range_indices(self):
        for index in (-1, 2):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / "string-byte-bounds.sak"
                source.write_text(
                    f'func main() -> Int {{ print(byte_at("é", {index})); return 0; }}\n',
                    encoding="utf-8",
                )

                result = invoke_cli("run", str(source))

            self.assertEqual(result.returncode, 70)
            self.assertIn("Sakust runtime error: String byte index out of bounds", result.stderr)

    def test_smallest_integer_literal_is_supported(self):
        source_text = """\
func main() -> Int {
    let minimum = -9223372036854775808;
    print(minimum);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "minimum.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "-9223372036854775808\n")

    def test_negating_the_smallest_integer_stops_safely(self):
        source_text = """\
func main() -> Int {
    let minimum = -9223372036854775808;
    let overflow = -minimum;
    print(overflow);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "negation-overflow.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 70)
        self.assertIn("Sakust runtime error: Int negation overflow", result.stderr)

    def test_main_return_value_outside_windows_exit_range_is_reported(self):
        source_text = """\
func main() -> Int {
    return 2147483648;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "exit-range.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 70)
        self.assertIn("outside the process exit-code range", result.stderr)

    def test_parallel_native_builds_use_isolated_object_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_files = []
            for name, value in (("first", 11), ("second", 22)):
                source = root / f"{name}.sak"
                source.write_text(
                    f"func main() -> Int {{ print({value}); return 0; }}\n",
                    encoding="utf-8",
                )
                source_files.append(source)

            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [
                    executor.submit(invoke_cli, "run", str(source))
                    for source in source_files
                ]
                results = [future.result() for future in futures]

        self.assertEqual([result.returncode for result in results], [0, 0])
        self.assertEqual([result.stdout for result in results], ["11\n", "22\n"])

    def test_nested_lexical_scope_can_shadow_and_restore_an_outer_binding(self):
        source_text = """\
func main() -> Int {
    let value = 1;
    if true {
        let value = 2;
        print(value);
    }
    print(value);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "shadowing.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "2\n1\n")

    def test_unrolled_while_keeps_iteration_local_bindings_scoped(self):
        source_text = """\
func main() -> Int {
    var index = 0;
    var total = 0;
    while index < 5 {
        let next = index + 1;
        total = total + next;
        index = next;
    }
    print(total);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "unrolled-loop.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "15\n")

    def test_constant_counting_loops_preserve_folded_results(self):
        source_text = """\
func main() -> Int {
    var index = 0;
    var total = 0;
    while index < 5 {
        total = total + index;
        index = index + 1;
    }
    print(total);
    print(index);

    var parity_index = 0;
    var parity_total = 0;
    while parity_index < 5 {
        if parity_index % 2 == 0 {
            parity_total = parity_total + parity_index;
        } else {
            parity_total = parity_total - parity_index;
        }
        parity_index = parity_index + 1;
    }
    print(parity_total);
    print(parity_index);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "constant-loops.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "10\n5\n2\n5\n")

    def test_function_arguments_and_binary_operands_evaluate_left_to_right(self):
        source_text = """\
func observe(value: Int) -> Int {
    print(value);
    return value;
}

func add(left: Int, right: Int) -> Int {
    return left + right;
}

func main() -> Int {
    let total = add(observe(1), observe(2));
    print(total);
    let skipped = false && observe(3) == 3;
    print(skipped);
    let more = observe(4) + observe(5);
    print(more);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "evaluation-order.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "1\n2\n3\nfalse\n4\n5\n9\n")

    def test_unit_function_call_can_be_returned_from_another_unit_function(self):
        source_text = """\
func report() {
    print("Unit returned normally");
}

func relay() {
    return report();
}

func main() -> Int {
    relay();
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "unit-return.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Unit returned normally\n")

    def test_for_loop_break_continue_and_builtin_library_functions(self):
        source_text = """\
func main() -> Int {
    var total = 0;
    for index in 0..10 {
        if index == 3 {
            continue;
        }
        if index == 8 {
            break;
        }
        total = total + index;
    }
    print(total);
    print(len("Sakust"));
    print(abs(-7));
    print(min(9, 4));
    print(max(9, 4));
    print(sqrt(9.0));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "for-and-builtins.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "25\n6\n7\n4\n9\n3\n")

    def test_integer_arrays_support_indexing_length_push_and_pop(self):
        source_text = """\
func main() -> Int {
    var values: Array<Int> = [1, 2, 3];
    values[1] = values[0] + 8;
    reserve(values, 8);
    push(values, 11);
    print(len(values));
    print(values[1]);
    print(pop(values));
    print(len(values));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "arrays.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "4\n9\n11\n3\n")

    def test_string_arrays_support_indexing_mutation_and_function_calls(self):
        source_text = '''\
func last(values: Array<String>) -> String {
    return values[len(values) - 1];
}

func main() -> Int {
    var values: Array<String> = ["first", "second"];
    values[0] = "updated";
    push(values, "third");
    print(last(values));
    print(pop(values));
    print(values[0]);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "string-arrays.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "third\nthird\nupdated\n")

    def test_float_bool_and_nested_arrays_keep_their_element_types(self):
        source_text = '''\
func last_number(values: Array<Float>) -> Float {
    return pop(values);
}

func main() -> Int {
    var numbers: Array<Float> = [1.5, 2.5];
    var flags: Array<Bool> = [true, false];
    var groups: Array<Array<String>> = [["alpha"], ["beta"]];
    push(numbers, 3.5);
    print(last_number(numbers));
    print(flags[0]);
    print(groups[1][0]);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "typed-arrays.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "3.5\ntrue\nbeta\n")

    def test_struct_arrays_preserve_values_across_function_calls(self):
        source_text = '''\
struct Point {
    x: Int;
}

func first_x(points: Array<Point>) -> Int {
    return points[0].x;
}

func main() -> Int {
    var points: Array<Point> = [Point { x: 4 }];
    push(points, Point { x: 9 });
    print(first_x(points));
    print(pop(points).x);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "struct-arrays.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "4\n9\n")

    def test_arrays_are_shared_when_passed_to_functions(self):
        source_text = """\
func update(values: Array<Int>) {
    values[0] = values[0] + 4;
}

func main() -> Int {
    var values: Array<Int> = [2];
    update(values);
    print(values[0]);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "array-function.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "6\n")

    def test_array_index_out_of_bounds_has_a_runtime_diagnostic(self):
        source_text = """\
func main() -> Int {
    let values: Array<Int> = [1, 2];
    print(values[2]);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "array-bounds.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 70)
        self.assertIn("Sakust runtime error: Array index out of bounds", result.stderr)

    def test_struct_values_support_composition_calls_and_nested_field_mutation(self):
        source_text = """\
struct Point {
    x: Int;
    y: Int;
}

struct Segment {
    start: Point;
    end: Point;
}

func translate(point: Point) -> Point {
    var moved = Point { x: point.x + 1, y: point.y };
    return moved;
}

func main() -> Int {
    var segment = Segment {
        end: Point { x: 8, y: 9 },
        start: Point { x: 2, y: 3 }
    };
    segment.start.x = segment.start.x + 4;
    let moved = translate(segment.start);
    print(translate(segment.start).x);
    print(moved.x);
    print(segment.start.x);
    print(segment.end.y);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "nested-structs.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "7\n7\n6\n9\n")

    def test_struct_literals_keep_field_order_and_support_empty_structs(self):
        source_text = """\
struct Marker {}

struct Pair {
    first: Int;
    second: Int;
}

func observe(value: Int) -> Int {
    print(value);
    return value;
}

func main() -> Int {
    let marker = Marker {};
    let pair = Pair { second: observe(2), first: observe(1) };
    print(pair.first);
    print(pair.second);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "struct-literal-order.sak"
            source.write_text(source_text, encoding="utf-8")

            result = invoke_cli("run", str(source))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "2\n1\n1\n2\n")

    def test_public_struct_types_can_cross_module_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import model;\n"
                "func main() -> Int { "
                "let point = Point { x: 41 }; "
                "let next = model.next(point); "
                "print(next.x); "
                "return 0; }\n",
                encoding="utf-8",
            )
            (root / "model.sak").write_text(
                "pub struct Point { x: Int; }\n"
                "pub func next(point: Point) -> Point { "
                "return Point { x: point.x + 1 }; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "42\n")

    def test_qualified_struct_types_allow_same_names_in_different_modules(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import first; import second;\n"
                "func read_first(point: first.Point) -> Int { return point.value; }\n"
                "func main() -> Int { "
                "let first_point: first.Point = first.make(); "
                "let second_point: second.Point = second.make(); "
                "print(read_first(first_point)); "
                "print(second_point.value); "
                "return 0; }\n",
                encoding="utf-8",
            )
            (root / "first.sak").write_text(
                "pub struct Point { value: Int; }\n"
                "pub func make() -> Point { return Point { value: 11 }; }\n",
                encoding="utf-8",
            )
            (root / "second.sak").write_text(
                "pub struct Point { value: Int; }\n"
                "pub func make() -> Point { return Point { value: 22 }; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("run", str(root / "main.sak"))

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "11\n22\n")

    def test_unqualified_imported_struct_type_is_rejected_when_ambiguous(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import first; import second;\n"
                "func main() -> Int { let point = Point { value: 1 }; return 0; }\n",
                encoding="utf-8",
            )
            for module_name in ("first", "second"):
                (root / f"{module_name}.sak").write_text(
                    "pub struct Point { value: Int; }\n",
                    encoding="utf-8",
                )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("type 'Point' is ambiguous", result.stderr)

    def test_imported_private_struct_type_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import model;\n"
                "func main() -> Int { "
                "let hidden = Hidden { value: 1 }; "
                "return 0; }\n",
                encoding="utf-8",
            )
            (root / "model.sak").write_text(
                "struct Hidden { value: Int; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("struct 'Hidden' is private", result.stderr)

    def test_public_function_cannot_expose_an_imported_private_struct(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import model;\n"
                "func main() -> Int { "
                "let hidden = model.make_hidden(); "
                "print(hidden.value); "
                "return 0; }\n",
                encoding="utf-8",
            )
            (root / "model.sak").write_text(
                "struct Hidden { value: Int; }\n"
                "pub func make_hidden() -> Hidden { "
                "return Hidden { value: 7 }; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("struct 'Hidden' is private", result.stderr)

    def test_nested_public_struct_field_requires_its_own_type_module(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.sak").write_text(
                "import wrapper;\n"
                "func main() -> Int { "
                "let value = wrapper.make(); "
                "print(value.point.value); "
                "return 0; }\n",
                encoding="utf-8",
            )
            (root / "wrapper.sak").write_text(
                "import points;\n"
                "pub struct Container { point: Point; }\n"
                "pub func make() -> Container { "
                "return Container { point: Point { value: 5 } }; }\n",
                encoding="utf-8",
            )
            (root / "points.sak").write_text(
                "pub struct Point { value: Int; }\n",
                encoding="utf-8",
            )

            result = invoke_cli("check", str(root / "main.sak"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("module 'points' is not imported", result.stderr)


if __name__ == "__main__":
    unittest.main()
