# Contributing / コントリビューション

## English

- Bug reports: include Windows version, CPU, what the screen showed, and what you expected.
- Keep one change per pull request. Update both `README.md` and `README.ja.md` for user-facing changes.
- The app must open fast on a Celeron PC. Do not add heavy imports at startup. Do slow work on a thread and pass results through the queue.
- The robot starts from what the user wants to do, not from the state of the PC. A new reply must reduce what the user reads, chooses or types.
- UI text is Japanese, short and plain. Avoid technical words such as "folder path" or "directory".
- Code follows PEP 8.

By contributing, you agree that your contributions are licensed under the MIT License.

## 日本語

- 不具合報告: Windowsのバージョン、CPU、画面に出た内容、期待した動作を書いてください。
- 1つのプルリクエストには1つの変更だけを入れます。利用者から見える変更は、`README.md` と `README.ja.md` の両方を更新します。
- Celeronのパソコンで速く開くことが前提です。起動時に重いモジュールを読み込みません。時間のかかる処理は別スレッドで行い、結果はキューで画面に渡します。
- ロボットは、パソコンの状態ではなく、利用者のやりたいことから話を始めます。新しい会話は、利用者が読むこと、選ぶこと、入力することを減らすものにします。
- 画面の文言は日本語で、短く平易にします。「パス」「ディレクトリ」などの専門用語は使いません。
- コードは PEP 8 に従います。

コントリビューションはMITライセンスで提供されるものとします。
