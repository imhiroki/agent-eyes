# Agent Wall — 見えるエージェント作業場

会話しながら頼むと、エージェントが **あなたのデスクトップを占有せずに** 別の画面で作業し、その様子を並べて眺められる作業場の試作です。

![concept](docs/concept.md)

## 何ができるか

- **隔離された作業環境が並行する**: 同一 macOS セッションにはシステムポインターとフォーカスが1つしかないため、実ポインターでの真の並行はできません。Agent Wall は「エージェントごとの隔離環境」で並行を実現します。
  - 形態1: [Agent Screen](https://github.com/Fanzzzd/agent-screen) の仮想ディスプレイ（エージェントごとに1枚、背景入力のみ）
  - 形態2: CDP で操作する専用 Chromium（ユーザーのブラウザとは別実体、Docker 上で動作）
- **専用ポインター**: エージェントごとに色と名前のついた合成ポインターを作業場ビュー上に描画します。ブラウザ形態ではページ内にも同じポインターを注入します。
- **非干渉**: ユーザーの実ポインター・フォーカス・画面は一切使いません（背景入力のみ、`real_input` は使用しません）。
- **見解の流れ**: 各エージェントが「今なにを・なぜしているか」を一文ずつビュー下部に流します。結果だけでなく理由が見えます。
- **声の入口**: 指示テキスト（既存のセイバー音声会話基盤の whisper 認識結果、または入力欄）を受けて作業を開始し、状態は Irodori TTS（ローカルの Saber TTS サーバー `127.0.0.1:18950`）で音声応答します。

## 動かし方

前提: macOS (Apple Silicon)、Python 3.9+、Docker。

1. Agent Screen を入れる（仮想ディスプレイ形態用）
   - 公式 DMG を https://github.com/Fanzzzd/agent-screen/releases から入れて `/Applications` へ。
   - 初回は Agent Screen の設定画面で **画面収録** と **アクセシビリティ** の許可が必要です（macOS の仕様上、ユーザー本人の操作でのみ許可できます）。
2. ブラウザ形態用の Chromium を立てる
   ```sh
   docker run -d --name agentwall-chrome -p 9223:9222 zenika/alpine-chrome \
     --remote-debugging-address=0.0.0.0 --remote-debugging-port=9222 --no-sandbox --disable-gpu about:blank
   ```
3. 作業場を起動する
   ```sh
   ./run.sh   # http://127.0.0.1:8765
   ```
4. ブラウザで `http://127.0.0.1:8765` を開き、「デモ一斉開始」か各タスクボタン、または声の入口欄から指示します。

## 構成

- `agentwall/server.py` — 作業場ビュー（タイル表示・合成ポインター・見解ログ・音声入口）
- `agentwall/worker.py` — Agent Screen 仮想ディスプレイで働くワーカー（MCP 経由、背景入力のみ）
- `agentwall/browser_worker.py` — CDP で専用 Chromium を操作するワーカー（ページ内合成カーソル）
- `agentwall/mcp_client.py` / `agentwall/cdp.py` — 依存ライブラリなしの最小クライアント

## 注意

- Agent Screen は SkyLight / CGVirtualDisplay 等の **私的 macOS API** に依存します。macOS の更新で壊れる可能性があります。App Store 配布はできません。
- 仮想ディスプレイ形態は画面収録・アクセシビリティ許可が前提です。許可がない場合、そのタイルはエラー表示になり、ブラウザ形態のみ動作します。
- 音声応答は Irodori TTS サーバーがローカルで動いている場合のみ有効です（無い場合は無音で動作します）。

## 帰属とライセンス

- 画面操作の思想と土台: [Freefall](https://github.com/walidboulanouar/freefall)（MIT）— モデル非依存の音声＋画面エージェントの設計を参考にしました。
- 仮想ディスプレイと背景入力: [Agent Screen](https://github.com/Fanzzzd/agent-screen)（MIT）。背景入力のレシピは [trycua/cua](https://github.com/trycua/cua)（MIT）由来です。
- 音声合成: Irodori TTS（ローカル基盤、別プロジェクト）。
- 本リポジトリのコードは MIT ライセンスです（`LICENSE` 参照）。
