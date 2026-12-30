# PhotoApps（写真の整理）

スマホで撮った写真を、パソコンに入れて、グループごと・行事ごとに分けるための Windows 11 アプリです。
パソコンが得意でない人が、低スペックのPC (Celeron / 8GB) で使うことを想定しています。

**何を押せばいいか迷ったら、案内役の「せいりロボ」を開きます。**

<img src="docs/images/photohub_menu.png" width="720" alt="せいりロボが「今日は、何をしましょうか？」と聞いている画面">

## 使い方は3ステップ

| | やりたいこと | 使うアプリ |
|---|---|---|
| STEP 1 | 写真をスマホからパソコンに入れる | PhoneImporter |
| STEP 2 | まざった写真をグループごとに分ける | PhotoSorter |
| STEP 3 | 行事などでさらに分ける | FolderSorter |

### STEP 1: スマホから入れる（[PhoneImporter](PhoneImporter/README.ja.md)）

取り込みたい日にチェックを入れて、「パソコンに取り込む」を押します。スマホの写真は消えません。

<img src="docs/images/phoneimporter.png" width="720" alt="撮影日ごとに写真が並ぶ取り込み画面">

### STEP 2: グループごとに分ける（[PhotoSorter](PhotoSorter/README.ja.md)）

写真を見て、下の大きなボタンを押すだけです。間違えたら「戻す」を押します。

<img src="docs/images/photosorter.png" width="720" alt="写真の下にグループのボタンが並ぶ仕分け画面">

### STEP 3: 行事などで分ける（[FolderSorter](FolderSorter/README.ja.md)）

フォルダを選びます。

<img src="docs/images/foldersorter_home.png" width="720" alt="グループごとのフォルダが並ぶ画面">

写真を見て、下のフォルダ（運動会、遠足など）を押します。

<img src="docs/images/foldersorter_sort.png" width="720" alt="写真の下に行事フォルダが並ぶ画面">

## インストール

作業するPC（インターネットにつながる Windows 11）で1回だけ作り、使うPCへコピーします。

1. [Python 3.12](https://www.python.org/downloads/windows/) を入れます。最初の画面で **Add python.exe to PATH** にチェックを入れます。
2. このページの緑色の **Code** ボタンから **Download ZIP** を押し、ZIPを展開します。
3. 展開したフォルダの `build_all.bat` をダブルクリックして、終わるまで待ちます。
4. できた `release\PhotoApps` フォルダを、使うPCへコピーします。使うPCに Python は要りません。
5. 使うPCでは `PhotoHub\PhotoHub.exe` を開きます。

詳しくは [BUILD.md](BUILD.md) を見てください。

## 印刷して置いておく早見表

[docs/hayamihyo.html](docs/hayamihyo.html) をダウンロードし、ブラウザで開いて印刷します（A4 1枚）。

<img src="docs/images/hayamihyo.png" width="360" alt="STEP 1から3の早見表">

## 注意

- グループ名（Aぐみ〜Dぐみ）は、各アプリの「設定」で変えられます。
- 写真と設定はコミットしないでください。`config/` と `data/` は `.gitignore` で除外しています。
- 画面の画像はテスト環境で撮ったもので、写真はダミーのイラストです。Windowsでは文字の見た目が少し違います。

## License

MIT（各アプリのサードパーティ表記は、各フォルダの THIRD_PARTY_NOTICES.md）
