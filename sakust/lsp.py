"""Synchronous LSP server. Only framed JSON-RPC messages go to stdout."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from . import __version__, ast
from .compiler import DocumentPaths, ImportTokenCache, check_document
from .editor import Index, Location, RenameError, completions, declarations, field_name, signature
from .lexer import Lexer
from .native import NativeCompilerError
from .parser import Parser
from .project import ProjectError
from .signature_help import signature_help
from .source import CompileError, SourceFile, Span


def file_path(uri: str) -> Path:
    url = urlsplit(uri)
    if url.scheme != 'file' or url.netloc not in ('', 'localhost') or url.query or url.fragment:
        raise ValueError('expected a local file URI')
    # VS Code sends /c%3A/..., whereas Path.as_uri() uses /C:/... .
    # Decode exactly once so a filename containing a literal %20 stays intact.
    raw = unquote(url.path, errors='strict')
    if os.name == 'nt':
        if not (raw.startswith('/') and raw[1:2].isascii() and raw[1:2].isalpha() and raw[2:4] == ':/'):
            raise ValueError('expected a local drive')
        raw = raw[1:]
    path = Path(raw)
    if not path.is_absolute() or path.suffix != '.sak':
        raise ValueError('expected an absolute .sak path')
    return path.resolve()


class Text:
    """The compiler indexes Unicode code points after newline normalization."""

    def __init__(self, source: SourceFile, *, bom: bool = False):
        self.source = source
        # Only count a BOM sent as part of the editor buffer. The compiler
        # strips it, so every first-line range and cursor needs the same shift.
        self.bom = bom
        self.lines = [0]
        self.lines.extend(m.end() for m in re.finditer('\n', source.text))
        self.extra = []
        if not source.text.isascii():
            for run in re.finditer(r'[\U00010000-\U0010ffff]+', source.text):
                self.extra.extend(range(run.start(), run.end()))

    def position(self, offset):
        line = bisect_right(self.lines, offset) - 1
        start = self.lines[line]
        extra = bisect_left(self.extra, offset) - bisect_left(self.extra, start)
        if line == 0 and self.bom:
            extra += 1
        return {'line': line, 'character': offset - start + extra}

    def offset(self, pos):
        line, column = pos['line'], pos['character']
        if type(line) is not int or type(column) is not int or min(line, column) < 0:
            raise ValueError('invalid position')
        if line >= len(self.lines):
            return len(self.source.text)
        if line == 0 and self.bom:
            column = max(0, column - 1)
        start = self.lines[line]
        end = self.lines[line + 1] - 1 if line + 1 < len(self.lines) else len(self.source.text)
        if not self.extra:
            return min(start + column, end)
        # Supplementary character i begins at UTF-16 offset extra[i] + i.
        # A cursor between its surrogates belongs to the start of that character.
        first = bisect_left(self.extra, start)
        target = start + first + column
        count = bisect_left(range(len(self.extra)), target, lo=first, key=lambda i: self.extra[i] + i)
        return min(target - count, end)

    def range(self, span):
        return {'start': self.position(span.start), 'end': self.position(span.end)}


@dataclass(slots=True)
class Document:
    uri: str
    version: int
    text: Text
    data: bytes
    crlf: bool
    mixed_eol: bool


class Workspace:
    def __init__(self, send, hierarchy, versioned_edits):
        self.send = send
        self.hierarchy = hierarchy
        self.versioned_edits = versioned_edits
        self.open: dict[Path, Document] = {}
        self.indexes: dict[Path, Index] = {}
        self.published = {}
        self.corrections: dict[Path, list[tuple[dict, str]]] = {}
        self.import_cache = ImportTokenCache()
        self._positions = lru_cache(maxsize=8)(Text)

    def _uri(self, path):
        return self.open[path].uri if path in self.open else path.as_uri()

    def buffers(self):
        return {p: doc.data for p, doc in self.open.items()}

    def update(self, event, params):
        if event in ('workspace/didChangeWatchedFiles', 'textDocument/didSave'):
            self.refresh(None)
            return
        doc = params['textDocument']
        path = file_path(doc['uri'])
        if event == 'textDocument/didClose':
            self.open.pop(path, None)
            self.indexes.pop(path, None)
        else:
            version = doc['version']
            if type(version) is not int:
                raise ValueError('invalid version')
            if event == 'textDocument/didChange':
                if path not in self.open or version <= self.open[path].version:
                    return
                change, = params['contentChanges']
                if 'range' in change:
                    raise ValueError('expected full document')
                content = change['text']
            else:
                content = doc['text']
            if not isinstance(content, str):
                raise ValueError('invalid document')
            bom = content.startswith('\ufeff')
            remainder = content.replace('\r\n', '')
            crlf = '\r\n' in content and '\r' not in remainder and '\n' not in remainder
            mixed_eol = not crlf and '\r' in content
            content = content.removeprefix('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
            text = Text(SourceFile(str(path), content), bom=bom)
            self.open[path] = Document(doc['uri'], version, text, content.encode(), crlf, mixed_eol)
        self.refresh(path)

    def _text(self, path, source):
        document = self.open.get(path)
        if document and document.text.source.text == source.text:
            return document.text
        return self._positions(source)

    def refresh(self, changed):
        self._positions.cache_clear()
        self.corrections.clear()
        buffers = self.buffers()
        reports = {p: [] for p in self.open}
        for root in self.open:
            previous = self.indexes.get(root)
            if previous and changed is not None and changed not in previous.files:
                continue
            self.indexes.pop(root, None)
            replacement = None
            try:
                bindings = {}
                # Share resolved paths only with this snapshot. Symlinks can change on any event.
                source_paths = DocumentPaths()
                checked = check_document(root, buffers, bindings, import_cache=self.import_cache,
                                         source_paths=source_paths)
                self.indexes[root] = Index(checked, bindings, source_paths=source_paths)
                continue
            except CompileError as error:
                path = source_paths[error.source.path]
                if path.suffix != '.sak':  # generated import for a library
                    path, region = root, self.open[root].text.range(Span(0, 0))
                else:
                    region = self._text(path, error.source).range(error.span)
                    doc = self.open.get(path)
                    if doc and doc.text.source.text == error.source.text:
                        replacement = error.replacement
                detail = error.message
            except (OSError, ProjectError, NativeCompilerError, RecursionError) as error:
                path, region, detail = root, self.open[root].text.range(Span(0, 0)), str(error)
            diagnostic = {'range': region, 'severity': 1, 'source': 'sakust', 'message': detail}
            if diagnostic not in reports.setdefault(path, []):
                reports[path].append(diagnostic)
                if replacement is not None:
                    self.corrections.setdefault(path, []).append((diagnostic, replacement))

        current = {}
        for path, diagnostics in reports.items():
            uri = self._uri(path)
            report = {'uri': uri, 'diagnostics': diagnostics}
            if path in self.open:
                report['version'] = self.open[path].version
            current[uri] = report
        for uri in self.published.keys() - current.keys():
            self._publish({'uri': uri, 'diagnostics': []})
        for uri, report in current.items():
            if self.published.get(uri) != report:
                self._publish(report)
        self.published = current

    def _publish(self, report):
        self.send({'method': 'textDocument/publishDiagnostics', 'params': report})

    def _outline(self, path, index):
        doc = self.open[path]
        if index:
            module = index.files[path]
        else:
            source = doc.text.source
            try:
                module = Parser(source, Lexer(source).tokenize()).parse_program().modules[0]
            except (CompileError, RecursionError):
                return []
        items = []
        for decl in declarations(module):
            struct = isinstance(decl, ast.StructDecl)
            item = {'name': decl.name, 'kind': (10 if decl.is_enum else 23) if struct else 12}
            if self.hierarchy:
                item.update(range=doc.text.range(decl.span), selectionRange=doc.text.range(decl.name_span),
                            detail=signature(decl))
                if struct:
                    item['children'] = [{'name': f.name, 'kind': 22 if decl.is_enum else 8, 'detail': f.type_name or '',
                                         'range': doc.text.range(f.span), 'selectionRange': doc.text.range(field_name(f))}
                                        for f in decl.fields]
            else:
                item['location'] = {'uri': doc.uri, 'range': doc.text.range(decl.name_span)}
            items.append(item)
        return items

    def _edits(self, doc, edits):
        if self.versioned_edits:
            target = {'uri': doc.uri, 'version': doc.version}
            return {'documentChanges': [{'textDocument': target, 'edits': edits}]}
        return {'changes': {doc.uri: edits}}

    def _quick_fixes(self, path, params):
        # Use only the current compiler snapshot. A client may send stale diagnostics
        # or a subset of them, and a call from the keyboard may send none at all.
        only = params['context'].get('only')
        if only is not None and 'quickfix' not in only and '' not in only:
            return []

        def position(point):
            line, column = point['line'], point['character']
            if type(line) is not int or type(column) is not int or min(line, column) < 0:
                raise ValueError('invalid code action range')
            return line, column

        start, end = (position(params['range'][key]) for key in ('start', 'end'))
        if end < start:
            raise ValueError('invalid code action range')
        # An open module may be checked as both a root and an import. Its
        # qualification can differ, but one token needs just one action.
        candidates = {}
        for diagnostic, replacement in self.corrections.get(path, ()):
            region = diagnostic['range']
            left, right = position(region['start']), position(region['end'])
            if not (left <= start <= right if start == end else left < end and right > start):
                continue
            candidates.setdefault((left, right), {}).setdefault(replacement, []).append(diagnostic)
        actions = []
        for choices in candidates.values():
            if len(choices) != 1:
                continue
            (replacement, diagnostics), = choices.items()
            edit = {'range': diagnostics[0]['range'], 'newText': replacement}
            actions.append({'title': f"Change to '{replacement}'", 'kind': 'quickfix', 'isPreferred': True,
                            'diagnostics': diagnostics, 'edit': self._edits(self.open[path], [edit])})
        return actions

    def query(self, event, params):
        path = file_path(params['textDocument']['uri'])
        if path not in self.open:
            return None
        index = self.indexes.get(path)
        if event == 'textDocument/codeAction':
            return self._quick_fixes(path, params)
        if event == 'textDocument/documentSymbol':
            return self._outline(path, index)
        doc = self.open[path]
        text = doc.text
        if event == 'textDocument/formatting':
            from .formatter import format_source
            try:
                formatted = format_source(text.source)
            except (CompileError, RecursionError, ValueError):
                return []
            if formatted == text.source.text and not doc.mixed_eol:
                return []
            region = text.range(Span(0, len(text.source.text)))
            if doc.crlf:
                formatted = formatted.replace('\n', '\r\n')
            return [{'range': region, 'newText': formatted}]
        offset = text.offset(params['position'])
        if event == 'textDocument/signatureHelp':
            return signature_help(path, text.source, offset, self.buffers(), index, import_cache=self.import_cache)
        if event == 'textDocument/completion':
            return completions(path, text.source, offset, self.buffers(), index, import_cache=self.import_cache)
        symbol = index.lookup(path, offset) if index else None
        if event in ('textDocument/prepareRename', 'textDocument/rename'):
            local = symbol and symbol.span in index.bindings[path]
            if event == 'textDocument/prepareRename':
                return text.range(symbol.span) if local else None
            if not local:
                raise RenameError('Select a local variable, parameter, loop or match binding in a checked document')
            name = params['newName']
            spans = index.rename(path, symbol.span, name, self.buffers(), import_cache=self.import_cache)
            edits = [{'range': text.range(s), 'newText': name} for s in spans]
            doc = self.open[path]
            return self._edits(doc, edits)
        if not symbol:
            return None
        if event == 'textDocument/hover':
            return {'contents': {'kind': 'plaintext', 'value': symbol.detail}, 'range': text.range(symbol.span)}
        if not symbol.target:
            return None
        if event == 'textDocument/definition':
            target = symbol.target
            src = self._text(target.path, index.files[target.path].source)
            return {'uri': self._uri(target.path), 'range': src.range(target.span)}
        include = params['context']['includeDeclaration']
        matches = set()
        sources = {}
        for graph in self.indexes.values():
            for file, entries in graph.symbols.items():
                for entry in entries:
                    if entry.target == symbol.target and (include or Location(file, entry.span) != symbol.target):
                        matches.add((file, entry.span.start, entry.span.end))
                        if file not in sources:
                            sources[file] = self._text(file, graph.files[file].source)
        return [{'uri': self._uri(file), 'range': sources[file].range(Span(start, end))}
                for file, start, end in sorted(matches)]


CAPABILITIES = {
    'positionEncoding': 'utf-16', 'textDocumentSync': {'openClose': True, 'change': 1, 'save': True},
    'definitionProvider': True, 'hoverProvider': True, 'referencesProvider': True,
    'renameProvider': {'prepareProvider': True},
    'documentFormattingProvider': True, 'codeActionProvider': {'codeActionKinds': ['quickfix']},
    'signatureHelpProvider': {'triggerCharacters': ['(', ','], 'retriggerCharacters': [')']},
    'documentSymbolProvider': True, 'completionProvider': {'triggerCharacters': ['.', ':']},
}
EVENTS = {'textDocument/didOpen', 'textDocument/didChange', 'textDocument/didSave',
          'textDocument/didClose', 'workspace/didChangeWatchedFiles'}
QUERIES = {'textDocument/' + name for name in (
    'hover', 'definition', 'references', 'documentSymbol', 'completion', 'signatureHelp', 'prepareRename', 'rename',
    'formatting', 'codeAction')}


def read_frame(stream):
    length = None
    budget = 8192
    while True:
        header = stream.readline(budget + 1)
        budget -= len(header)
        if not header or budget < 0:
            raise ValueError('invalid or incomplete LSP header')
        if header == b'\r\n':
            break
        key, _, value = header.partition(b':')
        if key.lower() == b'content-length':
            if length is not None or not value.strip().isdigit():
                raise ValueError('invalid Content-Length')
            length = int(value)
    if length is None or length > 32 * 1024 * 1024:
        raise ValueError('missing or excessive Content-Length')
    data = stream.read(length)
    if len(data) != length:
        raise ValueError('truncated LSP body')
    return data


def serve(reader, writer):
    def send(packet):
        data = json.dumps({'jsonrpc': '2.0', **packet}, ensure_ascii=False).encode()
        writer.write(f'Content-Length: {len(data)}\r\n\r\n'.encode() + data)
        writer.flush()

    def fail(ident, code, detail):
        send({'id': ident, 'error': {'code': code, 'message': detail}})

    workspace = None
    shutdown = False
    while True:
        try:
            raw = read_frame(reader)
        except ValueError:
            return 1
        try:
            packet = json.loads(raw.decode('utf-8'))
        except (ValueError, RecursionError):
            fail(None, -32700, 'Parse error')
            continue
        if (not isinstance(packet, dict) or packet.get('jsonrpc') != '2.0' or
                not isinstance(packet.get('method'), str) or type(packet.get('id', 0)) not in (str, int)):
            fail(None, -32600, 'Invalid Request')
            continue
        method = packet['method']
        ident = packet.get('id')
        params = packet.get('params') or {}
        try:
            if ident is None:
                if method == 'exit':
                    return 0 if shutdown else 1
                if workspace and not shutdown and method in EVENTS:
                    workspace.update(method, params)
                continue
            if method == 'initialize' and not workspace:
                capabilities = params.get('capabilities', {})
                outline = capabilities.get('textDocument', {}).get('documentSymbol', {})
                edits = capabilities.get('workspace', {}).get('workspaceEdit', {})
                workspace = Workspace(send, outline.get('hierarchicalDocumentSymbolSupport', False),
                                      edits.get('documentChanges', False))
                result = {'capabilities': CAPABILITIES, 'serverInfo': {'name': 'sakust', 'version': __version__}}
            elif not workspace:
                fail(ident, -32002, 'Server not initialized')
                continue
            elif shutdown or method == 'initialize':
                fail(ident, -32600, 'Invalid Request')
                continue
            elif method == 'shutdown':
                shutdown, result = True, None
            elif method in QUERIES:
                result = workspace.query(method, params)
            else:
                fail(ident, -32601, 'Method not found')
                continue
            send({'id': ident, 'result': result})
        except RenameError as error:
            fail(ident, -32803, str(error))
        except (KeyError, TypeError, ValueError, AttributeError, OSError, RecursionError):
            if ident is not None:
                fail(ident, -32602, 'Invalid params')
