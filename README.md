# PhotoApps

撮った写真をグループごとに整理する Windows 11 向けアプリ一式です。
低スペックのPC (Celeron / 8GB) と、パソコンが得意でない利用者を想定しています。

| フォルダ | 役割 |
|---|---|
| [PhotoHub](PhotoHub/README.ja.md) | 案内役。やりたいことを聞いて、ほかのアプリを開く |
| [PhoneImporter](PhoneImporter/README.ja.md) | STEP 1: スマホからPCへ取り込む |
| [PhotoSorter](PhotoSorter/README.ja.md) | STEP 2: クラスごとに分ける |
| [FolderSorter](FolderSorter/README.ja.md) | STEP 3: 行事などでさらに分ける |

- まとめてビルド: `build_all.bat` をダブルクリック ([BUILD.md](BUILD.md))
- 利用者向け早見表: [docs/hayamihyo.html](docs/hayamihyo.html) (ブラウザで開いて印刷)

**写真と設定はコミットしないでください。** `config/` と `data/` は `.gitignore` で除外しています。

## License

MIT (各アプリのサードパーティ表記は各フォルダの THIRD_PARTY_NOTICES.md)
