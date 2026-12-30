# -*- coding: utf-8 -*-
"""ロボットのことばと、ボタンの文字。

現場で文言を直せるよう、文はすべて config/ことば.txt から読む。
ファイルがなければ、下の初期値で作る。新しい項目は、既存のファイルの最後に足す。
読み込みは起動時と「最初にもどる」を押したときだけなので、速さへの影響はない。
"""
from pathlib import Path

# (項目名, 初期値) の並び。見出しの行は ("#", 見出し)。
DEFAULTS = [
    ("#", "画面"),
    ("title", "写真の整理"),
    ("btn_restart", "最初にもどる"),

    ("#", "あいさつ"),
    ("greet_morning", "おはようございます！"),
    ("greet_day", "こんにちは！"),
    ("greet_evening", "こんばんは！"),
    ("greet_last", "{when}は、{what}。"),
    ("when_today", "今日"),
    ("when_yesterday", "昨日"),
    ("when_date", "{month}月{day}日"),
    ("last_step1", "スマホから写真を入れていましたね"),
    ("last_step2", "写真をクラスごとに分けていましたね"),
    ("last_step3", "写真をさらに分けていましたね"),
    ("last_step3_folder", "「{folder}」の写真を分けていましたね"),
    ("greet_ask", "今日は、何をしましょうか？"),

    ("#", "やりたいことのボタン"),
    ("btn_continue", "前回の続きをしたい（{folder}）"),
    ("btn_import", "撮った写真を、スマホからパソコンに入れたい"),
    ("btn_sort", "まざった写真を、クラスごとに分けたい"),
    ("btn_inside", "クラスの写真を、行事などでさらに分けたい"),
    ("btn_newyear", "新年度のフォルダを作りたい"),
    ("btn_help", "何をすればいいか、わからない"),
    ("btn_bye", "今日はおしまい"),

    ("#", "共通"),
    ("else_ask", "ほかに、何かしましょうか？"),
    ("welcome_back", "おかえりなさい！"),
    ("bye", "お疲れさまでした！\\nまたいつでも呼んでくださいね。"),
    ("wait_scan", "少しお待ちください。\\nパソコンの中を見ています…"),
    ("open_step", "では、{soft}を開きますね。\\n終わったら、閉じてください。また僕が出てきます。"),
    ("soft_step1", "写真を入れるソフト（STEP 1）"),
    ("soft_step2", "クラスごとに分けるソフト（STEP 2）"),
    ("soft_step3", "さらに分けるソフト（STEP 3）"),
    ("btn_yes", "はい"),
    ("btn_no", "いいえ"),
    ("btn_done", "できた"),
    ("btn_next", "次へ"),
    ("btn_understood", "わかりました"),
    ("btn_other", "ほかのことをしたい"),
    ("err_missing", "ごめんなさい。ソフトが見つかりませんでした。\\n管理者に伝えてください。"),
    ("err_open", "ごめんなさい。ソフトを開けませんでした。\\n管理者に伝えてください。"),

    ("#", "スマホから写真を入れる"),
    ("phone_checking", "スマホがつながっているか、\\n確認しています…"),
    ("phone_ok_first", "スマホがつながっていますね。"),
    ("phone_ok_now", "スマホが見えるようになりました！"),
    ("phone_looking", "スマホの中を見てみています。\\nしばらくお待ちください…"),
    ("phone_celeron", "このパソコンだと、少し時間がかかることがあります。\\n余力があれば、もっと速いパソコンに僕を住まわせてください…"),
    ("q_cable", "スマホとパソコンは、\\nUSBケーブルでつながっていますか？"),
    ("do_cable", "では、USBケーブルで、\\nスマホとパソコンをつないでください。\\nつなぎ終わったら、「つないだ」を押してください。"),
    ("btn_connected", "つないだ"),
    ("q_unlock", "スマホの画面のロックは、\\n解除してありますか？"),
    ("do_unlock", "では、スマホの画面のロックを解除してください。\\n解除できたら、「できた」を押してください。"),
    ("q_allow", "スマホに「このデバイスのデータへのアクセスを\\n許可しますか？」という画面は出ていますか？"),
    ("btn_shown", "出ている"),
    ("btn_not_shown", "出ていない"),
    ("do_allow", "その画面の「許可」を押してください。\\n押したら、「押した」を押してください。"),
    ("btn_pressed", "押した"),
    ("do_pull", "スマホの画面のいちばん上を、\\n指で下へなぞってください。\\nお知らせ（通知）が出てきます。"),
    ("q_usb", "「USB」と書かれたお知らせはありますか？\\n（例：「このデバイスをUSBで充電中」）"),
    ("btn_have", "ある"),
    ("btn_have_not", "ない"),
    ("do_usb", "そのお知らせを押して、\\n「ファイル転送」を選んでください。\\n（「ファイルを転送」と書かれていることもあります）"),
    ("do_settings", "スマホの「設定」を開いて、\\nいちばん上の検索欄に「USB」と入力してください。\\n出てきた「USBの設定」を開いて、「ファイル転送」を選んでください。"),
    ("btn_selected", "選んだ"),
    ("#", "スマホの手順が、うまくいかないとき"),
    ("btn_cannot_cable", "つなげない（ケーブルが見つからない、など）"),
    ("cannot_cable", "スマホを買ったときに付いていたケーブルを使ってください。\n充電だけのケーブルでは、写真を見られないことがあります。\n見つからないときは、管理者に相談してください。"),
    ("btn_found_cable", "ケーブルが見つかった"),
    ("btn_cannot_unlock", "解除できない"),
    ("cannot_unlock", "暗証番号や、なぞる形が分からないときは、\nスマホの持ち主に確認してください。"),
    ("btn_unlocked", "解除できた"),
    ("btn_no_allow_button", "「許可」が見つからない"),
    ("cannot_allow", "画面が消えてしまったときは、\nケーブルを一度抜いて、もう一度つないでください。\nもう一度、許可の画面が出てきます。"),
    ("btn_cannot_pull", "うまくできない"),
    ("cannot_pull", "画面のいちばん上の端（時計がある所）に指を置いて、\nそのまま下へ、ゆっくり動かしてください。"),
    ("btn_still_cannot", "それでもできない"),
    ("btn_no_file_transfer", "「ファイル転送」が見つからない"),
    ("cannot_file_transfer", "「ファイル」と書かれた項目を選んでください。\n（例：「ファイルを転送」「ファイル転送 / Android Auto」）\nそれでも見つからないときは、スマホの設定から変えましょう。"),
    ("btn_try_settings", "設定から変えてみる"),
    ("btn_not_found", "見つからない"),
    ("cannot_settings", "ごめんなさい。このスマホでは、手順が少し違うようです。\nくわしい手順の画面で確認するか、管理者に相談してください。"),
    ("btn_from_start", "最初から確認する"),

    ("wait_phone", "ありがとうございます。\\nスマホが見えるまで、少し待ってみますね…"),
    ("phone_still", "まだスマホが見えないようです。\\nケーブルを一度抜いて、もう一度つないでみてください。"),
    ("btn_reconnected", "つなぎ直した"),
    ("btn_detail", "くわしい手順を見たい"),
    ("btn_stop", "今日はやめておく"),
    ("stop_phone", "わかりました。"),

    ("#", "クラスごとに分ける"),
    ("sort_found", "まざった写真が {count} 枚ありますね。"),
    ("sort_none", "いま、まざった写真は見つかりませんでした。\\nスマホの写真を、先にパソコンへ入れますか？"),
    ("btn_yes_import", "はい、スマホから入れたい"),

    ("#", "さらに分ける"),
    ("inside_ask", "分けていない写真があるフォルダは、\\nこんな感じです。\\nあなたの担当はどれでしょうか？"),
    ("inside_item", "{folder}（分けていない写真 {count} 枚）"),
    ("inside_pick", "「{folder}」ですね。"),
    ("btn_not_mine", "この中に、私の担当はありません"),
    ("not_mine", "わかりました。\\n次に開いたときに、もう一度お見せしますね。"),
    ("btn_pick_list", "フォルダの一覧から自分で選びたい"),
    ("inside_none", "分けていない写真があるフォルダは、\\n見つかりませんでした。"),
    ("btn_list", "フォルダの一覧を見たい"),

    ("#", "新年度のフォルダ"),
    ("ny_season", "そういえば、{month}月ですね。"),
    ("ny_ask", "{kind}（{year}年度）のフォルダが、\\nまだありません。作っておきますか？"),
    ("kind_this", "今年度"),
    ("kind_next", "来年度"),
    ("btn_ny_yes", "はい、作りたい"),
    ("btn_later", "あとでにする"),
    ("ny_confirm", "作るフォルダは、この{count}つで合っていますか？"),
    ("btn_ok", "はい、合っています"),
    ("btn_change", "少し変えたい"),
    ("btn_cancel", "やっぱりやめる"),
    ("ny_edit", "作らないフォルダを押してください。\\n押すたびに、「作る」と「作らない」が切り替わります。"),
    ("ny_on", "（作る）"),
    ("ny_off", "（作らない）"),
    ("btn_make", "この内容で作る"),
    ("ny_none", "わかりました。今回は、フォルダを作りません。"),
    ("ny_made", "{count}つのフォルダを作りました！"),
    ("ny_failed", "作れなかったフォルダがあります。\\n管理者に伝えてください。"),
    ("ny_later", "わかりました。{days}日後に、もう一度お聞きしますね。"),
    ("ny_ready", "新年度のフォルダは、もうそろっています。"),

    ("#", "何をすればいいか、わからない"),
    ("help_start", "では、パソコンの様子を見てみますね…"),
    ("help_phone", "スマホがつながっていますね。\\n撮った写真を、パソコンに入れますか？"),
    ("btn_yes_put", "はい、入れたい"),
    ("help_tmp", "まざった写真が {count} 枚あります。\\nクラスごとに分けますか？"),
    ("btn_yes_sort", "はい、分けたい"),
    ("help_done", "お疲れさまでした！\\nいま、仕分けが必要な写真は見つかりませんでした。\\n気になるときは、こちらから確認できます。"),
    ("btn_open_step2", "クラスごとに分けるソフトを開きたい"),
]

HEADER = """# 写真の整理: ロボットのことばと、ボタンの文字
#
# ・「項目名 = 文」の形で書きます。直すのは「=」の右側だけです。
# ・改行したいところには \\n と書きます。
# ・{folder} や {count} など、{ } で囲まれた部分は自動で入れ替わります。消さないでください。
# ・「#」で始まる行は説明です。
# ・保存したら、ソフトの「最初にもどる」を押すと反映されます。
# ・おかしくなったときは、このファイルを消すと、初めの状態に戻ります。
"""


def _defaults_dict():
    return {k: v.replace("\\n", "\n") for k, v in DEFAULTS if k != "#"}


def write_default_file(path: Path):
    lines = [HEADER]
    for k, v in DEFAULTS:
        if k == "#":
            lines.append(f"\n# ---- {v} ----")
        else:
            lines.append(f"{k} = {v}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def load_words(path: Path) -> dict:
    words = _defaults_dict()
    if not path.exists():
        try:
            write_default_file(path)
        except OSError:
            pass
        return words
    found = set()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return words
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip()
        if k in words and v:
            words[k] = v.replace("\\n", "\n")
            found.add(k)
    missing = [(k, v) for k, v in DEFAULTS if k != "#" and k not in found]
    if missing:  # ソフトの更新で増えた項目を、ファイルの最後に足す
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n# ---- 追加された項目 ----\n")
                for k, v in missing:
                    f.write(f"{k} = {v}\n")
        except OSError:
            pass
    return words


class Words:
    """W("項目名", count=3) のように使う。{ } の入れ替えに失敗しても、初期値で表示する。"""

    def __init__(self, path: Path):
        self.path = path
        self.reload()

    def reload(self):
        self.words = load_words(self.path)
        self.base = _defaults_dict()

    def __call__(self, key: str, **kw) -> str:
        text = self.words.get(key, self.base.get(key, key))
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            try:
                return self.base.get(key, key).format(**kw)
            except (KeyError, IndexError, ValueError):
                return text
