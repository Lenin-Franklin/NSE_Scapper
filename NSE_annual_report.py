import argparse
import os
import re
import time
from typing import List, Dict
import requests

NSE_BASE = "https://www.nseindia.com"
ANNOUNCEMENTS_API = f"{NSE_BASE}/api/corporate-announcements"
ANNOUNCEMENTS_PAGE = f"{NSE_BASE}/companies-listing/corporate-filings-announcements"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/csv,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": ANNOUNCEMENTS_PAGE,
    "Connection": "keep-alive",
}


def make_session() -> requests.Session:
    """Create a requests session with NSE headers and cookies."""
    s = requests.Session()
    s.headers.update(HEADERS)
    # Warm-up request to establish cookies
    s.get(ANNOUNCEMENTS_PAGE, timeout=15)
    return s


def fetch_announcements(
    s: requests.Session,
    index: str = "equities",
    from_date: str = None,
    to_date: str = None,
    symbol: str = None,
    retries: int = 5,
    backoff: float = 1.5,
) -> List[Dict]:
    """Fetch announcements from NSE corporate announcements API."""
    params = {"index": index}
    if from_date:
        params["from_date"] = from_date
    if to_date:
        params["to_date"] = to_date
    if symbol:
        params["symbol"] = symbol.upper()

    for attempt in range(1, retries + 1):
        resp = s.get(ANNOUNCEMENTS_API, params=params, timeout=30)
        if resp.ok:
            try:
                return resp.json()
            except ValueError:
                pass
        # Refresh cookies and backoff before retry
        s.get(ANNOUNCEMENTS_PAGE, timeout=15)
        time.sleep(backoff ** attempt)
    resp.raise_for_status()


def filter_annual_reports(rows: List[Dict], symbol: str = None) -> List[Dict]:
    """Filter announcements that are likely annual reports (exclude noisy ones)."""
    out = []
    include_keywords = ["annual report", "integrated report"]  # keep it strict
    exclude_keywords = [
        "voting result", "scrutinizer", "agm proceeding", "certificate",
        "newspaper", "transcript", "press release", "update"
    ]

    for r in rows:
        sym = r.get("symbol") or r.get("sm_symbol") or ""
        if symbol and sym.upper() != symbol.upper():
            continue
        desc = (r.get("desc") or r.get("headline") or "").lower()
        url = (r.get("attchmntFile") or r.get("attachmentUrl") or "")

        # Skip excluded categories
        if any(e in desc for e in exclude_keywords):
            continue

        # Accept if description clearly says Annual/Integrated Report
        if any(k in desc for k in include_keywords):
            if url and url.endswith(".pdf"):
                out.append(r)
                continue

        # Accept if filename looks like AR (e.g., "infosysar24.pdf")
        fname = os.path.basename(url).lower()
        if re.search(r"(ar\d{2}|annual|integrated)", fname) and url.endswith(".pdf"):
            out.append(r)

    return out


def safe_filename(s: str) -> str:
    """Make filenames filesystem-safe."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)


def download_pdf(s: requests.Session, url: str, dest_folder: str, prefix: str = "") -> str:
    """Download a PDF from NSE and save to folder."""
    os.makedirs(dest_folder, exist_ok=True)
    name = os.path.basename(url.split("?", 1)[0])
    if prefix:
        name = f"{prefix}_{name}"
    path = os.path.join(dest_folder, safe_filename(name))

    with s.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
    return path


def main():
    p = argparse.ArgumentParser(description="Download NSE Annual Report PDFs for a company.")

    p.add_argument("--symbol", required=True, help="NSE symbol, e.g. INFY, TCS, HDFCBANK")
    p.add_argument("--from", dest="from_date", default=None, help="From date dd-mm-yyyy")
    p.add_argument("--to", dest="to_date", default=None, help="To date dd-mm-yyyy")

    # 👇 Default base folder for saving reports
    default_base = r"C:\Users\lenin\OneDrive\Desktop\NSE Scraper"
    p.add_argument("-o", "--out", default=default_base, help="Base output folder (default: NSE Scraper)")

    p.add_argument("-n", "--max", type=int, default=3, help="Max PDFs to download (default: 3)")
    p.add_argument("--debug", action="store_true", help="Print all announcements for inspection")
    args = p.parse_args()

    session = make_session()
    print(f"Querying NSE corporate announcements for {args.symbol}…")
    rows = fetch_announcements(session, from_date=args.from_date, to_date=args.to_date, symbol=args.symbol)

    if not rows:
        print("No announcements returned. Try widening the date range.")
        return

    if args.debug:
        print("\n--- All Announcements ---")
        for r in rows:
            print(r.get("dt"), "|", r.get("symbol"), "|", r.get("desc"), "|", r.get("attchmntFile"))
        print("-------------------------\n")

    ars = filter_annual_reports(rows, symbol=args.symbol)
    if not ars:
        print("No Annual Reports found in this range.")
        return

    ars.sort(key=lambda r: (r.get("an_dt") or r.get("dt") or ""), reverse=True)

    # 👇 Create company-specific subfolder
    company_folder = os.path.join(args.out, args.symbol.upper())
    os.makedirs(company_folder, exist_ok=True)

    count = 0
    for r in ars:
        url = r.get("attchmntFile") or r.get("attachmentUrl")
        if not url:
            continue
        dt = (r.get("dt") or r.get("an_dt") or "").replace(" ", "_").replace(":", "").replace("-", "")
        prefix = f"{args.symbol}_{dt}" if dt else args.symbol
        try:
            saved = download_pdf(session, url, company_folder, prefix=prefix)
            print("✅ Saved:", saved)
            count += 1
            if count >= args.max:
                break
        except Exception as e:
            print("❌ Failed:", url, "-", e)

    if count == 0:
        print("Found possible matches but could not download attachments.")


if __name__ == "__main__":
    main()

#succesful run with NSE