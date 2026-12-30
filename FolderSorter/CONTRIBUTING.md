# Contributing / コントリビューション

## English

### Issues

- Bug reports: include Windows version, CPU, steps to reproduce, and the error message or a screenshot.
- Feature ideas: describe what the user wants to do, not only the UI change.
- Color correction issues: attach the original photo and the corrected result if you can share them.

### Pull requests

1. Fork and create a branch from `main`.
2. Keep one change per pull request.
3. Test on Windows with `python folder_sorter.py` and with a `build.bat` build.
4. If you change user-facing behavior, update both `README.md` and `README.ja.md`.

### Guidelines

- Target hardware is a Celeron PC with 8 GB RAM. Avoid heavy dependencies and work on the UI thread.
- Never overwrite or permanently delete user photos. Every file operation must be undoable.
- Color correction must stay conservative. Every step needs an upper limit so that no photo is broken.
- UI text is Japanese. Use short, plain sentences and large fonts.
- Code follows PEP 8.

By contributing, you agree that your contributions are licensed under the MIT License.

## 日本語

### Issue

- 不具合報告: Windowsのバージョン、CPU、再現手順、エラーメッセージかスクリーンショットを書いてください。
- 機能の提案: UIの変更だけでなく、利用者が何をしたいかを書いてください。
- 色補正の問題: 共有できる場合は、元の写真と補正後の写真を添付してください。

### プルリクエスト

1. フォークし、`main` からブランチを作ります。
2. 1つのプルリクエストには1つの変更だけを入れます。
3. Windowsで `python folder_sorter.py` と `build.bat` のビルドの両方を確認します。
4. 利用者から見える動作を変えた場合は、`README.md` と `README.ja.md` の両方を更新します。

### 方針

- 対象はCeleron、メモリ8GBのPCです。重い依存ライブラリと、UIスレッドでの重い処理は避けます。
- 利用者の写真を上書きしたり、完全に消したりしません。ファイル操作はすべて戻せるようにします。
- 色補正は控えめにします。どの段階にも上限を設け、写真が破綻しないようにします。
- 画面の文言は日本語です。短く平易な文と、大きな文字にします。
- コードは PEP 8 に従います。

コントリビューションはMITライセンスで提供されるものとします。
