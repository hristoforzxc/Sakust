from __future__ import annotations

from . import ast
from .integers import NARROW
from .source import CompileError, SourceFile, Span
from .tokens import Token


class Parser:
    _TYPE_NAMES = {
        "TYPE_INT": "Int",
        **{'TYPE_' + name: name for name in NARROW},
        "TYPE_FLOAT": "Float",
        "TYPE_BOOL": "Bool",
        "TYPE_STRING": "String",
        "TYPE_BYTES": "Bytes",
        "TYPE_UNIT": "Unit",
    }
    _BINARY_LEVELS = (
        {"OR_OR": "||"},
        {"AND_AND": "&&"},
        {"EQUAL_EQUAL": "==", "BANG_EQUAL": "!="},
        {"LESS": "<", "LESS_EQUAL": "<=", "GREATER": ">", "GREATER_EQUAL": ">="},
        {"PLUS": "+", "MINUS": "-"},
        {"STAR": "*", "SLASH": "/", "PERCENT": "%"},
    )

    def __init__(
        self,
        source: SourceFile,
        tokens: list[Token],
        module_path: tuple[str, ...] = (),
        *, layout: dict[int, str] | None = None, open_calls: list[tuple[ast.CallExpr, int]] | None = None,
    ):
        self.source = source
        self.tokens = tokens
        self.current = 0
        self.module_path = module_path
        self.layout = layout
        self.open_calls = open_calls
        self.type_names: list[tuple[str, Span]] = []
        # Only declarations and imported module paths can be called, including
        # forward references. A comma in a<b,b>(a) is otherwise an argument
        # separator between two comparisons, independent of whitespace.
        self.function_names = {tokens[i + 1].text for i, t in enumerate(tokens[:-1]) if t.kind == 'FUNC'}
        self.import_heads = {tokens[i + 1].text for i, t in enumerate(tokens[:-1]) if t.kind == 'IMPORT'}

    def parse_program(self) -> ast.Program:
        imports: list[ast.ModuleImport] = []
        structs: list[ast.StructDecl] = []
        functions: list[ast.FunctionDecl] = []
        while not self._check("EOF"):
            if self._match("IMPORT"):
                imports.append(self._module_import(self._previous()))
                continue

            declaration_start = self._peek()
            is_public = self._match("PUB")
            if self._match("STRUCT"):
                structs.append(self._struct(is_public, declaration_start))
                continue
            if self._check('IDENTIFIER') and self._peek().text == 'enum':
                self._advance()
                structs.append(self._enum(is_public, declaration_start))
                continue
            # Contextual keyword: existing bindings named 'extern' remain valid.
            external = self._check('IDENTIFIER') and self._peek().text == 'extern'
            if external:
                self._advance()
                self._consume('FUNC', "expected 'func' after 'extern'")
            elif is_public:
                self._consume('FUNC', "expected 'func', 'struct' or 'enum' after 'pub'")
            else:
                self._consume('FUNC', 'expected an import, struct, enum or function declaration')
            functions.append(self._function(is_public, declaration_start, external))

        module = ast.Module(self.module_path, self.source, imports, structs, functions, self.type_names)
        return ast.Program([module])

    def _module_import(self, start: Token) -> ast.ModuleImport:
        segments = [self._consume("IDENTIFIER", "expected a module name after 'import'")]
        while self._match("DOT"):
            segments.append(self._consume("IDENTIFIER", "expected a module name after '.'"))
        semicolon = self._consume("SEMICOLON", "expected ';' after the module import")
        return ast.ModuleImport(
            tuple(segment.text for segment in segments),
            Span(start.span.start, semicolon.span.end),
        )

    def _type_parameters(self, owner: str, constraints: dict[str, str] | None = None) -> tuple[str, ...]:
        type_parameters: list[str] = []
        if self._match("LESS"):
            self._mark(self._previous(), 'TYPE_OPEN')
            while True:
                type_parameter = self._consume(
                    "IDENTIFIER", "expected a type parameter name"
                )
                if type_parameter.text in type_parameters:
                    self._fail(type_parameter, f"duplicate type parameter '{type_parameter.text}'")
                type_parameters.append(type_parameter.text)
                if constraints is not None and self._match("COLON"):
                    constraint = self._consume("IDENTIFIER", "expected a type constraint")
                    constraints[type_parameter.text] = constraint.text
                if not self._match("COMMA"):
                    break
            self._mark(self._consume("GREATER", f"expected '>' after {owner} type parameters"), 'TYPE_CLOSE')
        return tuple(type_parameters)

    def _function(
        self,
        is_public: bool,
        declaration_start: Token,
        external: bool,
    ) -> ast.FunctionDecl:
        name = self._consume("IDENTIFIER", "expected a function name")
        constraints = {}
        type_parameters = self._type_parameters("function", constraints)
        self._consume("LEFT_PAREN", "expected '(' after function name")
        parameters: list[ast.Parameter] = []
        if not self._check("RIGHT_PAREN"):
            while True:
                parameter_name = self._consume("IDENTIFIER", "expected a parameter name")
                self._consume("COLON", "expected ':' before the parameter type")
                parameter_type = self._parse_type()
                parameters.append(
                    ast.Parameter(parameter_name.text, parameter_type, parameter_name.span)
                )
                if not self._match("COMMA"):
                    break
                if self._check("RIGHT_PAREN"):
                    break
        self._consume("RIGHT_PAREN", "expected ')' after function parameters")

        return_type = "Unit"
        if self._match("ARROW"):
            return_type = self._parse_type()

        if external:
            end = self._consume('SEMICOLON', "expected ';' after extern signature").span.end
            body = None
        else:
            body = self._block()
            end = body.span.end
        return ast.FunctionDecl(
            name=name.text,
            parameters=parameters,
            return_type=return_type,
            body=body,
            span=Span(declaration_start.span.start, end),
            is_public=is_public,
            module_path=self.module_path,
            name_span=name.span,
            type_parameters=type_parameters,
            constraints=constraints,
        )

    def _struct(self, is_public: bool, declaration_start: Token) -> ast.StructDecl:
        name = self._consume("IDENTIFIER", "expected a struct name")
        type_parameters = self._type_parameters("struct")
        self._mark(self._consume("LEFT_BRACE", "expected '{' after the struct name"), 'BLOCK_OPEN')
        fields: list[ast.StructField] = []
        while not self._check("RIGHT_BRACE") and not self._check("EOF"):
            field_name = self._consume("IDENTIFIER", "expected a struct field name")
            self._consume("COLON", "expected ':' before the struct field type")
            field_type = self._parse_type()
            names = []
            # Contextual so existing fields, modules and locals named json
            # keep working. Only literal names are part of a type's schema.
            if self._check('IDENTIFIER') and self._peek().text == 'json':
                self._advance()
                self._consume('LEFT_PAREN', "expected '(' after json")
                while True:
                    names.append(self._consume('STRING', 'expected a JSON field name string').literal)
                    if not self._match('COMMA'):
                        break
                self._consume('RIGHT_PAREN', "expected ')' after JSON field names")
            semicolon = self._consume("SEMICOLON", "expected ';' after the struct field")
            fields.append(ast.StructField(field_name.text, field_type,
                                          Span(field_name.span.start, semicolon.span.end), tuple(names)))
        closing = self._consume("RIGHT_BRACE", "expected '}' after the struct declaration")
        self._mark(closing, 'BLOCK_CLOSE')
        return ast.StructDecl(
            name.text,
            fields,
            Span(declaration_start.span.start, closing.span.end),
            is_public,
            self.module_path,
            name.span,
            type_parameters=type_parameters,
        )

    def _enum(self, public: bool, start: Token) -> ast.StructDecl:
        name = self._consume('IDENTIFIER', 'expected an enum name')
        parameters = self._type_parameters('enum')
        self._mark(self._consume('LEFT_BRACE', "expected '{' after the enum name"), 'BLOCK_OPEN')
        variants = []
        while not self._check('RIGHT_BRACE') and not self._check('EOF'):
            variant = self._consume('IDENTIFIER', 'expected a variant name')
            payload = None
            if self._match('LEFT_PAREN'):
                payload = self._parse_type()
                self._consume('RIGHT_PAREN', "expected ')' after the variant payload type")
            end = self._consume('SEMICOLON', "expected ';' after the variant")
            variants.append(ast.StructField(variant.text, payload, Span(variant.span.start, end.span.end)))
        closing = self._consume('RIGHT_BRACE', "expected '}' after the enum declaration")
        self._mark(closing, 'BLOCK_CLOSE')
        if not variants:
            self._fail(name, 'an enum requires at least one variant')
        return ast.StructDecl(name.text, variants, Span(start.span.start, closing.span.end), public,
                              self.module_path, name.span, type_parameters=parameters, is_enum=True)

    def _close_type(self, message: str) -> None:
        if self._check("GREATER_EQUAL"):
            # The '=' in 'let b: Box<Int>=...' starts the initializer.
            end = self._peek().span.end
            self._mark(self._peek(), 'TYPE_CLOSE_ASSIGN')
            self.tokens[self.current] = Token("EQUAL", "=", Span(end - 1, end))
        else:
            self._mark(self._consume("GREATER", message), 'TYPE_CLOSE')

    def _named_type(self, segments: list[Token]) -> str:
        name = ".".join(segment.text for segment in segments)
        arguments = self._type_arguments()
        return f"{name}<{', '.join(arguments)}>" if arguments else name

    def _type_arguments(self) -> tuple[str, ...]:
        if not self._match("LESS"):
            return ()
        self._mark(self._previous(), 'TYPE_OPEN')
        arguments = [self._parse_type()]
        while self._match("COMMA"):
            arguments.append(self._parse_type())
        self._close_type("expected '>' after type arguments")
        return tuple(arguments)

    def _parse_type(self) -> str:
        type_token = self._peek()
        if type_token.kind in ("TYPE_ARRAY", "TYPE_MAP"):
            self._advance()
            self._mark(self._consume("LESS", f"expected '<' after '{type_token.text}'"), 'TYPE_OPEN')
            element_type = self._parse_type()
            if type_token.kind == "TYPE_MAP":
                self._consume("COMMA", "expected ',' after the Map key type")
                element_type += ", " + self._parse_type()
            self._close_type(f"expected '>' after the {type_token.text} element type")
            return f"{type_token.text}<{element_type}>"
        type_name = self._TYPE_NAMES.get(type_token.kind)
        if type_token.kind == "IDENTIFIER":
            segments = [self._advance()]
            while self._match("DOT"):
                segments.append(self._consume("IDENTIFIER", "expected a type name after '.'"))
            self.type_names.append(('.'.join(t.text for t in segments), segments[-1].span))
            return self._named_type(segments)
        if type_name is None:
            self._fail(type_token, "expected a built-in type, struct or enum name")
        self._advance()
        return type_name

    def _statement(self) -> ast.Stmt:
        if self._match("LEFT_BRACE"):
            return self._block(self._previous())
        if self._match("LET", "VAR"):
            return self._variable_declaration(self._previous())
        if self._match("IF"):
            return self._if_statement(self._previous())
        if self._match("WHILE"):
            return self._while_statement(self._previous())
        if self._match("FOR"):
            return self._for_statement(self._previous())
        if self._match("BREAK"):
            keyword = self._previous()
            semicolon = self._consume("SEMICOLON", "expected ';' after 'break'")
            return ast.BreakStmt(Span(keyword.span.start, semicolon.span.end))
        if self._match("CONTINUE"):
            keyword = self._previous()
            semicolon = self._consume("SEMICOLON", "expected ';' after 'continue'")
            return ast.ContinueStmt(Span(keyword.span.start, semicolon.span.end))
        if self._match("RETURN"):
            return self._return_statement(self._previous())
        if self._check('IDENTIFIER') and self._peek().text == 'match' and self._starts_match():
            return self._match_statement(self._advance())
        # Contextual: defer(x), defer = x and defer.method() retain their meaning.
        if self._check('IDENTIFIER') and self._peek().text == 'defer' and self._check_next('IDENTIFIER'):
            keyword = self._advance()
            call = self._expression()
            if not isinstance(call, ast.CallExpr):
                raise CompileError(self.source, call.span, "expected a function call after 'defer'")
            end = self._consume('SEMICOLON', "expected ';' after the deferred call")
            return ast.DeferStmt(Span(keyword.span.start, end.span.end), call)
        if self._check("IDENTIFIER") and self._check_next("EQUAL"):
            return self._assignment()
        if self._looks_like_index_assignment():
            return self._index_assignment()
        if self._looks_like_field_assignment():
            return self._field_assignment()
        return self._expression_statement()

    def _starts_match(self) -> bool:
        # match(x), match[i] and match {field: x} can also use an ordinary
        # identifier. Look past the entire postfix chain for an arm block.
        start = self.current + 1
        opening = ('LEFT_PAREN', 'LEFT_BRACKET', 'LEFT_BRACE')
        if self.tokens[start].kind not in opening:
            return self.tokens[start].kind in ('IDENTIFIER', 'INTEGER', 'FLOAT', 'STRING', 'TRUE', 'FALSE', 'IF')
        depth = 0
        for i in range(start, len(self.tokens)):
            kind = self.tokens[i].kind
            if i != start and not depth:
                if kind == 'LEFT_BRACE':
                    return True
                if kind not in ('DOT', 'IDENTIFIER', 'LEFT_BRACKET', 'QUESTION'):
                    return False
            if kind in opening:
                depth += 1
            elif kind in ('RIGHT_PAREN', 'RIGHT_BRACKET', 'RIGHT_BRACE'):
                depth -= 1
        return False

    def _match_statement(self, keyword: Token) -> ast.MatchStmt:
        value = self._expression(allow_struct_literals=False)
        self._mark(self._consume('LEFT_BRACE', "expected '{' before the match arms"), 'BLOCK_OPEN')
        arms = []
        while not self._check('RIGHT_BRACE') and not self._check('EOF'):
            variant = self._consume('IDENTIFIER', 'expected a variant name in match')
            binding = None
            if self._match('LEFT_PAREN'):
                binding = self._consume('IDENTIFIER', 'expected a payload binding')
                self._consume('RIGHT_PAREN', "expected ')' after the payload binding")
            body = self._block(self._consume('LEFT_BRACE', "expected '{' before the match arm body"))
            arms.append(ast.MatchArm(variant.text, variant.span, binding.text if binding else None,
                                     binding.span if binding else None, body))
        end = self._consume('RIGHT_BRACE', "expected '}' after the match arms")
        self._mark(end, 'BLOCK_CLOSE')
        return ast.MatchStmt(Span(keyword.span.start, end.span.end), value, arms)

    def _block(self, opening: Token | None = None) -> ast.BlockStmt:
        if opening is None:
            opening = self._consume("LEFT_BRACE", "expected '{' before a function body")
        self._mark(opening, 'BLOCK_OPEN')
        statements: list[ast.Stmt] = []
        while not self._check("RIGHT_BRACE") and not self._check("EOF"):
            statements.append(self._statement())
        closing = self._consume("RIGHT_BRACE", "expected '}' after the block")
        self._mark(closing, 'BLOCK_CLOSE')
        return ast.BlockStmt(Span(opening.span.start, closing.span.end), statements)

    def _variable_declaration(self, keyword: Token) -> ast.VarDeclStmt:
        name = self._consume("IDENTIFIER", "expected a variable name")
        annotation = None
        if self._match("COLON"):
            annotation = self._parse_type()
        self._consume("EQUAL", "expected '=' before the variable initializer")
        initializer = self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the variable declaration")
        return ast.VarDeclStmt(
            Span(keyword.span.start, semicolon.span.end),
            name.text,
            keyword.kind == "VAR",
            annotation,
            initializer,
            name.span,
        )

    def _assignment(self) -> ast.AssignStmt:
        name = self._advance()
        self._consume("EQUAL", "expected '=' after the variable name")
        value = self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the assignment")
        return ast.AssignStmt(Span(name.span.start, semicolon.span.end), name.text, value, name.span)

    def _index_assignment(self) -> ast.AssignIndexStmt:
        name = self._advance()
        self._mark(self._consume("LEFT_BRACKET", "expected '[' after the array name"), 'INDEX_OPEN')
        index = self._expression()
        self._consume("RIGHT_BRACKET", "expected ']' after the array index")
        self._consume("EQUAL", "expected '=' after the array index")
        value = self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the array assignment")
        return ast.AssignIndexStmt(
            Span(name.span.start, semicolon.span.end), name.text, index, value, name.span
        )

    def _field_assignment(self) -> ast.AssignFieldStmt:
        name = self._advance()
        target: ast.Expr = ast.NameExpr(name.span, name.text)
        while self._match("DOT"):
            field = self._consume("IDENTIFIER", "expected a struct field name")
            target = ast.FieldExpr(
                Span(target.span.start, field.span.end), target, field.text, field.span
            )
        self._consume("EQUAL", "expected '=' after the struct field")
        value = self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the field assignment")
        return ast.AssignFieldStmt(
            Span(name.span.start, semicolon.span.end), target, value
        )

    def _looks_like_index_assignment(self) -> bool:
        if not self._check("IDENTIFIER") or not self._check_next("LEFT_BRACKET"):
            return False
        cursor = self.current + 1
        depth = 0
        while cursor < len(self.tokens):
            kind = self.tokens[cursor].kind
            if kind == "LEFT_BRACKET":
                depth += 1
            elif kind == "RIGHT_BRACKET":
                depth -= 1
                if depth == 0:
                    return cursor + 1 < len(self.tokens) and self.tokens[cursor + 1].kind == "EQUAL"
            cursor += 1
        return False

    def _looks_like_field_assignment(self) -> bool:
        if not self._check("IDENTIFIER") or not self._check_next("DOT"):
            return False
        cursor = self.current + 1
        while cursor + 1 < len(self.tokens) and self.tokens[cursor].kind == "DOT":
            if self.tokens[cursor + 1].kind != "IDENTIFIER":
                return False
            cursor += 2
        return cursor < len(self.tokens) and self.tokens[cursor].kind == "EQUAL"

    def _return_statement(self, keyword: Token) -> ast.ReturnStmt:
        value = None if self._check("SEMICOLON") else self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the return statement")
        return ast.ReturnStmt(Span(keyword.span.start, semicolon.span.end), value)

    def _expression_statement(self) -> ast.ExprStmt:
        expression = self._expression()
        semicolon = self._consume("SEMICOLON", "expected ';' after the expression")
        return ast.ExprStmt(Span(expression.span.start, semicolon.span.end), expression)

    def _if_statement(self, keyword: Token) -> ast.IfStmt:
        condition = self._expression(allow_struct_literals=False)
        then_branch = self._block()
        else_branch = None
        if self._match("ELSE"):
            if self._match("IF"):
                nested = self._if_statement(self._previous())
                else_branch = ast.BlockStmt(nested.span, [nested])
            else:
                else_branch = self._block()
        end = else_branch.span.end if else_branch is not None else then_branch.span.end
        return ast.IfStmt(Span(keyword.span.start, end), condition, then_branch, else_branch)

    def _while_statement(self, keyword: Token) -> ast.WhileStmt:
        condition = self._expression(allow_struct_literals=False)
        body = self._block()
        return ast.WhileStmt(Span(keyword.span.start, body.span.end), condition, body)

    def _for_statement(self, keyword: Token) -> ast.ForStmt | ast.ForEachStmt:
        name = self._consume("IDENTIFIER", "expected a loop variable after 'for'")
        value = self._consume("IDENTIFIER", "expected a value name") if self._match("COMMA") else None
        self._consume("IN", "expected 'in' after the loop variable")
        start = self._expression(allow_struct_literals=False)
        if not self._match("RANGE"):
            body = self._block()
            return ast.ForEachStmt(
                Span(keyword.span.start, body.span.end), name.text, name.span, start, body,
                value.text if value else None, value.span if value else None,
            )
        if value is not None:
            self._fail(value, "a range has only one loop variable")
        end = self._expression(allow_struct_literals=False)
        body = self._block()
        return ast.ForStmt(
            Span(keyword.span.start, body.span.end),
            name.text,
            start,
            end,
            body,
            name.span,
        )

    def _lambda_head(self) -> bool:
        # Commit only when the arrow follows a parameter list. A parenthesized
        # variable, comparison or function call remains a grouped expression.
        if self._check('IDENTIFIER'):
            return self._check_next('FAT_ARROW')
        if not self._check('LEFT_PAREN'):
            return False
        cursor = self.current + 1
        while self.tokens[cursor].kind == 'IDENTIFIER':
            cursor += 1
            if self.tokens[cursor].kind != 'COMMA':
                break
            cursor += 1
        return self.tokens[cursor].kind == 'RIGHT_PAREN' and self.tokens[cursor + 1].kind == 'FAT_ARROW'

    def _expression(self, *, allow_struct_literals: bool = True) -> ast.Expr:
        if self._lambda_head():
            start = self._peek().span.start
            params = []
            if self._match('LEFT_PAREN'):
                self._mark(self._previous(), 'GROUP_OPEN')
                while self._check('IDENTIFIER'):
                    name = self._advance()
                    params.append(ast.NameExpr(name.span, name.text))
                    if not self._match('COMMA'):
                        break
                self._consume('RIGHT_PAREN', "expected ')' after lambda parameters")
            else:
                name = self._advance()
                params.append(ast.NameExpr(name.span, name.text))
            self._consume('FAT_ARROW', "expected '=>' after lambda parameters")
            body = self._expression(allow_struct_literals=allow_struct_literals)
            return ast.LambdaExpr(Span(start, body.span.end), params, body)
        return self._binary_expression(0, allow_struct_literals)

    def _binary_expression(self, level: int, allow_struct_literals: bool) -> ast.Expr:
        if level == len(self._BINARY_LEVELS):
            return self._unary_expression(allow_struct_literals)

        expression = self._binary_expression(level + 1, allow_struct_literals)
        operators = self._BINARY_LEVELS[level]
        while self._peek().kind in operators:
            operator = self._advance()
            right = self._binary_expression(level + 1, allow_struct_literals)
            expression = ast.BinaryExpr(
                Span(expression.span.start, right.span.end), expression, operators[operator.kind], right
            )
        return expression

    def _unary_expression(self, allow_struct_literals: bool) -> ast.Expr:
        if self._match("BANG", "MINUS"):
            operator = self._previous()
            self._mark(operator, 'UNARY')
            operand = self._unary_expression(allow_struct_literals)
            return ast.UnaryExpr(Span(operator.span.start, operand.span.end), operator.text, operand)
        return self._primary_expression(allow_struct_literals)

    def _if_expression(self, keyword: Token) -> ast.IfExpr:
        condition = self._expression(allow_struct_literals=False)
        self._consume('LEFT_BRACE', "expected '{' after if condition")
        then_value = self._expression()
        self._consume('RIGHT_BRACE', "expected '}' after if value")
        self._consume('ELSE', "expected 'else' in if expression")
        if self._match('IF'):
            else_value = self._if_expression(self._previous())
            end = else_value.span.end
        else:
            self._consume('LEFT_BRACE', "expected '{' after else")
            else_value = self._expression()
            end = self._consume('RIGHT_BRACE', "expected '}' after else value").span.end
        return ast.IfExpr(Span(keyword.span.start, end), condition, then_value, else_value)

    def _primary_expression(self, allow_struct_literals: bool) -> ast.Expr:
        if self._match('IF'):
            return self._postfix_suffix(self._if_expression(self._previous()))
        if self._match("INTEGER"):
            token = self._previous()
            return self._postfix_suffix(ast.IntExpr(token.span, token.literal))
        if self._match("FLOAT"):
            token = self._previous()
            return self._postfix_suffix(ast.FloatExpr(token.span, token.literal))
        if self._match("STRING"):
            token = self._previous()
            return self._postfix_suffix(ast.StringExpr(token.span, token.literal))
        if self._match('F_START'):
            start = self._previous().span.start
            parts = []
            while not self._check('F_END'):
                if self._match('F_TEXT'):
                    text = self._previous()
                    parts.append(ast.StringExpr(text.span, text.literal))
                else:
                    self._consume('F_OPEN', "expected '{' before interpolation expression")
                    if self._check('F_CLOSE'):
                        self._fail(self._peek(), 'expected an expression inside interpolation')
                    parts.append(self._expression())
                    self._consume('F_CLOSE', "expected '}' after interpolation expression")
            span = Span(start, self._advance().span.end)
            if not parts:
                return self._postfix_suffix(ast.StringExpr(span, ''))
            return self._postfix_suffix(ast.InterpolatedExpr(span, parts))
        if self._match("TRUE", "FALSE"):
            token = self._previous()
            return self._postfix_suffix(ast.BoolExpr(token.span, token.kind == "TRUE"))
        if self._match("LEFT_BRACE"):
            opening = self._previous()
            entries: list[tuple[ast.Expr, ast.Expr]] = []
            while not self._check("RIGHT_BRACE"):
                key = self._expression()
                self._consume("COLON", "expected ':' after the Map key")
                entries.append((key, self._expression()))
                if not self._match("COMMA"):
                    break
            closing = self._consume("RIGHT_BRACE", "expected '}' after the Map literal")
            return self._postfix_suffix(ast.MapExpr(Span(opening.span.start, closing.span.end), entries))
        if self._match("LEFT_BRACKET"):
            opening = self._previous()
            elements: list[ast.Expr] = []
            if not self._check("RIGHT_BRACKET"):
                while True:
                    elements.append(self._expression())
                    if not self._match("COMMA"):
                        break
                    if self._check("RIGHT_BRACKET"):
                        break
            closing = self._consume("RIGHT_BRACKET", "expected ']' after the array literal")
            return self._postfix_suffix(ast.ArrayExpr(Span(opening.span.start, closing.span.end), elements))
        if self._match("LEFT_PAREN"):
            opening = self._previous()
            self._mark(opening, 'GROUP_OPEN')
            expression = self._expression()
            closing = self._consume("RIGHT_PAREN", "expected ')' after the expression")
            expression.span = Span(opening.span.start, closing.span.end)
            return self._postfix_suffix(expression)

        if self._check('DOUBLE_COLON'):
            separator = self._peek().span
            return self._variant_expression(separator.start, None, separator)
        if self._match("IDENTIFIER"):
            name = self._previous()
            segments = [name]
            while self._match("DOT"):
                segments.append(self._consume("IDENTIFIER", "expected a name after '.'"))

            suffix = self._after_type_arguments(segments)
            if suffix == 'DOUBLE_COLON':
                type_name = self._named_type(segments)
                return self._variant_expression(name.span.start, type_name, segments[-1].span)
            if allow_struct_literals and suffix == "LEFT_BRACE":
                type_name = self._named_type(segments)
                self._consume("LEFT_BRACE", "expected '{' after the struct type")
                fields: list[tuple[str, ast.Expr]] = []
                field_spans = []
                if not self._check("RIGHT_BRACE"):
                    while True:
                        field = self._consume("IDENTIFIER", "expected a struct field name")
                        field_spans.append(field.span)
                        self._consume("COLON", "expected ':' after the struct field name")
                        fields.append((field.text, self._expression()))
                        if not self._match("COMMA"):
                            break
                        if self._check("RIGHT_BRACE"):
                            break
                closing = self._consume("RIGHT_BRACE", "expected '}' after the struct literal")
                return self._postfix_suffix(
                    ast.StructExpr(
                        Span(name.span.start, closing.span.end),
                        type_name,
                        fields,
                        segments[-1].span,
                        field_spans,
                    )
                )
            type_arguments = self._type_arguments() if suffix == "LEFT_PAREN" else ()
            if not self._match("LEFT_PAREN"):
                expression: ast.Expr = ast.NameExpr(name.span, name.text)
                for segment in segments[1:]:
                    expression = ast.FieldExpr(
                        Span(expression.span.start, segment.span.end), expression, segment.text, segment.span
                    )
                return self._postfix_suffix(expression)
            call = ast.CallExpr(name.span, segments[-1].text, [], segments[-1].span,
                                tuple(segment.text for segment in segments[:-1]), type_arguments)
            # A prefix can end in any argument. Only the call grammar knows
            # which commas belong to it, even in nested types and lambdas.
            if self.open_calls is not None:
                self.open_calls.append((call, 0))
            if not self._check("RIGHT_PAREN"):
                while True:
                    call.arguments.append(self._expression())
                    if not self._match("COMMA"):
                        break
                    if self.open_calls is not None:
                        self.open_calls[-1] = call, len(call.arguments)
                    if self._check("RIGHT_PAREN"):
                        break
            closing = self._consume("RIGHT_PAREN", "expected ')' after the call arguments")
            if self.open_calls is not None:
                self.open_calls.pop()
            call.span = Span(name.span.start, closing.span.end)
            return self._postfix_suffix(call)

        self._fail(self._peek(), "expected an expression")

    def _variant_expression(self, start: int, type_name: str | None, type_span: Span) -> ast.Expr:
        prefix = self._consume('DOUBLE_COLON', "expected '::' before a variant")
        if type_name is None:
            self._mark(prefix, 'CONTEXT_VARIANT')
        variant = self._consume('IDENTIFIER', "expected a variant after '::'")
        payload = None
        end = variant.span.end
        if self._match('LEFT_PAREN'):
            payload = self._expression()
            end = self._consume('RIGHT_PAREN', "expected ')' after the variant payload").span.end
        return self._postfix_suffix(ast.VariantExpr(Span(start, end), type_name, type_span,
                                                    variant.text, variant.span, payload))

    def _after_type_arguments(self, segments: list[Token]) -> str | None:
        # Do not consume comparison operators in expressions like x < y && y > z.
        if not self._check("LESS"):
            return self._peek().kind
        depth = 0
        comma = False
        for cursor in range(self.current, len(self.tokens)):
            kind = self.tokens[cursor].kind
            if kind == "LESS":
                depth += 1
            elif kind == "GREATER":
                depth -= 1
                if depth == 0:
                    suffix = self.tokens[cursor + 1].kind
                    if comma and suffix == 'LEFT_PAREN':
                        heads = self.function_names if len(segments) == 1 else self.import_heads
                        if segments[0].text not in heads:
                            return None
                    return suffix
            elif kind == 'COMMA' and depth == 1:
                comma = True
            elif kind not in ("IDENTIFIER", "DOT", "COMMA") and not kind.startswith("TYPE_"):
                return None
        return None

    def _postfix_suffix(self, expression: ast.Expr) -> ast.Expr:
        while True:
            if self._match('QUESTION'):
                operator = self._previous().span
                expression = ast.PropagateExpr(Span(expression.span.start, operator.end), expression, operator)
                continue
            if self._match("LEFT_BRACKET"):
                self._mark(self._previous(), 'INDEX_OPEN')
                index = self._expression()
                closing = self._consume("RIGHT_BRACKET", "expected ']' after the array index")
                expression = ast.IndexExpr(
                    Span(expression.span.start, closing.span.end), expression, index
                )
                continue
            if self._match("DOT"):
                field = self._consume("IDENTIFIER", "expected a struct field name after '.'")
                expression = ast.FieldExpr(
                    Span(expression.span.start, field.span.end), expression, field.text, field.span
                )
                continue
            break
        return expression

    def _mark(self, token: Token, role: str) -> None:
        if self.layout is not None:
            self.layout[token.span.start] = role

    def _match(self, *kinds: str) -> bool:
        if any(self._check(kind) for kind in kinds):
            self._advance()
            return True
        return False

    def _consume(self, kind: str, message: str) -> Token:
        if self._check(kind):
            return self._advance()
        self._fail(self._peek(), message)

    def _check(self, kind: str) -> bool:
        return self._peek().kind == kind

    def _check_next(self, kind: str) -> bool:
        return self.current + 1 < len(self.tokens) and self.tokens[self.current + 1].kind == kind

    def _advance(self) -> Token:
        token = self._peek()
        if not self._check("EOF"):
            self.current += 1
        return token

    def _peek(self) -> Token:
        return self.tokens[self.current]

    def _previous(self) -> Token:
        return self.tokens[self.current - 1]

    def _fail(self, token: Token, message: str) -> None:
        raise CompileError(self.source, token.span, message)
