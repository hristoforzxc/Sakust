import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from sakust.ast import (
    ArrayExpr,
    CallExpr,
    AssignIndexStmt,
    AssignFieldStmt,
    BinaryExpr,
    BlockStmt,
    ContinueStmt,
    FieldExpr,
    ForStmt,
    FunctionDecl,
    IfStmt,
    IndexExpr,
    NameExpr,
    StructExpr,
    WhileStmt,
    walk,
)
from sakust.checker import CheckedProgram, TypeChecker
from sakust.errors import CompileError
from sakust.lexer import Lexer
from sakust.parser import Parser
from sakust.source import SourceFile


def parse_source(text: str):
    source = SourceFile("<test>", text)
    tokens = Lexer(source).tokenize()
    return source, Parser(source, tokens).parse_program()


def check_source(text: str):
    source, program = parse_source(text)
    return TypeChecker(source).check(program)


class LexerAndParserTests(unittest.TestCase):
    def test_walk_visits_unchecked_match_subjects_payloads_and_arms(self):
        _, program = parse_source('func main(){ match Msg::Data(read()) { Data(x) { use(x); } End { finish(); } } }')
        calls = [node.name for node in walk(program.functions[0].body) if isinstance(node, CallExpr)]
        self.assertEqual(calls, ['read', 'use', 'finish'])

    def test_parses_public_functions_imports_and_qualified_calls(self):
        source, program = parse_source(
            "import math.stats;\n"
            "pub func main() -> Int { return math.stats.double(21); }"
        )

        self.assertEqual(program.modules[0].imports[0].module_path, ("math", "stats"))
        self.assertTrue(program.functions[0].is_public)
        returned_call = program.functions[0].body.statements[0].value
        self.assertEqual(returned_call.module_path, ("math", "stats"))
        self.assertEqual(returned_call.name, "double")

    def test_lexer_skips_comments_and_decodes_string_escapes(self):
        source = SourceFile(
            "<test>",
            '// line comment\nfunc main() -> Int { /* block comment */ '
            'print("line\\nnext"); return 0; }',
        )

        tokens = Lexer(source).tokenize()

        self.assertEqual(tokens[0].kind, "FUNC")
        string_token = next(token for token in tokens if token.kind == "STRING")
        self.assertEqual(string_token.literal, "line\nnext")

    def test_parser_respects_multiplicative_precedence(self):
        _, program = parse_source(
            "func main() -> Int { let value = 2 + 3 * 4; return value; }"
        )

        function = program.functions[0]
        self.assertIsInstance(function, FunctionDecl)
        expression = function.body.statements[0].initializer
        self.assertIsInstance(expression, BinaryExpr)
        self.assertEqual(expression.operator, "+")
        self.assertIsInstance(expression.right, BinaryExpr)
        self.assertEqual(expression.right.operator, "*")

    def test_parser_accepts_calls_and_nested_control_flow(self):
        _, program = parse_source(
            "func main() -> Int { for index in 0..3 { if index == 1 { continue; } } return 0; }"
        )

        self.assertEqual(len(program.functions), 1)
        self.assertEqual(len(program.functions[0].body.statements), 2)
        self.assertIsInstance(program.functions[0].body.statements[0], ForStmt)
        loop = program.functions[0].body.statements[0]
        self.assertEqual(loop.name, "index")
        self.assertIsInstance(loop.body.statements[0], IfStmt)
        branch = loop.body.statements[0]
        self.assertIsInstance(branch.then_branch, BlockStmt)
        self.assertIsInstance(branch.then_branch.statements[0], ContinueStmt)

    def test_missing_closing_brace_reports_the_source_end(self):
        with self.assertRaises(CompileError) as caught:
            parse_source("func main() -> Int { return 0;")

        self.assertEqual(caught.exception.source.location(caught.exception.span.start), (1, 31))

    def test_parser_accepts_array_literals_indexing_and_element_assignment(self):
        _, program = parse_source(
            "func main() -> Int { "
            "var values: Array<Int> = [1, 2, 3]; "
            "values[1] = values[0]; "
            "return values[1]; "
            "}"
        )

        declaration = program.functions[0].body.statements[0]
        assignment = program.functions[0].body.statements[1]
        returned = program.functions[0].body.statements[2].value
        self.assertIsInstance(declaration.initializer, ArrayExpr)
        self.assertIsInstance(assignment, AssignIndexStmt)
        self.assertIsInstance(returned, IndexExpr)

    def test_parser_accepts_parameterized_arrays_of_non_integer_types(self):
        _, program = parse_source(
            'func first(values: Array<String>) -> String { return values[0]; } '
            'func main() { let values: Array<String> = ["item"]; print(first(values)); }'
        )

        self.assertEqual(program.functions[0].parameters[0].type_name, "Array<String>")

    def test_parser_accepts_generic_function_declarations(self):
        _, program = parse_source(
            "func first<T>(values: Array<T>) -> T { return values[0]; } "
            "func main() -> Int { return 0; }"
        )

        self.assertEqual(program.functions[0].type_parameters, ("T",))

    def test_parser_accepts_else_if_chains(self):
        _, program = parse_source(
            "func main() -> Int { "
            "if false { return 1; } else if true { return 2; } else { return 3; } "
            "}"
        )

        outer = program.functions[0].body.statements[0]
        self.assertIsInstance(outer, IfStmt)
        self.assertIsNotNone(outer.else_branch)
        self.assertIsInstance(outer.else_branch.statements[0], IfStmt)

    def test_parser_accepts_struct_literals_and_field_assignment(self):
        _, program = parse_source(
            "struct Point { x: Int; y: Int; } "
            "func main() -> Int { "
            "var point = Point { x: 1, y: 2 }; "
            "point.x = point.y; "
            "return point.x; "
            "}"
        )

        declaration = program.functions[0].body.statements[0]
        assignment = program.functions[0].body.statements[1]
        self.assertIsInstance(declaration.initializer, StructExpr)
        self.assertIsInstance(assignment, AssignFieldStmt)
        self.assertIsInstance(assignment.target, FieldExpr)

    def test_struct_literal_syntax_does_not_consume_a_while_body(self):
        _, program = parse_source(
            "struct Box { value: Int; } "
            "func main() -> Int { "
            "let ready = false; "
            "while ready { let box = Box { value: 1 }; } "
            "return 0; "
            "}"
        )

        loop = program.functions[0].body.statements[1]
        self.assertIsInstance(loop, WhileStmt)
        self.assertIsInstance(loop.condition, NameExpr)

    def test_parser_accepts_nested_struct_field_assignment(self):
        _, program = parse_source(
            "struct Point { x: Int; } "
            "struct Segment { start: Point; } "
            "func main() -> Int { "
            "var segment = Segment { start: Point { x: 1 } }; "
            "segment.start.x = 2; "
            "return segment.start.x; "
            "}"
        )

        assignment = program.functions[0].body.statements[1]
        self.assertIsInstance(assignment, AssignFieldStmt)
        self.assertIsInstance(assignment.target, FieldExpr)
        self.assertIsInstance(assignment.target.target, FieldExpr)


class TypeCheckerTests(unittest.TestCase):
    def test_infers_local_types_and_checks_function_calls(self):
        checked = check_source(
            "func twice(value: Int) -> Int { return value * 2; } "
            "func main() -> Int { let answer = twice(21); print(answer); return 0; }"
        )

        self.assertIsInstance(checked, CheckedProgram)
        self.assertEqual(len(checked.program.functions), 2)

    def test_reports_missing_main_at_end_of_the_file(self):
        with self.assertRaises(CompileError) as caught:
            check_source("func helper() { }")

        self.assertEqual(caught.exception.source.location(caught.exception.span.start), (1, 18))

    def test_rejects_nul_in_native_string_literals(self):
        with self.assertRaisesRegex(CompileError, "String literals cannot contain NUL"):
            check_source('func main() { print("\0"); }')

    def test_rejects_mismatched_initializer_types(self):
        with self.assertRaisesRegex(CompileError, "expected Int, found Bool"):
            check_source("func main() -> Int { let count: Int = true; return 0; }")

    def test_rejects_assignment_to_immutable_binding(self):
        with self.assertRaisesRegex(CompileError, "cannot assign to immutable value 'count'"):
            check_source("func main() -> Int { let count = 1; count = 2; return 0; }")

    def test_rejects_names_outside_their_scope(self):
        with self.assertRaisesRegex(CompileError, "unknown variable 'hidden'"):
            check_source(
                "func main() -> Int { if true { let hidden = 1; } return hidden; }"
            )

    def test_rejects_non_unit_function_that_can_fall_through(self):
        with self.assertRaisesRegex(CompileError, "may finish without returning Int"):
            check_source("func main() -> Int { if true { return 1; } }")

    def test_literal_loop_without_reachable_break_cannot_fall_through(self):
        for body in [
            'while true { return 42; }',
            'while (true) { if flag { return 42; } }',
            'while true { continue; break; }',
            'while true { { return 1; } break; }',
            'while true { if flag { continue; } else { return 3; } break; }',
            'while true { while true { break; } for i in 0..1 { break; } return 4; }',
            'while true { for x in [1] { break; } if flag { return 8; } }',
            'if flag { while true {} } else { return 0; }',
            'while true { match step { Skip { continue; } Done { return 6; } } break; }',
            'match step { Skip { while true { continue; } } Done { return 4; } }',
            'while true { if flag { break; } } return 4;',
        ]:
            with self.subTest(body=body):
                check_source('enum Step { Skip; Done; } func next(flag: Bool, step: Step) -> Int { '
                             + body + ' } func main() {}')

    def test_possible_exit_from_loop_still_needs_a_return(self):
        for body in [
            'while true { break; return 1; }',
            'while true { if flag { break; } return 2; }',
            'while true { if flag { continue; } else { { break; } } return 3; }',
            'while true { match step { Skip { break; } Done { return 4; } } continue; }',
            'while true { while true { break; } break; }',
            'while true { for x in [1] { return 1; } break; }',
            'while flag { return 1; }', 'while false { return 1; }',
            'while !false { return 1; }', 'for i in 0..1 { return 1; }',
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, 'may finish without returning Int'):
                check_source('enum Step { Skip; Done; } func next(flag: Bool, step: Step) -> Int { '
                             + body + ' } func main() {}')

    def test_unreachable_statements_in_and_after_loops_are_type_checked(self):
        for body in ['while true { continue; return false; }', 'while true {} return false;']:
            with self.subTest(body=body), self.assertRaisesRegex(CompileError, 'expected Int, found Bool'):
                check_source('func main() -> Int { ' + body + ' }')

    def test_rejects_incorrect_call_arity(self):
        with self.assertRaisesRegex(CompileError, "expects 1 argument, found 0"):
            check_source(
                "func identity(value: Int) -> Int { return value; } "
                "func main() -> Int { return identity(); }"
            )

    def test_rejects_duplicate_bindings_in_the_same_scope(self):
        with self.assertRaisesRegex(CompileError, "'count' is already declared in this scope"):
            check_source(
                "func main() -> Int { let count = 1; let count = 2; return 0; }"
            )

    def test_rejects_implicit_numeric_conversion(self):
        with self.assertRaisesRegex(CompileError, "expected Float, found Int"):
            check_source("func main() -> Int { let value: Float = 1; return 0; }")

    def test_accepts_builtin_functions_with_strict_signatures(self):
        checked = check_source(
            "func main() -> Int { "
            "let size = len(\"Sakust\"); "
            "let distance = abs(-7); "
            "let lower = min(9, 4); "
            "let upper = max(9, 4); "
            "return distance + lower + upper; "
            "}"
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_accepts_element_operations_for_parameterized_array_types(self):
        checked = check_source(
            'func last(values: Array<String>) -> String { return values[0]; } '
            'func main() { var values: Array<String> = ["first"]; '
            'push(values, "last"); print(last(values)); print(pop(values)); }'
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_checks_generic_function_body_using_its_type_parameter(self):
        checked = check_source(
            "func first<T>(values: Array<T>) -> T { return values[0]; } "
            "func main() -> Int { let values: Array<String> = [\"item\"]; "
            "print(first(values)); return 0; }"
        )

        call = checked.program.functions[1].body.statements[1].expression.arguments[0]
        self.assertEqual(call.inferred_type, "String")

    def test_generic_calls_infer_nested_types_and_reuse_only_matching_instances(self):
        checked = check_source(
            "func select<A, B>(rows: Array<Array<B>>, key: A) -> Array<B> { return rows[0]; } "
            'func main() { let one = select([["a"]], 1); let two = select([["b"]], 2); '
            'let three = select([["c"]], true); let four = select([[3]], 1); }'
        )

        calls = [var.initializer for var in checked.program.functions[1].body.statements]
        self.assertEqual([call.inferred_type for call in calls], ["Array<String>"] * 3 + ["Array<Int>"])
        self.assertEqual(calls[0].resolved_name, calls[1].resolved_name)
        self.assertEqual(len({call.resolved_name for call in calls}), 3)

    def test_generic_call_rejects_conflicting_arguments_at_the_second_argument(self):
        with self.assertRaisesRegex(CompileError, "expected String, found Int") as caught:
            check_source(
                "func add<T>(values: Array<T>, value: T) { push(values, value); }\n"
                'func main() { add(["text"], 42); }'
            )
        error = caught.exception
        self.assertEqual(error.source.text[error.span.start:error.span.end], "42")

    def test_generic_call_rejects_wrong_shape_and_unit_arguments(self):
        with self.assertRaisesRegex(CompileError, "expected Array<T>, found String"):
            check_source('func first<T>(v: Array<T>) -> T { return v[0]; } func main() { first("a"); }')
        with self.assertRaisesRegex(CompileError, "cannot have type Unit"):
            check_source("func keep<T>(v: T) -> T { return v; } func main() { keep(print(1)); }")

    def test_generic_declarations_require_distinct_inferable_type_parameters(self):
        cases = [
            ("func f<T, T>(x: T) {} func main() {}", "duplicate type parameter 'T'"),
            ("func f<T, U>(x: T) {} func main() {}", "cannot infer type parameter 'U'"),
            ("func f<IoResult>(x: IoResult) {} func main() {}", "'IoResult' is reserved"),
            ("func main<T>() {}", "'main' cannot be generic"),
        ]
        for program, message in cases:
            with self.subTest(program=program), self.assertRaisesRegex(CompileError, message):
                check_source(program)

    def test_unused_generic_bodies_are_checked_without_assuming_concrete_types(self):
        with self.assertRaisesRegex(CompileError, "expected T, found Int"):
            check_source("func bad<T>(x: T) -> T { return 1; } func main() {}")
        with self.assertRaisesRegex(CompileError, "requires numeric operands"):
            check_source("func bad<T>(x: T) -> T { return x + x; } func main() { bad(1); }")

    def test_generic_type_parameters_are_local_and_distinct_from_same_named_structs(self):
        with self.assertRaisesRegex(CompileError, "unknown type 'T'"):
            check_source("func keep<T>(x: T) -> T { return x; } func main() { let y: T = 1; }")
        with self.assertRaisesRegex(CompileError, "field access requires a struct value"):
            check_source("struct T { x: Int; } func read<T>(v: T) -> Int { return v.x; } func main() {}")
        with self.assertRaisesRegex(CompileError, "struct literal"):
            check_source("func make<T>(v: T) -> T { return T {}; } func main() {}")

    def test_generic_recursion_rejects_unbounded_type_growth(self):
        with self.assertRaisesRegex(CompileError, "recursive.*type"):
            check_source(
                "func wrap<T>(x: T) { forward([x]); } "
                "func forward<U>(x: U) { wrap(x); } "
                "func main() { wrap(1); }"
            )

    def test_rejects_mixed_element_types_in_parameterized_array_literal(self):
        with self.assertRaisesRegex(CompileError, "expected String, found Int"):
            check_source('func main() { let values = ["text", 3]; }')

    def test_rejects_unit_as_a_parameterized_array_element_type(self):
        with self.assertRaisesRegex(CompileError, "Array elements cannot have type Unit"):
            check_source("func main() { let values: Array<Unit> = []; }")

    def test_rejects_push_values_with_the_wrong_array_element_type(self):
        with self.assertRaisesRegex(CompileError, "expected String, found Int"):
            check_source(
                'func main() { var values: Array<String> = ["text"]; push(values, 3); }'
            )

    def test_accepts_byte_at_with_string_and_integer_index(self):
        checked = check_source(
            'func main() -> Int { return byte_at("é", 1); }'
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_byte_at_rejects_incorrect_argument_types_and_arity(self):
        with self.assertRaisesRegex(CompileError, "expected String, found Int"):
            check_source('func main() -> Int { return byte_at(1, 0); }')
        with self.assertRaisesRegex(CompileError, "expected Int, found String"):
            check_source('func main() -> Int { return byte_at("a", "0"); }')
        with self.assertRaisesRegex(CompileError, "expects 2 arguments, found 1"):
            check_source('func main() -> Int { return byte_at("a"); }')

    def test_accepts_command_line_argument_builtins(self):
        checked = check_source(
            'func main() -> Int { print(arg_count()); print(arg_at(0)); return 0; }'
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_command_line_argument_builtins_reject_invalid_arguments(self):
        with self.assertRaisesRegex(CompileError, "expects 0 arguments, found 1"):
            check_source("func main() -> Int { return arg_count(0); }")
        with self.assertRaisesRegex(CompileError, "expects 1 arguments, found 0"):
            check_source("func main() -> Int { return arg_at(); }")
        with self.assertRaisesRegex(CompileError, "expected Int, found String"):
            check_source('func main() -> Int { return arg_at("zero"); }')

    def test_accepts_text_file_builtins(self):
        checked = check_source(
            'func main() { write_text("output.txt", read_text("input.txt")); }'
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_text_file_builtins_reject_invalid_argument_types(self):
        with self.assertRaisesRegex(CompileError, "expected String, found Int"):
            check_source("func main() { read_text(1); }")
        with self.assertRaisesRegex(CompileError, "expected String, found Int"):
            check_source('func main() { write_text("output.txt", 1); }')
        with self.assertRaisesRegex(CompileError, "expects 2 arguments, found 1"):
            check_source('func main() { write_text("output.txt"); }')

    def test_accepts_typed_text_io_results_and_field_access(self):
        checked = check_source(
            'func main() { let result = try_read_text("input.txt"); '
            'if result.ok { print(result.value); } else { print(result.error); } }'
        )

        self.assertIsInstance(checked, CheckedProgram)

    def test_rejects_redeclaration_of_builtin_io_result_type(self):
        with self.assertRaisesRegex(CompileError, "'IoResult' is reserved"):
            check_source("struct IoResult { value: String; } func main() {}")

    def test_rejects_break_and_continue_outside_a_loop(self):
        with self.assertRaisesRegex(CompileError, "'break' is only valid inside a loop"):
            check_source("func main() -> Int { break; return 0; }")
        with self.assertRaisesRegex(CompileError, "'continue' is only valid inside a loop"):
            check_source("func main() -> Int { continue; return 0; }")

    def test_rejects_mutation_of_an_immutable_array_binding(self):
        with self.assertRaisesRegex(CompileError, "cannot assign to elements of immutable value 'values'"):
            check_source(
                "func main() -> Int { "
                "let values: Array<Int> = [1, 2]; "
                "values[0] = 3; "
                "return 0; "
                "}"
            )

    def test_rejects_unknown_struct_fields(self):
        with self.assertRaisesRegex(CompileError, "unknown field 'z' on struct 'Point'"):
            check_source(
                "struct Point { x: Int; } "
                "func main() -> Int { "
                "let point = Point { z: 1 }; "
                "return 0; "
                "}"
            )

    def test_rejects_struct_literals_with_missing_or_duplicate_fields(self):
        with self.assertRaisesRegex(CompileError, "missing field 'y'"):
            check_source(
                "struct Point { x: Int; y: Int; } "
                "func main() -> Int { let point = Point { x: 1 }; return 0; }"
            )
        with self.assertRaisesRegex(CompileError, "initialized more than once"):
            check_source(
                "struct Point { x: Int; } "
                "func main() -> Int { let point = Point { x: 1, x: 2 }; return 0; }"
            )

    def test_rejects_mutation_of_an_immutable_struct_binding(self):
        with self.assertRaisesRegex(CompileError, "cannot assign to fields of immutable value 'point'"):
            check_source(
                "struct Point { x: Int; } "
                "func main() -> Int { "
                "let point = Point { x: 1 }; "
                "point.x = 2; "
                "return 0; "
                "}"
            )

    def test_rejects_recursive_struct_value_layouts(self):
        with self.assertRaisesRegex(CompileError, "recursive value type"):
            check_source(
                "struct First { second: Second; } "
                "struct Second { first: First; } "
                "func main() -> Int { return 0; }"
            )

    def test_rejects_unit_struct_fields(self):
        with self.assertRaisesRegex(CompileError, "struct fields cannot have type Unit"):
            check_source(
                "struct EmptyValue { value: Unit; } "
                "func main() -> Int { return 0; }"
            )

    def test_rejects_equality_for_aggregate_values(self):
        with self.assertRaisesRegex(CompileError, "values of type Point cannot be compared"):
            check_source(
                "struct Point { x: Int; } "
                "func main() -> Int { "
                "let first = Point { x: 1 }; "
                "let second = Point { x: 1 }; "
                "if first == second { return 1; } "
                "return 0; "
                "}"
            )
        with self.assertRaisesRegex(CompileError, "values of type Array<Int> cannot be compared"):
            check_source(
                "func main() -> Int { "
                "let first = [1]; "
                "let second = [1]; "
                "if first == second { return 1; } "
                "return 0; "
                "}"
            )


if __name__ == "__main__":
    unittest.main()
