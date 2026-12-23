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
    assert.ok(await editor.edit(change => change.delete(new vscode.Range(pos, doc.lineAt(2).range.end))));
    const list = await execute('vscode.executeCompletionItemProvider', uri, pos, '.');
    assert.ok(list.items.some(item => item.label === 'echo'));
    const sample = '    let r = try_parse_int("5"); print(r.value);';
    assert.ok(await editor.edit(change => change.replace(doc.lineAt(2).range, sample)));
    const value = new vscode.Position(2, sample.indexOf('value'));
    const fields = await execute('vscode.executeCompletionItemProvider', uri, value, '.');
    assert.ok(fields.items.some(item => item.label === 'value' && item.detail === 'Int'));
    const edit = await execute('vscode.executeDocumentRenameProvider', uri, value.translate(0, -2), 'reading');
    assert.equal(edit.get(uri).length, 2);
    assert.ok(await vscode.workspace.applyEdit(edit));
    assert.equal(doc.lineAt(2).text, '    let reading = try_parse_int("5"); print(reading.value);');
    assert.ok(doc.isDirty);
    await execute('workbench.action.files.revert');
    return {ok: true, editor: vscode.version, client: extension.packageJSON.version, references: refs.length,
            definition: 'helper.sak', diagnostic: diagnostic.message, completion: 'echo, value: Int', rename: 'reading'};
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
