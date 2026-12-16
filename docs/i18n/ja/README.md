# agent-eyes

[英語原文（401d8ef）](https://github.com/imhiroki/agent-eyes/blob/401d8ef/README.md) の抜粋訳です。制約は[最新の英語版](../../../README.md)をご確認ください。

AとBにはmacOS 15以降のApple Silicon搭載MacとAgent Screenが必要です。仮想画面では同じユーザーアカウントを使います。Cには専用のChromiumを使います。

[英語版](../../../README.md) · [デモ要件](REQUIREMENTS.md) · [構想](concept.md)

通話を始めて「デモ開始」と話すと、Aが報告書を書き、Bが計算します。「今どこまで？」「Aだけ止めて」「全部止めて」と話しかけてください。各タイルでは決められた手順を実行します。

whisper.cppをインストールし、環境変数 `AGENT_EYES_MODEL` に多言語モデルのパスを指定します。環境変数 `AGENT_EYES_TTS_URL` にIrodoriの音声合成用URLを指定します。日本語で起動するには `AGENT_EYES_LANG=ja AGENT_EYES_PORT=8766 ./run.sh` を実行し、Chromeで http://127.0.0.1:8766 を開いてマイクを許可してください。通話を終了しても作業は続きます。

ブラウザの要約を使う場合は、Python 3.12で `requirements.txt` をインストールし、`AGENT_EYES_LLM` にローカルサーバー（127.0.0.1:11434）のモデル名を指定します。ページの先頭4,000文字までを送ります。

## 動かし方

Apple Silicon搭載のMacとPython 3.9以上を使います。ブラウザの起動例ではDockerを使います。

1. Agent Screen を入れる（仮想ディスプレイ形態用）
   - 公式 DMG を https://github.com/Fanzzzd/agent-screen/releases から入れて `/Applications` へ。
   - 初回は Agent Screen の設定画面で「画面収録」と「アクセシビリティ」の許可が必要です（macOS の仕様上、ユーザー本人の操作でのみ許可できます）。
2. ブラウザ形態用の Chromium を立てる
   ```sh
   docker run -d --name agent-eyes-chrome -p 127.0.0.1:9224:9222 zenika/alpine-chrome \
     --remote-debugging-address=0.0.0.0 --remote-debugging-port=9222 --no-sandbox --disable-gpu about:blank
   ```
3. 作業場を起動する
   ```sh
   AGENT_EYES_LANG=ja ./run.sh   # http://127.0.0.1:8766
   ```
4. ブラウザで `http://127.0.0.1:8766` を開き、「AとBを開始」か各タスクボタン、または声の入口欄から指示します。

「承認デモ」で専用ブラウザのオフライン画面を開き、「はい」で詳細を表示、「いいえ」で中止します。外部サイトへの移動は無効です。
