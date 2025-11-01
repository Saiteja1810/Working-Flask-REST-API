import os
import tempfile
import threading
from math import ceil
from datetime import datetime

import pandas as pd
from flask import Flask, jsonify, request, abort
from logging.handlers import RotatingFileHandler
import logging

# ---------------------------
# Configuration
# ---------------------------
CSV_PATH = os.path.join("data", "friends_data.csv")
LOG_DIR = "logs"
os.makedirs(LOG_DIR, exist_ok=True)

app = Flask(__name__)

# Logging setup
logger = logging.getLogger("friends_api")
logger.setLevel(logging.INFO)
handler = RotatingFileHandler(
    os.path.join(LOG_DIR, "app.log"), maxBytes=1_000_000, backupCount=3
)
handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
logger.addHandler(handler)

_rw_lock = threading.Lock()

# ---------------------------
# Helper functions
# ---------------------------
def read_df():
    """Safely read the CSV file"""
    if not os.path.exists(CSV_PATH):
        abort(500, description="Data file missing on server.")
    try:
        df = pd.read_csv(CSV_PATH, dtype=str, keep_default_na=False, na_values=[])
        df.columns = [c.strip() for c in df.columns]
        return df
    except Exception as e:
        print("DEBUG CSV ERROR:", e)
        abort(500, description="Failed to read data file.")

def atomic_write_df(df):
    """Write to CSV safely"""
    try:
        csv_dir = os.path.dirname(os.path.abspath(CSV_PATH)) or "."
        with tempfile.NamedTemporaryFile("w", delete=False, dir=csv_dir, newline="", encoding="utf-8") as tmp:
            df.to_csv(tmp.name, index=False)
            tmp_path = tmp.name
        os.replace(tmp_path, CSV_PATH)
    except Exception as e:
        logger.exception(f"Failed to write CSV: {e}")
        abort(500, description="Failed to persist data.")

# ---------------------------
# API Endpoints
# ---------------------------

@app.route("/health")
def health():
    return jsonify(status="ok", time=datetime.utcnow().isoformat() + "Z"), 200

@app.route("/characters")
def list_characters():
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 10))
    with _rw_lock:
        df = read_df()
    total = len(df)
    pages = max(1, ceil(total / per_page))
    start = (page - 1) * per_page
    end = start + per_page
    data = df.iloc[start:end].to_dict(orient="records")
    return jsonify(meta={"page": page, "per_page": per_page, "total": total, "pages": pages}, data=data)

@app.route("/characters/search")
def search_characters():
    first = request.args.get("first_name", "").strip()
    last = request.args.get("last_name", "").strip()
    if not first and not last:
        abort(400, description="Provide first_name or last_name.")
    with _rw_lock:
        df = read_df()
    mask = pd.Series([False] * len(df))
    if first:
        mask |= df["first_name"].str.contains(first, case=False, na=False)
    if last:
        mask |= df["last_name"].str.contains(last, case=False, na=False)
    results = df[mask]
    return jsonify(meta={"count": len(results)}, data=results.to_dict(orient="records"))

@app.route("/characters/<id>", methods=["PUT"])
def update_character(id):
    data = request.get_json()
    if not data:
        abort(400, description="Missing JSON body.")
    with _rw_lock:
        df = read_df()
        idx = df.index[df["id"] == str(id)]
        if len(idx) == 0:
            abort(404, description=f"No character with id={id}.")
        for k, v in data.items():
            if k in df.columns and k != "id":
                df.loc[idx, k] = str(v)
        atomic_write_df(df)
        updated = df.loc[idx].iloc[0].to_dict()
    return jsonify(message="updated", data=updated)

@app.route("/characters/<id>", methods=["DELETE"])
def delete_character(id):
    with _rw_lock:
        df = read_df()
        new_df = df[df["id"] != str(id)]
        if len(new_df) == len(df):
            abort(404, description=f"No character with id={id}.")
        atomic_write_df(new_df)
    return jsonify(message=f"deleted id={id}")

if __name__ == "__main__":
    app.run(debug=True)
