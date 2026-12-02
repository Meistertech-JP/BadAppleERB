# 配布アーカイブの再構築 / Rebuilding release archives

## 日本語

v1.0.1 は PyEmuera 3.1.0 の公式バイナリーを使用する。映像の数値モデル、ERB、起動スクリプト、PyPy は変更しない。

Linux のビルド環境に Python 3.12、DejaVu Sans Mono、Noto Sans CJK を準備し、以下を実行する。

```sh
python3 -m pip install -r requirements-build.txt
python3 download_pypy.py --out upstream
python3 upgrade_runtime.py --upstream-dir upstream --out deliverables
```

公式エンジンと PyPy のハッシュ、固定モデルの Git blob、全6,573フレームの明度、シーク、メニュー操作、両再生方式の全編端末出力、UTF-8 起動補助処理を検査してから梱包する。失敗時には配布物を作らない。旧版の検証記録は v1.0.0 の記録として保存する。旧版を再構築する場合は v1.0.0 のタグを使用する。

## English

v1.0.1 uses the official PyEmuera 3.1.0 engine with the same numerical model, ERB, launchers and PyPy. Prepare Python 3.12, DejaVu Sans Mono and Noto Sans CJK on a Linux build host, then run the commands above. The builder checks the engine and PyPy hashes, frozen blobs, all 6,573 logical frames, seeks, menus, both full-length playback modes, and UTF-8 bootstrap behavior before packaging. A failed check prevents packaging. Historical evidence remains scoped to v1.0.0; use that tag to rebuild the old release.
