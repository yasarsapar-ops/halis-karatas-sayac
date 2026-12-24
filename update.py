import datetime
import json
import os
import re
import sys
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://yenibeygir.com"
JOCKEY_URL = f"{BASE_URL}/jokey/10049/halis-karatas"
DATA_PATH = "data.json"
JOCKEY_LINK_RE = re.compile(r"/jokey/10049(?:/|$)", re.I)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
}
TR_MONTHS = {
    1: "Ocak", 2: "Şubat", 3: "Mart", 4: "Nisan",
    5: "Mayıs", 6: "Haziran", 7: "Temmuz", 8: "Ağustos",
    9: "Eylül", 10: "Ekim", 11: "Kasım", 12: "Aralık",
}
TR_DAYS = {
    0: "Pazartesi", 1: "Salı", 2: "Çarşamba", 3: "Perşembe",
    4: "Cuma", 5: "Cumartesi", 6: "Pazar",
}
CITY_NAMES = {
    "istanbul": "İstanbul",
    "ankara": "Ankara",
    "izmir": "İzmir",
    "adana": "Adana",
    "bursa": "Bursa",
    "kocaeli": "Kocaeli",
    "antalya": "Antalya",
    "sanliurfa": "Şanlıurfa",
    "diyarbakir": "Diyarbakır",
    "elazig": "Elazığ",
}


def clean_int(text):
    digits = re.sub(r"[^\d]", "", text or "")
    return int(digits) if digits else 0


def normalize_tr(text):
    t = (text or "").upper()
    return (
        t.replace("İ", "I").replace("Ş", "S").replace("Ğ", "G")
        .replace("Ü", "U").replace("Ö", "O").replace("Ç", "C")
    )


def fetch_html(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=25)
        if resp.status_code == 200 and resp.text:
            return resp.text
    except Exception as e:
        print(f"Fetch failed for {url}: {e}")
    return None


def parse_all_time_totals(html, current):
    soup = BeautifulSoup(html, "html.parser")
    parsed_total = None
    parsed_breeds = []

    for tbl in soup.find_all("table"):
        temp_breeds = []
        temp_total = None
        for tr in tbl.find_all("tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cols) < 7:
                continue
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
                # Safety guard: never overwrite all-time stats with "Son 1 Yıl"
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

    return parsed_total, parsed_breeds


def parse_recent_wins(html, now_tr):
    """Parse 'Son Yarışları' table on jockey page and return rows where finish rank S == '1'."""
    soup = BeautifulSoup(html, "html.parser")
    today_str = now_tr.strftime("%d.%m.%Y")
    wins = []

    for tbl in soup.find_all("table"):
        header_row = tbl.find("thead").find("tr") if tbl.find("thead") else tbl.find("tr")
        if header_row is None:
            continue
        headers = [normalize_tr(c.get_text(" ", strip=True)) for c in header_row.find_all(["th", "td"])]
        if not ("TARIH" in headers and "AT" in headers and "S" in headers):
            continue

        d_idx = headers.index("TARIH")
        c_idx = headers.index("SEHIR") if "SEHIR" in headers else None
        t_idx = headers.index("K. CINSI") if "K. CINSI" in headers else None
        s_idx = headers.index("S")
        a_idx = headers.index("AT")

        for tr in tbl.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) <= max(d_idx, s_idx, a_idx):
                continue
            rank_txt = tds[s_idx].get_text(" ", strip=True)
            if rank_txt != "1":
                continue

            raw_date = tds[d_idx].get_text(" ", strip=True)
            norm_date = normalize_tr(raw_date)
            if "BUGUN" in norm_date:
                date_str = today_str
            else:
                dm = re.search(r"(\d{2}\.\d{2}\.\d{4})", raw_date)
                date_str = dm.group(1) if dm else today_str

            city_str = tds[c_idx].get_text(" ", strip=True) if c_idx is not None and c_idx < len(tds) else ""
            rtype_str = tds[t_idx].get_text(" ", strip=True) if t_idx is not None and t_idx < len(tds) else ""
            horse_str = tds[a_idx].get_text(" ", strip=True)
            if not horse_str:
                continue

            key = f"{date_str}|{normalize_tr(city_str)}|{normalize_tr(horse_str)}|{normalize_tr(rtype_str)}"
            wins.append({
                "key": key,
                "date": date_str,
                "city": city_str,
                "horse": horse_str.upper(),
            })
        break

    return wins


def is_recent_duplicate_win(key, d_obj, seen_keys, window_days=3):
    """Block double-counting when source keeps showing 'Bugün' after midnight."""
    parts = key.split("|", 1)
    if len(parts) < 2 or d_obj is None:
        return False
    sig = parts[1]
    for old_key in seen_keys:
        old_parts = old_key.split("|", 1)
        if len(old_parts) < 2 or old_parts[1] != sig:
            continue
        try:
            old_dt = datetime.datetime.strptime(old_parts[0], "%d.%m.%Y").date()
            if abs((d_obj - old_dt).days) <= window_days:
                return True
        except ValueError:
            continue
    return False


def apply_recent_wins(current, recent_wins, now_tr, totals_already_increased=False):
    """Add +1 to current['total']['first'] for each NEW verified S==1 win from today onward."""
    today_dt = now_tr.date()
    first_init = "countedWinKeys" not in current
    seen_keys = list(current.get("countedWinKeys", []))
    seen_set = set(seen_keys)
    added = 0

    for w in recent_wins:
        key = w["key"]
        if key in seen_set:
            continue

        d_obj = None
        is_today_or_later = False
        try:
            d_obj = datetime.datetime.strptime(w["date"], "%d.%m.%Y").date()
            is_today_or_later = d_obj >= today_dt
        except ValueError:
            is_today_or_later = False

        # Permanent lock: if same city|horse|raceType already counted within 3 days, skip!
        if is_recent_duplicate_win(key, d_obj, seen_keys, window_days=3):
            print(f"[SKIP-DUP] {w['date']} {w['city']} - {w['horse']} (already counted within 3 days)")
            continue

        seen_keys.append(key)
        seen_set.add(key)

        if totals_already_increased:
            continue
        if first_init and not is_today_or_later:
            continue
        if not is_today_or_later:
            continue

        current["total"]["first"] = int(current["total"].get("first", 0)) + 1
        current["total"]["races"] = int(current["total"].get("races", 0)) + 1
        added += 1
        offset = current.get("firstOffset", 0)
        print(
            f"[WIN] {w['date']} {w['city']} - {w['horse']} -> "
            f"displayed={current['total']['first'] + offset}"
        )

    current["countedWinKeys"] = seen_keys[-100:]
    return added




def parse_upcoming_from_jockey_page(html, now_tr):
    """Fallback: parse future/unrun rides directly from 'Son Yarışları' table on jockey page."""
    soup = BeautifulSoup(html, "html.parser")
    today_dt = now_tr.date()
    today_str = now_tr.strftime("%d.%m.%Y")
    rides = []
    seen = set()

    for tbl in soup.find_all("table"):
        header_row = tbl.find("thead").find("tr") if tbl.find("thead") else tbl.find("tr")
        if header_row is None:
            continue
        headers = [normalize_tr(c.get_text(" ", strip=True)) for c in header_row.find_all(["th", "td"])]
        if not ("TARIH" in headers and "AT" in headers and "S" in headers):
            continue

        d_idx = headers.index("TARIH")
        c_idx = headers.index("SEHIR") if "SEHIR" in headers else None
        t_idx = headers.index("K. CINSI") if "K. CINSI" in headers else None
        m_idx = headers.index("MSF/PIST") if "MSF/PIST" in headers else None
        s_idx = headers.index("S")
        a_idx = headers.index("AT")
        k_idx = headers.index("KILO") if "KILO" in headers else None
        h_idx = headers.index("HND") if "HND" in headers else None

        for tr in tbl.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) <= max(d_idx, s_idx, a_idx):
                continue

            rank_txt = tds[s_idx].get_text(" ", strip=True)
            # Only unrun races (empty or '-')
            if rank_txt not in ("", "-"):
                continue

            raw_date = tds[d_idx].get_text(" ", strip=True)
            norm_date = normalize_tr(raw_date)
            if "DUN" in norm_date:
                continue
            if "BUGUN" in norm_date:
                date_str = today_str
            else:
                dm = re.search(r"(\d{2}\.\d{2}\.\d{4})", raw_date)
                if not dm:
                    continue
                date_str = dm.group(1)

            try:
                d_obj = datetime.datetime.strptime(date_str, "%d.%m.%Y").date()
            except ValueError:
                continue
            if d_obj < today_dt:
                continue

            city = tds[c_idx].get_text(" ", strip=True) if c_idx is not None and c_idx < len(tds) else ""
            rtype = tds[t_idx].get_text(" ", strip=True) if t_idx is not None and t_idx < len(tds) else "Koşu"
            msf_txt = tds[m_idx].get_text(" ", strip=True) if m_idx is not None and m_idx < len(tds) else ""
            horse = tds[a_idx].get_text(" ", strip=True).upper()
            weight = tds[k_idx].get_text(" ", strip=True) if k_idx is not None and k_idx < len(tds) else "-"
            hnd = tds[h_idx].get_text(" ", strip=True) if h_idx is not None and h_idx < len(tds) else "-"
            if not horse:
                continue

            dist_m = re.search(r"\b(800|900|[123]\.?\d{3})\b", msf_txt)
            distance = dist_m.group(1).replace(".", "") if dist_m else ""
            surface = detect_surface(msf_txt)

            dedupe_key = (date_str, normalize_tr(city), horse, normalize_tr(rtype))
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)

            ride_dt = datetime.datetime(
                d_obj.year, d_obj.month, d_obj.day, 14, 0, 0,
                tzinfo=datetime.timezone(datetime.timedelta(hours=3)),
            )
            rides.append({
                "id": f"ride-{len(rides) + 1}",
                "dateISO": ride_dt.isoformat(),
                "dateLabel": date_str,
                "time": "--:--",
                "city": city,
                "raceNo": "Programda",
                "raceType": rtype,
                "distance": distance,
                "surface": surface,
                "horse": horse,
                "weight": weight or "-",
                "hnd": hnd or "-",
            })
        break

    rides.sort(key=lambda r: r["dateISO"])
    for idx, r in enumerate(rides, start=1):
        r["id"] = f"ride-{idx}"
    return rides
  def detect_surface(text):
    norm = normalize_tr(text)
    if "SENTETIK" in norm or re.search(r"\bSEN\b", norm):
        return "Sentetik"
    if "CIM" in norm:
        return "Çim"
    return "Kum"


def parse_city_links(day_html, date_slug):
    soup = BeautifulSoup(day_html, "html.parser")
    slugs = []
    pattern = re.compile(rf"/{re.escape(date_slug)}/([a-z]+)/?$")
    for a in soup.find_all("a", href=True):
        m = pattern.search(a["href"].lower())
        if m:
            city_slug = m.group(1)
            if city_slug in CITY_NAMES and city_slug not in slugs:
                slugs.append(city_slug)
    return slugs


def is_halis_karatas_jockey_row(tr):
    """Return True ONLY when the row's jockey link is Halis Karataş (/jokey/10049/)."""
    return bool(tr.find("a", href=JOCKEY_LINK_RE))


def extract_number_str(text, allow_decimal=False):
    pat = r"\b(\d{1,3}(?:[.,]\d)?)\b" if allow_decimal else r"\b(\d{1,3})\b"
    m = re.search(pat, text or "")
    return m.group(1).replace(".", ",") if m else "-"


def extract_weight_and_hnd(table, tds):
    """Extract Kilo (weight) and Hnd/HP (handicap) accurately from headers, classes, or safe fallback."""
    weight = "-"
    hnd = "-"

    if table is not None:
        header_row = None
        thead = table.find("thead")
        if thead:
            header_row = thead.find("tr")
        if header_row is None:
            for htr in table.find_all("tr"):
                if htr.find("th"):
                    header_row = htr
                    break
        if header_row is not None:
            headers = [normalize_tr(c.get_text(" ", strip=True)) for c in header_row.find_all(["th", "td"])]
            w_idx = None
            h_idx = None
            for i, h in enumerate(headers):
                if w_idx is None and re.search(r"\b(KILO|KG|AGIRLIK|KL)\b", h):
                    w_idx = i
                if h_idx is None and re.search(r"\b(HND|HP|HANDIKAP)\b", h):
                    h_idx = i
            if w_idx is not None and w_idx < len(tds):
                val = extract_number_str(tds[w_idx].get_text(" ", strip=True), allow_decimal=True)
                if val != "-":
                    weight = val
            if h_idx is not None and h_idx < len(tds):
                val = extract_number_str(tds[h_idx].get_text(" ", strip=True), allow_decimal=False)
                if val != "-":
                    hnd = val

    if weight == "-" or hnd == "-":
        for td in tds:
            cls = " ".join(td.get("class") or [])
            label = f"{cls} {td.get('data-label', '')} {td.get('data-title', '')} {td.get('title', '')}"
            norm_lbl = normalize_tr(label)
            txt = td.get_text(" ", strip=True)
            if weight == "-" and re.search(r"\b(KILO|AGIRLIK|WEIGHT|KG)\b", norm_lbl):
                val = extract_number_str(txt, allow_decimal=True)
                if val != "-":
                    weight = val
            elif hnd == "-" and re.search(r"\b(HND|HP|HANDIKAP|HANDICAP)\b", norm_lbl):
                val = extract_number_str(txt, allow_decimal=False)
                if val != "-":
                    hnd = val

    if weight == "-" or hnd == "-":
        cell_texts = [td.get_text(" ", strip=True) for td in tds]
        w_found_idx = None
        for i, c in enumerate(cell_texts):
            if i == 0:
                continue
            if weight == "-" and re.fullmatch(r"(?:4[5-9]|5\d|6\d|7[0-2])(?:,\d)?", c):
                weight = c
                w_found_idx = i
                continue
            if hnd == "-" and w_found_idx is not None and i != w_found_idx:
                if re.fullmatch(r"\d{1,3}", c) and 1 <= int(c) <= 130:
                    hnd = c

    return weight, hnd


def parse_rides_from_city_page(html, target_date, city_name, now_tr):
    soup = BeautifulSoup(html, "html.parser")
    rides = []
    seen_keys = set()

    for tr in soup.find_all("tr"):
        if tr.find("tr"):
            continue
        if not is_halis_karatas_jockey_row(tr):
            continue

        row_text = tr.get_text(" ", strip=True)
        norm_row = normalize_tr(row_text)
        if "(KOSMAZ)" in norm_row:
            continue

        tds = tr.find_all("td")
        if len(tds) < 4:
            continue

        horse_link = tr.find("a", href=re.compile(r"/at/\d+/"))
        horse = horse_link.get_text(" ", strip=True) if horse_link else ""
        horse = re.sub(r"\s*₺\s*", "", horse).strip()
        if not horse or len(horse) < 2:
            continue

        table = tr.find_parent("table")
        weight, hnd = extract_weight_and_hnd(table, tds)

        race_header = ""
        if table:
            prev = table
            for _ in range(5):
                prev = prev.find_previous_sibling()
                if prev is None:
                    break
                txt = prev.get_text(" ", strip=True)
                if re.search(r"\b(800|900|[123]\.?\d{3})\s*(?:m\.?\s*)?(?:Kum|Sentetik|Çim|Sen)\b", txt, re.I):
                    race_header = txt
                    break

        time_m = re.search(r"\b([01]\d|2[0-3]):([0-5]\d)\b", race_header)
        hour_str = time_m.group(0) if time_m else "14:00"
        h_num, m_num = map(int, hour_str.split(":"))

        ride_dt = datetime.datetime(
            target_date.year, target_date.month, target_date.day,
            h_num, m_num, 0,
            tzinfo=datetime.timezone(datetime.timedelta(hours=3)),
        )
        if ride_dt < now_tr - datetime.timedelta(minutes=10):
            continue

        dist_m = re.search(
            r"\b(800|900|[123]\.?\d{3})\s*(?:m\.?\s*)?(?:Kum|Sentetik|Çim|Sen)\b",
            race_header,
            re.I,
        )
        distance = dist_m.group(1).replace(".", "") if dist_m else ""
        surface = detect_surface(race_header)

        race_no_m = re.search(r"(\d+\.\s*Koşu)", race_header, re.I)
        race_no = race_no_m.group(1) if race_no_m else "Koşu"

        race_type = "Koşu"
        type_m = re.search(
            r"(Grup\s*\d+|KV[-\s]?\d+|ŞARTLI\s*\d+[^\d₺]*|Handikap\s*\d+[^\d₺]*|Maiden[^\d₺]*|SATIŞ\s*\d+[^\d₺]*)",
            race_header,
            re.I,
        )
        if type_m:
            race_type = re.sub(r"\s+", " ", type_m.group(1)).strip(" -·|")

        dedupe_key = (target_date.isoformat(), city_name, horse.upper(), hour_str)
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)

        rides.append({
            "id": f"ride-{len(rides) + 1}",
            "dateISO": ride_dt.isoformat(),
            "dateLabel": target_date.strftime("%d.%m.%Y"),
            "time": hour_str,
            "city": city_name,
            "raceNo": race_no,
            "raceType": race_type,
            "distance": distance,
            "surface": surface,
            "horse": horse.upper(),
            "weight": weight,
            "hnd": hnd,
        })

    return rides


def fetch_upcoming_rides(now_tr):
    all_rides = []
    fetched_any = False
    for day_offset in range(0, 5):
        target_date = (now_tr + datetime.timedelta(days=day_offset)).date()
        date_slug = target_date.strftime("%d-%m-%Y")
        day_html = fetch_html(f"{BASE_URL}/{date_slug}")
        if not day_html:
            continue
        fetched_any = True

        city_slugs = parse_city_links(day_html, date_slug)
        for city_slug in city_slugs:
            city_html = fetch_html(f"{BASE_URL}/{date_slug}/{city_slug}")
            if not city_html:
                continue
            city_name = CITY_NAMES[city_slug]
            rides = parse_rides_from_city_page(city_html, target_date, city_name, now_tr)
            all_rides.extend(rides)

    all_rides.sort(key=lambda r: r["dateISO"])
    for idx, r in enumerate(all_rides, start=1):
        r["id"] = f"ride-{idx}"
    return all_rides, fetched_any


def build_program_label(rides):
    if not rides:
        return None
    first = rides[0]
    dt = datetime.datetime.fromisoformat(first["dateISO"])
    cities = []
    for r in rides:
        if r["dateLabel"] == first["dateLabel"] and r["city"] not in cities:
            cities.append(r["city"])
    city_str = " / ".join(cities)
    return f"{dt.day} {TR_MONTHS[dt.month]} {dt.year} {TR_DAYS[dt.weekday()]} · {city_str} Programı"


def main():
    if not os.path.exists(DATA_PATH):
        print("data.json not found.")
        sys.exit(1)

    with open(DATA_PATH, "r", encoding="utf-8") as f:
        current = json.load(f)

    now_tr = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))
    updated = False
    totals_increased = False

    # 1. Update All-Time totals (keeps current["firstOffset"] untouched)
    jockey_html = fetch_html(JOCKEY_URL)
    if jockey_html:
        old_first = int(current["total"].get("first", 0))
        parsed_total, parsed_breeds = parse_all_time_totals(jockey_html, current)
        if parsed_total:
            if parsed_total["first"] > old_first:
                totals_increased = True
            current["total"] = parsed_total
            if parsed_breeds:
                current["breeds"] = parsed_breeds
            updated = True
            offset = current.get("firstOffset", 0)
            print(
                f"Updated totals: raw={parsed_total['first']} "
                f"(displayed={parsed_total['first'] + offset}) / {parsed_total['races']} races"
            )
        else:
            print("All-time totals not newer or not in initial HTML; keeping existing totals.")

        # 1b. Also track verified S==1 wins from 'Son Yarışları' table (never double-counts)
        recent_wins = parse_recent_wins(jockey_html, now_tr)
        added_wins = apply_recent_wins(
            current,
            recent_wins,
            now_tr,
            totals_already_increased=totals_increased,
        )
        if added_wins > 0:
            updated = True
            print(f"Added {added_wins} new win(s) from recent results table.")
        else:
            print("No new S==1 wins to add from recent results.")

    # 2. Update upcoming rides for today + next 4 days
    jockey_upcoming = parse_upcoming_from_jockey_page(jockey_html, now_tr) if jockey_html else []
    try:
        upcoming, fetched_any = fetch_upcoming_rides(now_tr)
        if upcoming:
            current["upcomingRides"] = upcoming
            label = build_program_label(upcoming)
            if label:
                current["upcomingProgramLabel"] = label
            updated = True
            print(f"Updated upcomingRides (day pages): {len(upcoming)} races ({label})")
        elif jockey_upcoming:
            current["upcomingRides"] = jockey_upcoming
            label = build_program_label(jockey_upcoming)
            if label:
                current["upcomingProgramLabel"] = label
            updated = True
            print(f"Updated upcomingRides (jockey page fallback): {len(jockey_upcoming)} races ({label})")
        elif not fetched_any:
            print("All day-page fetches timed out/failed; keeping existing upcomingRides.")
        else:
            if (
                current.get("upcomingRides")
                or current.get("upcomingProgramLabel") != "Sıradaki yarış programı bekleniyor"
            ):
                current["upcomingRides"] = []
                current["upcomingProgramLabel"] = "Sıradaki yarış programı bekleniyor"
                updated = True
            print("No upcoming rides remaining; cleared upcomingRides.")
    except Exception as e:
        if jockey_upcoming:
            current["upcomingRides"] = jockey_upcoming
            label = build_program_label(jockey_upcoming)
            if label:
                current["upcomingProgramLabel"] = label
            updated = True
            print(f"Used jockey page fallback after error: {e}")
        else:
            print(f"Upcoming rides update skipped due to error: {e}")

    if updated:
        current["updatedAt"] = now_tr.strftime("%d.%m.%Y")
        with open(DATA_PATH, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print("Saved updated data.json")


if __name__ == "__main__":
    main()
    
