# Contributing / コントリビューション

## English

### Issues

- Bug reports: include Windows version, CPU, steps to reproduce, and the error message or a screenshot.
- Feature ideas: describe what the user wants to do, not only the UI change.

### Pull requests

1. Fork and create a branch from `main`.
2. Keep one change per pull request.
3. Test on Windows with `python photo_sorter.py` and with a `build.bat` build.
4. If you change user-facing behavior, update both `README.md` and `README.ja.md`.

### Guidelines

- Target hardware is a Celeron PC with 8 GB RAM. Avoid heavy dependencies and work on the UI thread.
- Never overwrite or permanently delete user photos. Every file operation must be undoable.
- UI text is Japanese. Use short, plain sentences.
- Code follows PEP 8.

By contributing, you agree that your contributions are licensed under the MIT License.

## 日本語

### Issue

- 不具合報告: Windowsのバージョン、CPU、再現手順、エラーメッセージかスクリーンショットを書いてください。
- 機能の提案: UIの変更だけでなく、利用者が何をしたいかを書いてください。

### プルリクエスト

1. フォークし、`main` からブランチを作ります。
2. 1つのプルリクエストには1つの変更だけを入れます。
3. Windowsで `python photo_sorter.py` と `build.bat` のビルドの両方を確認します。
4. 利用者から見える動作を変えた場合は、`README.md` と `README.ja.md` の両方を更新します。

### 方針

- 対象はCeleron、メモリ8GBのPCです。重い依存ライブラリと、UIスレッドでの重い処理は避けます。
- 利用者の写真を上書きしたり、完全に消したりしません。ファイル操作はすべて戻せるようにします。
- 画面の文言は日本語です。短く平易な文にします。
- コードは PEP 8 に従います。

コントリビューションはMITライセンスで提供されるものとします。
