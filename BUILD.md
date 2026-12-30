# まとめてビルドする / Build all

## 日本語

4つのフォルダと同じ場所で `build_all.bat` を実行します。

```
build_all.bat        （CPUの数に合わせて、最大4つ同時に作る）
build_all.bat 2      （同時に作る数を指定する）
```

- 仮想環境（.venv）は、この場所に1つだけ作ります。各フォルダに移動する必要はありません。
- 出来上がりは `release\PhotoApps\` に、4つのフォルダが並んだ形で置かれます。
- `release\PhotoApps` をそのまま利用PCへコピーします。
- 2回目以降は、各ソフトの `config` と `data` を残し、プログラムだけを入れ替えます。
- 失敗したときは `build_logs\` の記録を確認します。

## English

Run `build_all.bat` in the folder that contains the four project folders.

- One shared virtual environment (.venv) is created here.
- Builds run in parallel (up to 4, or the number given as the first argument).
- Output: `release\PhotoApps\` with the four apps side by side. Copy this folder to the target PC.
- On later builds, each app's `config` and `data` are kept and only the program files are replaced.
- Logs are written to `build_logs\`.
