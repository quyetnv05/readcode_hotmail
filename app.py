"""
Hotmail Code Reader — Flask Web App
Đọc mã xác minh từ email Hotmail/Outlook qua IMAP + XOAUTH2.
Hỗ trợ xử lý song song nhiều tài khoản cùng lúc.
"""

import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
from token_manager import refresh_access_token
from mail_reader import read_emails_imap
import traceback

app = Flask(__name__)
CORS(app)

MAX_ACCOUNTS_PER_REQUEST = 100
MAX_WORKERS = 10  # Số luồng xử lý song song


def parse_account_line(line: str) -> dict | None:
    """Parse một dòng format: email|password|refresh_token|client_id"""
    line = line.strip()
    if not line:
        return None
    
    parts = line.split("|")
    if len(parts) < 3:
        return None

    result = {
        "email": parts[0].strip(),
        "password": parts[1].strip() if len(parts) > 1 else "",
        "refresh_token": parts[2].strip() if len(parts) > 2 else "",
        "client_id": parts[3].strip() if len(parts) > 3 else "",
    }

    if not result["email"] or not result["refresh_token"]:
        return None

    return result


def process_single_account(account: dict, email_count: int) -> dict:
    """Xử lý 1 tài khoản: refresh token → đọc email → trích xuất code."""
    try:
        # Step 1: Refresh token
        token_result = refresh_access_token(
            account["refresh_token"],
            account["client_id"],
        )

        if not token_result["success"]:
            return {
                "email": account["email"],
                "success": False,
                "error": token_result["error"],
                "results": [],
            }

        # Step 2: Đọc email qua IMAP
        mail_result = read_emails_imap(
            account["email"],
            token_result["access_token"],
            count=email_count,
        )

        return {
            "email": account["email"],
            "success": mail_result["success"],
            "error": mail_result.get("error"),
            "results": mail_result.get("results", []),
            "new_refresh_token": token_result.get("new_refresh_token"),
        }

    except Exception as e:
        return {
            "email": account["email"],
            "success": False,
            "error": f"Lỗi: {str(e)}",
            "results": [],
        }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/read-all", methods=["POST"])
def read_all():
    """
    Đọc code từ nhiều tài khoản SONG SONG.
    Body JSON: { "accounts": "email|pass|token|cid\n...", "email_count": 1 }
    """
    try:
        data = request.get_json()
        if not data or "accounts" not in data:
            return jsonify({"success": False, "error": "Thiếu dữ liệu tài khoản"}), 400

        raw_accounts = data["accounts"]
        email_count = min(data.get("email_count", 1), 50)
        lines = [l for l in raw_accounts.strip().split("\n") if l.strip()]

        if len(lines) > MAX_ACCOUNTS_PER_REQUEST:
            return jsonify({
                "success": False,
                "error": f"Tối đa {MAX_ACCOUNTS_PER_REQUEST} tài khoản mỗi lần"
            }), 400

        # Parse all accounts
        tasks = []
        invalid_results = []
        for idx, line in enumerate(lines):
            account = parse_account_line(line)
            if account:
                tasks.append((idx, account))
            else:
                invalid_results.append({
                    "index": idx,
                    "email": line[:40] + "..." if len(line) > 40 else line,
                    "success": False,
                    "error": "Sai định dạng",
                    "results": [],
                })

        # Xử lý song song với ThreadPoolExecutor
        results_map = {}
        
        # Add invalid results
        for r in invalid_results:
            results_map[r["index"]] = r

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_to_idx = {
                executor.submit(process_single_account, acc, email_count): idx
                for idx, acc in tasks
            }

            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    result = future.result()
                    result["index"] = idx
                    results_map[idx] = result
                except Exception as e:
                    results_map[idx] = {
                        "index": idx,
                        "email": tasks[idx][1]["email"] if idx < len(tasks) else "?",
                        "success": False,
                        "error": str(e),
                        "results": [],
                    }

        # Sắp xếp lại theo thứ tự ban đầu
        ordered_results = [results_map[i] for i in sorted(results_map.keys())]

        return jsonify({"success": True, "data": ordered_results})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"Server error: {str(e)}"}), 500


@app.route("/api/read-single", methods=["POST"])
def read_single():
    """Đọc code từ một tài khoản duy nhất."""
    try:
        data = request.get_json()
        if not data or "account" not in data:
            return jsonify({"success": False, "error": "Thiếu dữ liệu tài khoản"}), 400

        account = parse_account_line(data["account"])
        email_count = min(data.get("email_count", 1), 50)

        if not account:
            return jsonify({
                "success": False,
                "error": "Sai định dạng. Cần: email|password|refresh_token|client_id",
            }), 400

        result = process_single_account(account, email_count)
        return jsonify(result)

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"Server error: {str(e)}"}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    print("=" * 50)
    print("  HOTMAIL CODE READER")
    print(f"  http://localhost:{port}")
    print("=" * 50)
    app.run(debug=debug, host="0.0.0.0", port=port)
