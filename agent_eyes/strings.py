"""Externalised UI / narration strings.

English is the canonical language. Every user-facing string the wall
shows or speaks lives here so a locale can be added by dropping in one
more dict and setting AGENT_EYES_LANG (e.g. AGENT_EYES_LANG=ja).
"""
import os

STRINGS = {
    "en": {
        "clarify": "Which agent?",
        "offline": "Offline demo",
        "details": "Details",
        "silent": "Audio unavailable. Use the buttons for decisions.",

        "approve": "Approve",
        "reject": "Reject",
        "paused": "Paused",
        "transcript": "Call transcript",
        "link": "link",

        "title": "agent-eyes",
        "summary_error": "Local summary unavailable.",
        "window_error": "No new window on this display. Input cancelled.",
        "hint": "Say “start demo”, “status”, or “stop A”.",
        "call": "Start call",
        "end": "End call",
        "disconnected": "Workspace disconnected.",
        "failed": "Check microphone, Whisper and Irodori.",
        "entry": "Type a command",
        "send": "Send",
        "report": "Report",
        "calc": "Calculate",
        "browse": "Browser",
        "demo": "Start A + B",
        "log": "Activity",
        "decision": "Open Details on the offline demo page? Say yes or no.",
        "waiting": "Waiting for approval",
        "working": "Working",
        "ready": "Ready",
        "done": "Done",
        "idle": "Idle",
        "error": "Task failed",
        "stale_stop": "Old stop request ignored. Say stop all again to stop current work.",
        "stopped": "Stopped",
        "busy": "Already running",
        "started": "Starting A and B",
        "approved": "Opening the link",
        "stop": "Stop all",

        "display_ready": "My virtual display is ready. I never touch the user's screen.",
        "unsupported_task": "Unsupported task: {kind}",
        "report_start": "I'll write a report in TextEdit. First I click the centre of my screen to focus input.",
        "report_line": "Writing line {n}: {line}",
        "report_done": "Report written. It exists only inside my virtual display.",
        "report_default_lines": [
            "Work report",
            "1. I am working inside a virtual display",
            "2. The user's pointer never moves",
            "3. I can run in parallel with other agents",
        ],
        "calc_start": "I'll compute {expr} in Calculator, using keyboard input only.",
        "calc_done": "The result of {expr} is shown in Calculator.",
        "browse_start": "I'll open {url} in Safari and take a look.",
        "browse_done": "Opened the page and scrolled a little.",
        "browser_ready": "My dedicated browser (CDP) is ready. It is a separate instance from the user's browser.",
        "browser_open": "Opening {url}",
        "browser_find_link": "Looking for the \"{text}\" link and clicking it.",
        "browser_link_not_found": "Link not found.",
        "browser_done": "Browser task finished.",
        "voice_reply_calc": "I asked B to do the calculation.",
        "voice_reply_browse": "I asked C to work in the browser.",
        "voice_reply_report": "I asked A to write the report.",
        "voice_reply_fallback": "Got it as a workspace instruction. Try asking for a report, a calculation, or the browser.",
        "voice_event": "Voice instruction: {text} -> {reply}",
    },
    "ja": {
        "clarify": "どの担当ですか？",
        "offline": "オフラインデモ",
        "details": "詳細",
        "silent": "音声を利用できません。判断にはボタンを使ってください。",

        "approve": "承認",
        "reject": "却下",
        "paused": "一時停止中",
        "transcript": "通話記録",
        "link": "リンク",

        "title": "agent-eyes",
        "summary_error": "要約を取得できませんでした。",
        "window_error": "専用画面にウィンドウが開かなかったため、入力を中止しました。",
        "hint": "「デモ開始」「今どこまで？」「Aを止めて」と話しかけてください。",
        "call": "通話開始",
        "end": "通話終了",
        "disconnected": "作業場との接続が切れました。",
        "failed": "マイク、Whisper、Irodoriの接続を確認してください。",
        "entry": "文字で指示",
        "send": "送信",
        "report": "報告書",
        "calc": "計算",
        "browse": "ブラウザ",
        "demo": "AとBを開始",
        "log": "見解ログ",
        "decision": "オフラインのデモで詳細を開きますか？ はい、または、いいえで答えてください。",
        "waiting": "判断待ち",
        "working": "作業中",
        "ready": "準備完了",
        "done": "完了",
        "idle": "待機中",
        "error": "作業に失敗しました",
        "stale_stop": "古い停止指示は適用しませんでした。今の作業を止めるには、もう一度全停止と言ってください。",
        "stopped": "停止しました",
        "busy": "すでに作業中です",
        "started": "AとBを開始します",
        "approved": "リンクを開きます",
        "stop": "全停止",

        "display_ready": "自分の仮想画面を用意しました。ユーザーの画面には触れません",
        "unsupported_task": "未対応のタスクです: {kind}",
        "report_start": "テキストエディットで報告書を書きます。まず画面中央を押して入力先を合わせます",
        "report_line": "{n}行目を書きます: {line}",
        "report_done": "報告書が書けました。内容は仮想画面の中だけにあります",
        "report_default_lines": [
            "作業レポート",
            "1. 仮想画面の中で作業しています",
            "2. ユーザーのポインターは動きません",
            "3. 別のエージェントと並行して進められます",
        ],
        "calc_start": "計算機で {expr} を計算します。キーボード入力だけで進めます",
        "calc_done": "{expr} の結果を計算機に表示しました",
        "browse_start": "Safariで {url} を開いて眺めます",
        "browse_done": "ページを開いて少しスクロールしました",
        "browser_ready": "専用ブラウザ（CDP）を用意しました。ユーザーのブラウザとは別実体です",
        "browser_open": "{url} を開きます",
        "browser_find_link": "「{text}」のリンクを探して押します",
        "browser_link_not_found": "リンクが見つかりませんでした",
        "browser_done": "ブラウザ作業が終わりました",
        "voice_reply_calc": "Bに計算を頼みました",
        "voice_reply_browse": "Cにブラウザ作業を頼みました",
        "voice_reply_report": "Aに報告書を頼みました",
        "voice_reply_fallback": "作業場への指示として受け取りました。報告、計算、ブラウザのどれかで頼んでみてください",
        "voice_event": "声の指示: {text} → {reply}",
    },
}

LANG = os.getenv("AGENT_EYES_LANG", "en")


def t(key, **kw):
    table = STRINGS.get(LANG, STRINGS["en"])
    val = table.get(key, STRINGS["en"].get(key, key))
    if isinstance(val, list):
        return val
    return val.format(**kw) if kw else val
