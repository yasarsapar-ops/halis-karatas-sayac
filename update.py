import datetime
import json
import os
import re
import sys
import requests
from bs4 import BeautifulSoup

URL = "https://yenibeygir.com/jokey/10049/halis-karatas"
DATA_PATH = "data.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}

def clean_int(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0

def main():
    if not os.path.exists(DATA_PATH):
        print("data.json not found.")
        sys.exit(1)

    with open(DATA_PATH, "r", encoding="utf-8") as f:
        current = json.load(f)

    try:
        resp = requests.get(URL, headers=HEADERS, timeout=25)
        resp.raise_for_status()
    except Exception as e:
        print(f"Fetch failed (keeping existing data.json): {e}")
        return

    soup = BeautifulSoup(resp.text, "html.parser")
    updated = False

    # Try parsing the all-time totals row ("Toplam") from stats tables
    tables = soup.find_all("table")
    parsed_total = None
    parsed_breeds = []

    for tbl in tables:
        rows = tbl.find_all("tr")
        temp_breeds = []
        temp_total = None
        for tr in rows:
            cols = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cols) >= 7:
                label = cols[0].strip()
                if label in ("İngiliz", "Arap"):
                    races = clean_int(cols[1])
                    first = clean_int(cols[2])
                    if races > 1000 and first > 100:
                        temp_breeds.append({
                            "name": label,
                            "races": races,
                            "first": first,
                            "second": clean_int(cols[3]),
                            "third": clean_int(cols[4]),
                            "fourth": clean_int(cols[5]),
                            "earnings": clean_int(cols[6]),
                            "kp": clean_int(cols[7]) if len(cols) >= 8 else 0,
                        })
                elif label == "Toplam":
                    races = clean_int(cols[1])
                    first = clean_int(cols[2])
                    # Guard against accidentally overwriting all-time stats with "Son 1 Yıl"
                    if races >= current["total"]["races"] and first >= current["total"]["first"]:
                        temp_total = {
                            "races": races,
                            "first": first,
                            "second": clean_int(cols[3]),
                            "third": clean_int(cols[4]),
                            "fourth": clean_int(cols[5]),
                            "earnings": clean_int(cols[6]),
                            "kp": clean_int(cols[7]) if len(cols) >= 8 else current["total"]["kp"],
                        }
        if temp_total:
            parsed_total = temp_total
            if len(temp_breeds) == 2:
                parsed_breeds = temp_breeds
            break

    if parsed_total:
        current["total"] = parsed_total
        if parsed_breeds:
            current["breeds"] = parsed_breeds
        updated = True
        print(f"Updated totals: {parsed_total['first']} wins / {parsed_total['races']} races")
    else:
        print("All-time table not matched or no newer totals found; keeping existing totals.")

    if updated:
        now_tr = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))
        current["updatedAt"] = now_tr.strftime("%d.%m.%Y")
        with open(DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
        print("Saved updated data.json")

if __name__ == "__main__":
    main()
