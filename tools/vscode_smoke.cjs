// Run inside the real extension host, via tools/check_vscode.py.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vscode = require('vscode');

function waitForDiagnostics(uri, accept) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => {
            listener.dispose();
            reject(new Error(`Missing diagnostics event: ${JSON.stringify(vscode.languages.getDiagnostics(uri))}`));
        }, 10000);
        const listener = vscode.languages.onDidChangeDiagnostics(event => {
            if (!event.uris.some(item => item.toString() === uri.toString())) return;
            const errors = vscode.languages.getDiagnostics(uri).filter(d => d.source === 'sakust');
            if (!accept(errors)) return;
            clearTimeout(timer);
            listener.dispose();
            resolve(errors);
        });
    });
}

async function exercise() {
    const folder = vscode.workspace.workspaceFolders[0].uri;
    const uri = vscode.Uri.joinPath(folder, 'main.sak');
    const doc = await vscode.workspace.openTextDocument(uri);
    const editor = await vscode.window.showTextDocument(doc);
    assert.equal(doc.languageId, 'sakust');
    const extension = vscode.extensions.getExtension('hristoforzxc.sakust');
    assert.ok(extension);
    await extension.activate();
    const execute = vscode.commands.executeCommand;
    const pos = new vscode.Position(2, doc.lineAt(2).text.indexOf('echo'));
    const [hover] = await execute('vscode.executeHoverProvider', uri, pos);
    assert.ok(hover.contents.some(item => (item.value || item).includes('Int')));
    const [location] = await execute('vscode.executeDefinitionProvider', uri, pos);
    assert.equal((location.uri || location.targetUri).fsPath, vscode.Uri.joinPath(folder, 'helper.sak').fsPath);
    const refs = await execute('vscode.executeReferenceProvider', uri, pos);
    assert.equal(refs.length, 2);
    const outline = await execute('vscode.executeDocumentSymbolProvider', uri);
    assert.deepEqual(outline.map(s => s.name), ['main']);
    const invalid = waitForDiagnostics(uri, errors => errors.some(d => d.message.includes('missing')));
    assert.ok(await editor.edit(change => change.replace(new vscode.Range(pos, pos.translate(0, 4)), 'missing')));
    const [diagnostic] = await invalid;
    assert.ok(diagnostic.range.start.isEqual(pos));
    assert.equal(doc.getText(diagnostic.range), 'missing');
    const valid = waitForDiagnostics(uri, errors => errors.length === 0);
    assert.ok(await editor.edit(change => change.replace(diagnostic.range, 'echo')));
    await valid;
    const misspelled = waitForDiagnostics(uri, errors => errors.some(d => d.message.includes("did you mean 'echo'")));
    assert.ok(await editor.edit(change => change.replace(new vscode.Range(pos, pos.translate(0, 4)), 'ehco')));
    const [typo] = await misspelled;
    const actions = await execute('vscode.executeCodeActionProvider', uri, typo.range, 'quickfix');
    const fix = actions.find(action => action.title === "Change to 'echo'");
    assert.ok(fix?.edit, 'missing Sakust spelling fix');
    assert.equal(fix.edit.get(uri).length, 1);
    const spellingCorrected = waitForDiagnostics(uri, errors => errors.length === 0);
    assert.ok(await vscode.workspace.applyEdit(fix.edit));
    await spellingCorrected;
    assert.equal(doc.getText(typo.range), 'echo');
    assert.ok(await editor.edit(change => change.delete(new vscode.Range(pos, doc.lineAt(2).range.end))));
    const list = await execute('vscode.executeCompletionItemProvider', uri, pos, '.');
    assert.ok(list.items.some(item => item.label === 'echo'));
    const sample = '    let value = try_parse_int("5"); print(f"ёж😀 {{value}} {f"{value.value}"}");';
    assert.ok(await editor.edit(change => change.replace(doc.lineAt(2).range, sample)));
    const receiver = new vscode.Position(2, sample.indexOf('value.value'));
    const [local] = await execute('vscode.executeDefinitionProvider', uri, receiver);
    const declaration = local.range || local.targetSelectionRange;
    assert.ok(declaration.start.isEqual(new vscode.Position(2, sample.indexOf('value'))));
    const fields = await execute('vscode.executeCompletionItemProvider', uri, receiver.translate(0, 'value.'.length), '.');
    assert.ok(fields.items.some(item => item.label === 'value' && item.detail === 'Int'));
    const edit = await execute('vscode.executeDocumentRenameProvider', uri, receiver, 'reading');
    assert.equal(edit.get(uri).length, 2);
    assert.ok(await vscode.workspace.applyEdit(edit));
    assert.equal(doc.lineAt(2).text, '    let reading = try_parse_int("5"); print(f"ёж😀 {{value}} {f"{reading.value}"}");');
    const nested = '    print(f"🐘 {replace(helper.echo<String>("one"), ';
    assert.ok(await editor.edit(change => change.replace(doc.lineAt(2).range, nested)));
    const tip = (column, trigger) => execute('vscode.executeSignatureHelpProvider', uri,
        new vscode.Position(2, column), trigger);
    const inner = await tip(nested.indexOf('("one"') + 1, '(');
    assert.equal(inner.signatures[inner.activeSignature].label, 'helper.echo<String>(x: String) -> String');
    const outer = await tip(nested.length, ',');
    assert.equal(outer.activeParameter, 1);
    const outerInfo = outer.signatures[outer.activeSignature];
    assert.equal(outerInfo.label, 'replace(text: String, old: String, new: String) -> String');
    assert.equal(outerInfo.parameters[outer.activeParameter].label, 'old: String');
    const partial = '    print(f"🐘 {helper.Row<Array<Int>> { tag: "x", ';
    assert.ok(await editor.edit(change => change.replace(doc.lineAt(2).range, partial)));
    const keys = await execute('vscode.executeCompletionItemProvider', uri, doc.lineAt(2).range.end);
    const remaining = keys.items.filter(c => c.kind === vscode.CompletionItemKind.Field);
    assert.deepEqual(remaining.map(c => [c.label, c.detail]), [['value', 'Array<Int>']]);
    const variants = [
        'enum Read<T> { Missing; Found(T); }',
        'func main() {',
        '    let r = Read<Int>::Found(7);',
        '    match r { Found(item) { print(item); } }',
        '}',
    ];
    const missingArm = waitForDiagnostics(uri, errors => errors.some(d => d.message.includes('missing variants: Missing')));
    const range = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(range, variants.join('\n'))));
    const [incomplete] = await missingArm;
    assert.equal(doc.getText(incomplete.range), 'r');
    const insertion = doc.lineAt(3).range.end.translate(0, -1);
    const arms = await execute('vscode.executeCompletionItemProvider', uri, insertion);
    assert.ok(arms.items.some(c => c.label === 'Missing' && c.detail.includes('::Missing')));
    assert.ok(!arms.items.some(c => c.label === 'Found' && c.detail?.includes('::Found')));
    const complete = waitForDiagnostics(uri, errors => errors.length === 0);
    assert.ok(await editor.edit(change => change.insert(insertion, 'Missing {} ')));
    await complete;
    const arm = new vscode.Position(3, variants[3].indexOf('Found'));
    const [variant] = await execute('vscode.executeDefinitionProvider', uri, arm);
    assert.equal(doc.getText(variant.range || variant.targetSelectionRange), 'Found');
    assert.equal((variant.range || variant.targetSelectionRange).start.line, 0);
    const constructor = new vscode.Position(2, variants[2].indexOf('Found'));
    const choices = await execute('vscode.executeCompletionItemProvider', uri, constructor, ':');
    assert.ok(choices.items.some(c => c.label === 'Found' && c.detail.includes('Found(Int)')));
    const payload = new vscode.Position(3, variants[3].indexOf('item'));
    const rename = await execute('vscode.executeDocumentRenameProvider', uri, payload, 'quantity');
    assert.equal(rename.get(uri).length, 2);
    assert.ok(await vscode.workspace.applyEdit(rename));
    assert.ok(doc.lineAt(3).text.includes('Found(quantity) { print(quantity); }'));
    const propagation = [
        'import std.result;',
        'func wrap<T>(r: Result<T, String>) -> Result<Array<T>, Bool> {',
        '    return ::Ok([r?]);',
        '}',
        'func main() {}',
    ];
    const wrongType = waitForDiagnostics(uri, errors => errors.some(d => d.message.includes('expected Bool, found String')));
    const all = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(all, propagation.join('\n'))));
    const [mismatch] = await wrongType;
    assert.equal(doc.getText(mismatch.range), '?');
    const accepted = waitForDiagnostics(uri, errors => errors.length === 0);
    assert.ok(await editor.edit(change => change.replace(doc.lineAt(1).range, propagation[1].replace('Bool', 'String'))));
    await accepted;
    const [info] = await execute('vscode.executeHoverProvider', uri, mismatch.range.start);
    // The language client renders LSP plaintext with MarkdownString.appendText,
    // which escapes parentheses and > and replaces spaces with &nbsp;.
    const expected = 'std.result.Result<T, String>? -> T; return std.result.Result<Array<T>, String>::Err(String)';
    const hoverText = info.contents.map(item => item.value || item);
    assert.ok(hoverText.includes(new vscode.MarkdownString().appendText(expected).value), JSON.stringify(hoverText));
    const [origin] = await execute('vscode.executeDefinitionProvider', uri, mismatch.range.start);
    assert.ok((origin.uri || origin.targetUri).path.endsWith('/std/result.sak'));
    const shorthand = new vscode.Position(2, propagation[2].indexOf('Ok'));
    const contextual = await execute('vscode.executeCompletionItemProvider', uri, shorthand, ':');
    assert.ok(contextual.items.some(c => c.label === 'Ok' && c.detail.includes('::Ok(Array<T>)')));
    assert.ok(contextual.items.some(c => c.label === 'Err' && c.detail.includes('::Err(String)')));
    const lambda = '    print(array_any([0, 3], item => item > limit));';
    const lambdas = ['func main() {', '    let limit = 2;', lambda, '}'];
    const prior = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(prior, lambdas.join('\n'))));
    const use = new vscode.Position(2, lambda.lastIndexOf('item'));
    const [binding] = await execute('vscode.executeDefinitionProvider', uri, use);
    assert.equal((binding.range || binding.targetSelectionRange).start.character, lambda.indexOf('item'));
    const [capture] = await execute('vscode.executeDefinitionProvider', uri, new vscode.Position(2, lambda.indexOf('limit')));
    assert.equal((capture.range || capture.targetSelectionRange).start.line, 1);
    const [signature] = await execute('vscode.executeHoverProvider', uri, new vscode.Position(2, lambda.indexOf('=>')));
    assert.ok(signature.contents.some(c => (c.value || c).includes('Bool') && (c.value || c).includes('Int')));
    const renamed = await execute('vscode.executeDocumentRenameProvider', uri, use, 'duration');
    assert.equal(renamed.get(uri).length, 2);
    assert.ok(await vscode.workspace.applyEdit(renamed));
    assert.equal(doc.lineAt(2).text, lambda.replaceAll('item', 'duration'));
    const context = [
        'import std.result;',
        'func main() {',
        '    let total: Result<Int, String> = array_fold([3], ::Ok(0), (s, n) => ::Ok(n));',
        '    let xs: Array<String> = array_filter(array_map([1], n => n + 2), x => true);',
        '}',
    ];
    const badResult = waitForDiagnostics(uri, errors => errors.some(d => d.message.includes('expected String, found Int')));
    const previous = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(previous, context.join('\n'))));
    const [body] = await badResult;
    assert.equal(doc.getText(body.range), 'n + 2');
    const corrected = waitForDiagnostics(uri, errors => errors.length === 0);
    assert.ok(await editor.edit(change => change.replace(body.range, 'str(n + 2)')));
    await corrected;
    for (const offset of [context[2].indexOf('Ok'), context[2].lastIndexOf('Ok')]) {
        const seed = await execute('vscode.executeCompletionItemProvider', uri, new vscode.Position(2, offset), ':');
        assert.ok(seed.items.some(c => c.label === 'Ok' && c.detail?.includes('::Ok(Int)')));
        assert.ok(seed.items.some(c => c.label === 'Err' && c.detail?.includes('::Err(String)')));
    }
    const callback = 'func twice(n:Int)->Int{return n+n;} func main(){let data=[1,2]; array_map(data, tw';
    const old = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(old, callback)));
    const workers = await execute('vscode.executeCompletionItemProvider', uri, doc.positionAt(callback.length));
    assert.ok(workers.items.some(c => c.label === 'twice' && c.detail?.includes('twice(n: Int) -> Int')));
    const unformatted = 'func main(){print("ёж😀");}';
    const buffer = new vscode.Range(doc.positionAt(0), doc.positionAt(doc.getText().length));
    assert.ok(await editor.edit(change => change.replace(buffer, unformatted)));
    const opts = { tabSize: 2, insertSpaces: false };
    const formatting = await execute('vscode.executeFormatDocumentProvider', uri, opts);
    // VS Code can split a language server's full-document edit into smaller edits.
    assert.ok(formatting.length);
    assert.ok(await editor.edit(change => {
        for (const edit of formatting) change.replace(edit.range, edit.newText);
    }));
    const eol = doc.eol === vscode.EndOfLine.CRLF ? '\r\n' : '\n';
    assert.equal(doc.getText(), ['func main() {', '    print("ёж😀");', '}', ''].join(eol));
    const secondPass = await execute('vscode.executeFormatDocumentProvider', uri, opts);
    assert.equal(secondPass?.length ?? 0, 0);
    assert.ok(doc.isDirty);
    await execute('workbench.action.files.revert');
    return {ok: true, quickFix: fix.title, editor: vscode.version, client: extension.packageJSON.version, references: refs.length,
            definition: 'helper.sak, nested interpolation, Found, Result::Err, lambda parameter and capture', diagnostic: [diagnostic.message, incomplete.message, mismatch.message, body.message],
            completion: 'echo, value: Int, visible unset fields, missing arm, Found(Int), ::Ok(Array<T>), ::Err(String), fold seed and step, named callback',
            signatureHelp: 'nested generic call and active replace parameter',
            rename: 'reading, quantity, duration', formatting: 'unsaved Unicode document, stable second pass'};
}

exports.run = async () => {
    let result;
    try {
        result = await exercise();
    } catch (error) {
        result = {ok: false, error: String(error.stack || error)};
        throw error;
    } finally {
        fs.writeFileSync(process.env.SAKUST_VSCODE_RESULT, JSON.stringify(result));
    }
};
