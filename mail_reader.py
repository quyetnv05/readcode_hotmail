"""
Mail Reader — Đọc email qua IMAP với XOAUTH2 và trích xuất mã xác minh.
"""

import re
import imaplib
import email
import base64
from email.header import decode_header
from bs4 import BeautifulSoup


# Regex patterns để tìm mã xác minh
CODE_PATTERNS = [
    # Mã xác minh cụ thể
    r'(?:mã xác minh|verification code|security code|otp|mã otp|your code is|code is|mã của bạn là|mã:)\s*[:\-]?\s*(\d{4,8})',
    # "code" theo sau bởi số
    r'(?:code|pin|mã)\s*[:\-\s]+(\d{4,8})',
    # Số 4-8 chữ số đứng riêng trong thẻ bold/strong
    r'<(?:b|strong|h[1-3]|span)[^>]*>\s*(\d{4,8})\s*</(?:b|strong|h[1-3]|span)>',
    # Số 4-8 chữ số đứng riêng trên một dòng
    r'^\s*(\d{4,8})\s*$',
]


def _generate_oauth2_string(user: str, access_token: str) -> str:
    """Tạo XOAUTH2 string cho IMAP authentication."""
    auth_string = f"user={user}\x01auth=Bearer {access_token}\x01\x01"
    return auth_string


def _decode_mime_header(header_value: str) -> str:
    """Decode MIME encoded header (subject, from, etc.)."""
    if not header_value:
        return ""
    decoded_parts = decode_header(header_value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(charset or 'utf-8', errors='replace'))
        else:
            result.append(part)
    return ''.join(result)


def _get_email_body(msg) -> str:
    """Lấy nội dung body từ email message."""
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            content_type = part.get_content_type()
            content_disp = str(part.get("Content-Disposition", ""))
            if "attachment" in content_disp:
                continue
            if content_type == "text/html":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or 'utf-8'
                    body = payload.decode(charset, errors='replace')
                    break
            elif content_type == "text/plain" and not body:
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or 'utf-8'
                    body = payload.decode(charset, errors='replace')
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or 'utf-8'
            body = payload.decode(charset, errors='replace')
    return body


def _extract_codes(subject: str, body: str) -> list:
    """Trích xuất mã xác minh từ subject và body."""
    codes = set()

    # Tìm trong subject
    for pattern in CODE_PATTERNS:
        matches = re.findall(pattern, subject, re.IGNORECASE | re.MULTILINE)
        codes.update(matches)

    # Tìm trong body HTML trước
    for pattern in CODE_PATTERNS:
        matches = re.findall(pattern, body, re.IGNORECASE | re.MULTILINE)
        codes.update(matches)

    # Strip HTML và tìm lại
    if '<' in body:
        soup = BeautifulSoup(body, "html.parser")
        text_content = soup.get_text(separator="\n")
        for pattern in CODE_PATTERNS:
            matches = re.findall(pattern, text_content, re.IGNORECASE | re.MULTILINE)
            codes.update(matches)

    return list(codes)


def read_emails_imap(email_addr: str, access_token: str, count: int = 1) -> dict:
    """
    Đọc email qua IMAP với XOAUTH2.
    Quét 20 email mới nhất, lọc và trả về email mới nhất có chứa code.
    Nếu không email nào có code → trả email mới nhất.
    
    Args:
        count: Số email có code muốn trả về (mặc định 1 = chỉ cái mới nhất)
    
    Returns:
        dict: {"success": bool, "results": [...], "error": str | None}
    """
    SCAN_COUNT = 20  # Số email quét để tìm code
    imap = None
    try:
        # Kết nối IMAP
        imap = imaplib.IMAP4_SSL("outlook.office365.com", 993)
        
        # Authenticate với XOAUTH2
        auth_string = _generate_oauth2_string(email_addr, access_token)
        imap.authenticate("XOAUTH2", lambda x: auth_string.encode())

        # Chọn INBOX
        imap.select("INBOX", readonly=True)

        # Tìm tất cả email
        status, messages = imap.search(None, "ALL")
        if status != "OK":
            return {"success": False, "results": [], "error": "Không thể tìm email trong INBOX"}

        msg_ids = messages[0].split()
        if not msg_ids:
            return {"success": True, "results": [], "error": None}

        # Quét SCAN_COUNT email mới nhất
        scan_ids = msg_ids[-SCAN_COUNT:]
        scan_ids.reverse()  # Mới nhất trước

        all_parsed = []      # Tất cả email đã parse
        with_codes = []      # Email có code

        for msg_id in scan_ids:
            try:
                status, msg_data = imap.fetch(msg_id, "(RFC822)")
                if status != "OK":
                    continue

                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)

                # Parse headers
                subject = _decode_mime_header(msg.get("Subject", ""))
                from_header = _decode_mime_header(msg.get("From", ""))
                date_header = msg.get("Date", "")

                # Parse body
                body = _get_email_body(msg)

                # Extract codes
                codes = _extract_codes(subject, body)

                # Preview text
                if '<' in body:
                    soup = BeautifulSoup(body, "html.parser")
                    preview = soup.get_text(separator=" ")[:200]
                else:
                    preview = body[:200]

                parsed = {
                    "sender": from_header,
                    "subject": subject,
                    "time": date_header,
                    "codes": codes,
                    "preview": preview.strip(),
                }

                all_parsed.append(parsed)

                if codes:
                    with_codes.append(parsed)
                    # Đã đủ số lượng cần → dừng quét
                    if len(with_codes) >= count:
                        break

            except Exception:
                continue

        # Ưu tiên email có code, fallback email mới nhất
        if with_codes:
            results = with_codes[:count]
        elif all_parsed:
            results = all_parsed[:count]
        else:
            results = []

        return {"success": True, "results": results, "error": None}

    except imaplib.IMAP4.error as e:
        error_str = str(e)
        if "AUTHENTICATE" in error_str.upper():
            return {"success": False, "results": [], "error": f"IMAP xác thực thất bại: {error_str}"}
        return {"success": False, "results": [], "error": f"IMAP error: {error_str}"}
    except Exception as e:
        return {"success": False, "results": [], "error": f"Lỗi: {str(e)}"}
    finally:
        if imap:
            try:
                imap.logout()
            except:
                pass

