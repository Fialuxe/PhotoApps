# -*- coding: utf-8 -*-
"""4つのソフトを、まとめて並列にビルドする。

使い方: build_all.bat から呼ばれる。  python build_all.py [同時に作る数]
出来上がり: release/PhotoApps/ に4つのフォルダが並ぶ。
すでに release がある場合、各ソフトの config と data は残し、プログラムだけを入れ替える。
"""
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RELEASE = ROOT / "release" / "PhotoApps"
LOGS = ROOT / "build_logs"
WORK = ROOT / "build_work"
DOCS = ["README.md", "README.ja.md", "LICENSE", "THIRD_PARTY_NOTICES.md"]

COMMON = ["--noconfirm", "--clean", "--windowed",
          "--exclude-module", "unittest", "--exclude-module", "pydoc"]
WIN32 = ["--hidden-import", "pythoncom", "--hidden-import", "win32com.client"]

PROJECTS = {
    "PhotoHub": ("photo_hub.py", WIN32 + ["--exclude-module", "tkinter",
                                         "--exclude-module", "numpy",
                                         "--exclude-module", "PIL"]),
    "PhoneImporter": ("phone_importer.py", WIN32 + ["--hidden-import", "comtypes",
                                                   "--exclude-module", "tkinter"]),
    "PhotoSorter": ("photo_sorter.py", ["--exclude-module", "tkinter"]),
    "FolderSorter": ("folder_sorter.py", ["--exclude-module", "tkinter"]),
}


def build(name: str) -> tuple:
    script, extra = PROJECTS[name]
    src = ROOT / name
    work = WORK / name
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    # 並列で動かしても互いの一時ファイルがぶつからないよう、置き場所を分ける
    env["PYINSTALLER_CONFIG_DIR"] = str(work / "config")
    cmd = [sys.executable, "-m", "PyInstaller", *COMMON, *extra, "--name", name,
           "--workpath", str(work / "build"), "--distpath", str(work / "dist"),
           "--specpath", str(work), str(src / script)]
    LOGS.mkdir(exist_ok=True)
    t0 = time.time()
    with open(LOGS / f"{name}.log", "w", encoding="utf-8", errors="replace") as log:
        r = subprocess.run(cmd, cwd=str(src), stdout=log, stderr=subprocess.STDOUT, env=env)
    return name, r.returncode, time.time() - t0


def install(name: str):
    """出来上がったものを release に置く。設定と写真のフォルダは残す。"""
    built = WORK / name / "dist" / name
    target = RELEASE / name
    target.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(target / "_internal", ignore_errors=True)
    for item in built.iterdir():
        dst = target / item.name
        if item.is_dir():
            shutil.copytree(item, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst)
    for d in DOCS:
        if (ROOT / name / d).is_file():
            shutil.copy2(ROOT / name / d, target / d)


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else min(4, os.cpu_count() or 1)
    print(f"4つのソフトを、{workers} 個ずつ同時にビルドします。")
    print(f"記録: {LOGS}\n")
    t0 = time.time()
    ok, ng = [], []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(build, n) for n in PROJECTS]
        for f in as_completed(futs):
            name, code, sec = f.result()
            if code == 0:
                install(name)
                ok.append(name)
                print(f"  完了  {name}（{sec:.0f} 秒）")
            else:
                ng.append(name)
                print(f"  失敗  {name}  → build_logs\\{name}.log を確認してください")
    print(f"\n全体: {time.time() - t0:.0f} 秒")
    if ok:
        print(f"出来上がり: {RELEASE}")
    if ng:
        print("失敗したもの: " + ", ".join(ng))
        sys.exit(1)


if __name__ == "__main__":
    main()
