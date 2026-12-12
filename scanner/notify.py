"""Gmail SMTP 이메일. 자격증명은 환경변수(GitHub Secrets)에서만 읽습니다."""
from __future__ import annotations
import os
import smtplib
import html
from email.message import EmailMessage

TH = ("background:#f1f3f5;padding:7px 9px;text-align:left;"
      "border-bottom:2px solid #dee2e6;font-size:12px;white-space:nowrap")
TD = "padding:7px 9px;border-bottom:1px solid #f1f3f5;font-size:13px;white-space:nowrap"
TDR = TD + ";text-align:right;font-variant-numeric:tabular-nums"


def _rows(buys: list[dict]) -> str:
    out = []
    for b in buys:
        out.append(
            "<tr>"
            f"<td style='{TD}'><b>{html.escape(str(b['ticker']))}</b></td>"
            f"<td style='{TD};color:#495057'>{html.escape(str(b.get('name') or '')[:26])}</td>"
            f"<td style='{TDR}'>{b['close']:,.2f}</td>"
            f"<td style='{TDR}'>{b['support']:,.2f}</td>"
            f"<td style='{TDR};color:#1864ab;font-weight:600'>+{b['buffer_pct']:.2f}%</td>"
            f"<td style='{TDR}'>{b['rsi']:.1f}</td>"
            f"<td style='{TD};color:#868e96;font-size:11px'>{html.escape(str(b.get('support_source') or ''))}</td>"
            f"<td style='{TD};color:#495057'>{html.escape(str(b.get('sector') or ''))}</td>"
            "</tr>")
    return "".join(out)


def build_html(buys: list[dict], rejects: list[dict], session, cfg) -> str:
    hold = "/".join(str(d) for d in cfg.TARGET_HOLD_DAYS)
    if buys:
        table = (
            "<table style='border-collapse:collapse;width:100%;max-width:800px'>"
            "<thead><tr>"
            f"<th style='{TH}'>티커</th><th style='{TH}'>종목</th><th style='{TH}'>종가</th>"
            f"<th style='{TH}'>지지선</th><th style='{TH}'>buffer</th><th style='{TH}'>RSI</th>"
            f"<th style='{TH}'>지지선종류</th><th style='{TH}'>섹터</th>"
            "</tr></thead><tbody>" + _rows(buys) + "</tbody></table>")
        head = f"<p style='margin:0 0 14px'><b>BUY {len(buys)}건</b> · 확정 일봉 {session.date()}</p>"
    else:
        table = "<p style='color:#868e96'>조건을 통과한 종목이 없습니다.</p>"
        head = f"<p style='margin:0 0 14px'><b>BUY 0건</b> · 확정 일봉 {session.date()}</p>"

    near = [r for r in rejects
            if str(r.get("reject_reason", "")).startswith("buffer_low")]
    near.sort(key=lambda z: -(z.get("buffer_pct") or -99))
    near_html = ""
    if near:
        items = "".join(
            f"<li>{html.escape(str(r['ticker']))} — buffer {r['buffer_pct']:.2f}%, "
            f"RSI {r['rsi']:.1f}</li>" for r in near[:cfg.NOTIFY_TOP_REJECTS])
        near_html = ("<p style='margin:18px 0 6px;font-size:13px;color:#495057'>"
                     f"<b>아깝게 탈락</b> (STRONG BULL DIV + buffer &lt; {cfg.BUFFER_MIN}%)</p>"
                     f"<ul style='margin:0;font-size:12px;color:#868e96'>{items}</ul>")

    nrej = len(rejects)
    return f"""<div style="font-family:-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif;color:#212529">
{head}{table}{near_html}
<p style="margin:20px 0 4px;font-size:12px;color:#868e96;line-height:1.7">
엔진: 원본 STRONG BULL DIV v4.1 (IWV 섹터별 상위 {cfg.TOP_N}, 쿨다운 {cfg.LABEL_COOLDOWN}봉)<br>
필터: buffer {cfg.BUFFER_MIN}~{cfg.BUFFER_MAX}% · RSI ≥ {cfg.RSI_MIN} · COMPRESSION 배제
 → 신호 {len(buys)+nrej}건 중 {len(buys)}건 통과<br>
기준 보유기간 {hold}거래일. <b>진입은 다음 거래일 시가</b>입니다 — 위 종가로는 체결되지 않습니다.<br>
필터 근거는 16건·2주 표본입니다. <code>tools/validate.py</code> 재검증 전에는 확정된 엣지가 아닙니다.
</p></div>"""


def send(buys: list[dict], rejects: list[dict], session, cfg) -> None:
    user = os.environ.get("GMAIL_USER")
    pw = os.environ.get("GMAIL_APP_PASSWORD")
    to = os.environ.get("MAIL_TO") or user
    if not (user and pw and to):
        print("메일 환경변수 없음(GMAIL_USER/GMAIL_APP_PASSWORD/MAIL_TO) — 발송 건너뜀")
        return
    if not buys and not cfg.NOTIFY_ON_EMPTY:
        print("0건 + NOTIFY_ON_EMPTY=False — 발송 건너뜀")
        return

    tick = ", ".join(b["ticker"] for b in buys[:6])
    if len(buys) > 6:
        tick += f" +{len(buys)-6}"
    subject = f"[BB Swing] {session.date()} BUY {len(buys)}건" + (f" — {tick}" if buys else "")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to
    msg.set_content(
        f"BUY {len(buys)}건 (확정 일봉 {session.date()})\n\n"
        + "\n".join(f"{b['ticker']}  종가 {b['close']}  지지선 {b['support']}  "
                    f"buffer +{b['buffer_pct']:.2f}%  RSI {b['rsi']:.1f}  {b['support_source']}"
                    for b in buys)
        + "\n\n진입은 다음 거래일 시가 기준입니다.")
    msg.add_alternative(build_html(buys, rejects, session, cfg), subtype="html")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)
    print(f"메일 발송: {to} — {subject}")
