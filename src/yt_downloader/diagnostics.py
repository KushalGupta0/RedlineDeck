"""yt-dlp error classification, argument sanitizers, and recovery transformations."""

import os

ISSUE_DETAILS: dict[str, dict[str, str]] = {
    "subtitle_rate_limit": {
        "title": "Subtitle Download Blocked (HTTP 429)",
        "message": (
            "YouTube rate-limited the auto-caption / subtitle endpoint (timedtext 429). "
            "The video stream itself is unaffected — retry without subtitles, or use cookies."
        ),
    },
    "dpapi": {
        "title": "Windows Chromium DPAPI Block",
        "message": (
            "Chrome/Edge/Brave on Windows uses App-Bound Encryption, blocking external "
            "cookie decryption (yt-dlp #10927). Use an exported cookies.txt file or Firefox."
        ),
    },
    "bot_check": {
        "title": "YouTube Bot Verification",
        "message": (
            "YouTube asked to 'Sign in to confirm you're not a bot'. Provide cookies.txt, "
            "switch to Firefox cookies, or retry with throttling and an alternate client."
        ),
    },
    "rate_limit": {
        "title": "HTTP 429 Too Many Requests",
        "message": (
            "YouTube temporarily rate-limited requests from your IP. Retry with stronger "
            "sleep intervals (-t sleep) or authenticated cookies."
        ),
    },
    "js_runtime": {
        "title": "Missing JavaScript Runtime",
        "message": (
            "yt-dlp could not run a JS runtime (Deno) to solve YouTube EJS challenges. "
            "Ensure Deno is installed or enable remote EJS components."
        ),
    },
    "page_reload": {
        "title": "Client Requested Page Reload",
        "message": "The active YouTube player client returned a reload error. Try 'default,-tv'.",
    },
    "format_unavailable": {
        "title": "Requested Format Unavailable",
        "message": "The chosen format code is unavailable for this video. Fallback to 'bv*+ba/b'.",
    },
    "ffmpeg_missing": {
        "title": "FFmpeg Not Available",
        "message": (
            "FFmpeg is required for merging streams, extracting audio, "
            "and embedding metadata/subtitles."
        ),
    },
}


def strip_arg_with_value(args: list[str], flags: tuple[str, ...]) -> list[str]:
    """Return a copy of args removing any matching flag and its accompanying value."""
    result: list[str] = []
    skip_next = False
    for idx, arg in enumerate(args):
        if skip_next:
            skip_next = False
            continue
        if any(arg.startswith(f"{flag}=") for flag in flags):
            continue
        if arg in flags:
            if idx + 1 < len(args):
                skip_next = True
            continue
        result.append(arg)
    return result


def strip_flag(args: list[str], flags: tuple[str, ...]) -> list[str]:
    """Return a copy of args with standalone boolean flags removed."""
    return [arg for arg in args if arg not in flags]


def diagnose_ytdlp_output(output_text: str) -> list[str]:
    """Identify known yt-dlp / YouTube failure categories from captured command output."""
    issues: list[str] = []
    lower = output_text.lower()

    if "failed to decrypt with dpapi" in lower or "issues/10927" in lower:
        issues.append("dpapi")
    if "sign in to confirm you" in lower or "not a bot" in lower:
        issues.append("bot_check")
    if "unable to download video subtitles" in lower and (
        "429" in lower or "too many requests" in lower
    ):
        issues.append("subtitle_rate_limit")
    if "http error 429" in lower or "too many requests" in lower:
        issues.append("rate_limit")
    if "no supported javascript runtime" in lower or ("ejs" in lower and "challenge" in lower):
        issues.append("js_runtime")
    if "the page needs to be reloaded" in lower:
        issues.append("page_reload")
    if "requested format is not available" in lower:
        issues.append("format_unavailable")
    if "ffmpeg" in lower and ("not found" in lower or "is not installed" in lower):
        issues.append("ffmpeg_missing")

    return issues


def apply_recovery_strategy(
    args: list[str],
    strategy: str,
    *,
    cookies_file: str | None = None,
) -> list[str]:
    """
    Transform a failed yt-dlp argument list using a named recovery strategy:
    - 'cookies_file': inject --cookies <path> and drop browser cookies
    - 'firefox': switch to --cookies-from-browser firefox
    - 'sleep_default_no_tv': apply -t sleep delays + default,-tv client without browser cookies
    - 'no_subtitles': disable subtitle flags to bypass timedtext 429 errors
    - 'best_format': replace --format with bv*+ba/b
    - 'remote_ejs': add --remote-components ejs:github
    """
    updated = list(args)

    if strategy == "cookies_file":
        if not cookies_file or not os.path.isfile(cookies_file):
            raise ValueError(f"Cookies file not found: {cookies_file}")
        updated = strip_arg_with_value(updated, ("--cookies-from-browser", "--cookies"))
        updated = strip_flag(updated, ("--no-cookies-from-browser",))
        return ["--cookies", cookies_file, *updated]

    if strategy == "firefox":
        updated = strip_arg_with_value(updated, ("--cookies-from-browser", "--cookies"))
        updated = strip_flag(updated, ("--no-cookies-from-browser",))
        return ["--cookies-from-browser", "firefox", *updated]

    if strategy == "sleep_default_no_tv":
        updated = strip_arg_with_value(
            updated,
            (
                "--cookies-from-browser",
                "--sleep-requests",
                "--sleep-subtitles",
                "--sleep-interval",
                "--max-sleep-interval",
                "--extractor-args",
            ),
        )
        return [
            "--no-cookies-from-browser",
            "--sleep-subtitles",
            "5",
            "--sleep-requests",
            "1.5",
            "--sleep-interval",
            "10",
            "--max-sleep-interval",
            "20",
            "--extractor-args",
            "youtube:player_client=default,-tv",
            *updated,
        ]

    if strategy == "no_subtitles":
        updated = strip_arg_with_value(
            updated, ("--sub-langs", "--sub-lang", "--convert-subs", "--sleep-subtitles")
        )
        updated = strip_flag(
            updated,
            (
                "--write-subs",
                "--write-sub",
                "--no-write-subs",
                "--write-auto-subs",
                "--write-auto-sub",
                "--no-write-auto-subs",
                "--embed-subs",
            ),
        )
        return ["--no-write-subs", "--no-write-auto-subs", *updated]

    if strategy == "best_format":
        updated = strip_arg_with_value(updated, ("--format", "-f"))
        return ["--format", "bv*+ba/b", *updated]

    if strategy == "remote_ejs":
        updated = strip_arg_with_value(updated, ("--remote-components",))
        return ["--remote-components", "ejs:github", *updated]

    raise ValueError(f"Unknown recovery strategy: {strategy}")
