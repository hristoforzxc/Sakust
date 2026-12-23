const vscode = require('vscode');
const { LanguageClient } = require('vscode-languageclient/node');

let client;

async function activate(context) {
    const command = vscode.workspace.getConfiguration('sakust').get('serverPath', 'sakust');
    const files = vscode.workspace.createFileSystemWatcher('**/{*.sak,sakust.toml,sakust.lock}');
    context.subscriptions.push(files);
    // Omitting transport uses the executable's stdin/stdout without an extra --stdio flag.
    client = new LanguageClient('sakust', 'Sakust', { command, args: ['lsp'] }, {
        documentSelector: [{ language: 'sakust', scheme: 'file' }],
        synchronize: { fileEvents: files },
    });
    try {
        await client.start();
    } catch (error) {
        const action = 'Set executable path';
        vscode.window.showErrorMessage(`Cannot start ${command} lsp. Check that Sakust is installed.`, action)
            .then(choice => {
                if (choice === action) return vscode.commands.executeCommand('workbench.action.openSettings', 'sakust.serverPath');
            });
        throw error;
    }
}

function deactivate() {
    return client?.dispose();
}

module.exports = { activate, deactivate };
