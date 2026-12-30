# Contributing / コントリビューション

## English

### Issues

- Bug reports: include Windows version, CPU, phone maker and model, Android version, steps to reproduce, and a screenshot.
- Attach `data/エラーログ.txt` if it exists. It contains technical details only, not photos.

### Pull requests

1. Fork and create a branch from `main`.
2. Keep one change per pull request.
3. Test on Windows with a real Android phone, and with a `build.bat` build.
4. UI changes without a phone can be checked with the fake phone mode (see README).
5. If you change user-facing behavior, update both `README.md` and `README.ja.md`.

### Guidelines

- All phone access runs on the single `Worker` thread. Do not touch the shell objects from the UI thread.
- Never delete a photo from the phone unless the PC copy exists and its size matches.
- Never overwrite files on the PC.
- Target hardware is a Celeron PC with 8 GB RAM. Keep phone access to the minimum.
- UI text is Japanese. Use short, plain sentences and large fonts.
- Code follows PEP 8.

By contributing, you agree that your contributions are licensed under the MIT License.

## 日本語

### Issue

- 不具合報告: Windowsのバージョン、CPU、スマホのメーカーと機種、Androidのバージョン、再現手順、スクリーンショットを書いてください。
- `data/エラーログ.txt` があれば添付してください。技術的な情報だけで、写真は含みません。

### プルリクエスト

1. フォークし、`main` からブランチを作ります。
2. 1つのプルリクエストには1つの変更だけを入れます。
3. Windowsと実際のAndroidスマホで確認します。`build.bat` のビルドでも確認します。
4. スマホなしで画面を確認する場合は、テスト用スマホのモードを使います（READMEを参照）。
5. 利用者から見える動作を変えた場合は、`README.md` と `README.ja.md` の両方を更新します。

### 方針

- スマホとの通信は、すべて1本の `Worker` スレッドで行います。画面のスレッドからシェルの部品に触れません。
- パソコン側のファイルがあり、大きさが一致しない限り、スマホの写真を削除しません。
- パソコンのファイルを上書きしません。
- 対象はCeleron、メモリ8GBのPCです。スマホとの通信は最小限にします。
- 画面の文言は日本語です。短く平易な文と、大きな文字にします。
- コードは PEP 8 に従います。

コントリビューションはMITライセンスで提供されるものとします。
