# Sakust for VS Code

Open a local `.sak` file to check unsaved code, look up types, jump to definitions (F12), find references (Shift+F12) and list declarations (Ctrl+Shift+O). After `import std.sort;` type `std.sort.` inside a function to see public members.

Type `replace("abc", ` to see the signature with `old: String` highlighted. A comma moves to the next parameter. Closing a nested call returns to its caller. Use **Trigger Parameter Hints** (Ctrl+Shift+Space on Windows and Linux) to reopen the hint. This feature requires a Sakust CLI that advertises `signatureHelpProvider`.

If a diagnostic offers one spelling correction, place the cursor on the misspelled name and press **Ctrl+.** to apply the quick fix. The edit changes just that occurrence. For example, type `prnit(1);` in `main` and apply the suggested `print` correction. Ctrl+Z undoes it.

Use Ctrl+Space in an expression for locals or after `.` for accessible fields. After `import std.option;` try `Option<Int>::` for variants. Inside `match`, press Ctrl+Space between arms to see the remaining cases. F12 on a constructor or arm leads to the variant declaration. F2 renames a parameter, loop variable, `match` binding or local variable. Sakust checks the edited source in memory and refuses an edit that would make a reference point to another declaration, even if the types match.

Inside a function returning `Result<Int, String>`, type `return ::` and press Ctrl+Space for `Ok(Int)` and `Err(String)`. Hover over `?` to see the extracted type and the early return. F12 on `?` opens `Err` or `None` in the installed standard library. [Walkthrough in Russian](https://github.com/hristoforzxc/Sakust/blob/main/course/32-propagation.md).

Run **Format Document** from the command palette to format the current buffer. The formatter uses four spaces and the same syntax rules as `sakust fmt`. It can format a file with type errors and leaves incomplete syntax untouched. Select **Sakust** in **Format Document With…** if another extension is configured for `.sak` files.

Install the CLI from the [Sakust repository](https://github.com/hristoforzxc/Sakust). Run `sakust lsp --help` to confirm that the installed version includes the language server. If the executable is outside `PATH`, set **Sakust: Server Path** in user settings to its absolute path (e.g. `C:\dev\Sakust\.venv\Scripts\sakust.exe` or `/home/me/Sakust/.venv/bin/sakust`), then reload the window. Use the executable alone, without quotes or arguments. The client runs `sakust lsp` over stdio in trusted workspaces. Checking works with the portable Windows x64 CLI or a Python 3.11+ installation. No C compiler is needed for editor features. In the Windows kit, select `cli/sakust.exe` and keep the `runtime` directory beside it.

The server checks a file and its imports. Each root reports its first error. Fix it to restore semantic navigation. References cover successfully checked open roots and their imports. A dependency edit affects callers before saving; once saved, review the change and update the consumer's lock with `sakust lock DIR`.

## Build from the repository root

Use Node.js 22 and npm. VS Code installs the VSIX with its own copy of the language client.

```sh
npm --prefix editors/vscode ci --ignore-scripts
npm --prefix editors/vscode run package
code --install-extension editors/vscode/sakust-0.3.0.vsix
```

[Практикум по навигации и диагностике на русском](https://github.com/hristoforzxc/Sakust/blob/main/course/27-editor.md)
