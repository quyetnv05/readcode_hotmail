"""
Token Manager — Quản lý OAuth2 token cho Microsoft IMAP.
Dùng refresh token để lấy access token mới với scope IMAP.
"""

import requests

TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"

# Các scope thường dùng cho IMAP Hotmail token — thử lần lượt
SCOPE_OPTIONS = [
    "https://outlook.office365.com/IMAP.AccessAsUser.All offline_access",
    "https://outlook.office365.com/.default offline_access",
    "https://outlook.office.com/IMAP.AccessAsUser.All offline_access",
]


def refresh_access_token(refresh_token: str, client_id: str) -> dict:
    """
    Dùng refresh token để lấy access token mới.
    Tự động thử nhiều scope cho đến khi thành công.
    
    Returns:
        dict: {
            "success": bool,
            "access_token": str | None,
            "new_refresh_token": str | None,
            "error": str | None
        }
    """
    last_error = None

    for scope in SCOPE_OPTIONS:
        payload = {
            "client_id": client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": scope,
        }

        try:
            response = requests.post(TOKEN_URL, data=payload, timeout=30)
            data = response.json()

            if response.status_code == 200 and "access_token" in data:
                return {
                    "success": True,
                    "access_token": data["access_token"],
                    "new_refresh_token": data.get("refresh_token", refresh_token),
                    "scope_used": scope,
                    "error": None,
                }
            else:
                last_error = data.get("error_description", data.get("error", "Unknown error"))

        except requests.exceptions.Timeout:
            last_error = "Request timeout — Microsoft không phản hồi"
        except requests.exceptions.RequestException as e:
            last_error = f"Network error: {str(e)}"

    return {
        "success": False,
        "access_token": None,
        "new_refresh_token": None,
        "scope_used": None,
        "error": f"Token refresh failed (đã thử tất cả scopes): {last_error}",
    }
