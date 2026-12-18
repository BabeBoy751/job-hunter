"""Convert the Alexandria software-house spreadsheet into config/companies_alexandria.yaml.

Usage:
    python scripts/import_alexandria.py "<path to .xlsx>" [output.yaml]

Deterministic part: reads the 'Companies' sheet, pulls the first http(s) URL
out of Website and Careers page URL, detects the ATS from the careers URL, and
writes the schema from config/settings.yaml. Hand-curated fixes (web checks,
split rows, extra companies) live in OVERRIDES and EXTRA below so a re-run
reproduces the file.
"""

import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import openpyxl
import yaml

# the sheet sits next to the repo folder (it is not committed)
DEFAULT_XLSX = Path(__file__).resolve().parents[2] / "Alexandria Software Houses (updated).xlsx"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "config" / "companies_alexandria.yaml"

URL_RE = re.compile(r"https?://[^\s;)]+")
EMAIL_RE = re.compile(r"\S+@\S+")
# Hosts that are job boards or listings, not the company's own careers page.
JOB_BOARD_HOSTS = ("wuzzuf.net", "bayt.com", "linkedin.com", "glassdoor.com")

# Hand-curated fixes keyed by company name (as written in the sheet, before cleanup).
# Keys: ats, ats_slug, careers_url, website, industry, notes, name.
OVERRIDES = {
    "Yassir (Egypt tech hub)": {"name": "Yassir", "industry": "Fintech / super app"},
    "Easygenerator": {"industry": "E-learning SaaS"},
    "FullStack (remote employer)": {
        "name": "FullStack",
        "industry": "Remote dev services",
        "notes": "Remote roles for Egypt, not based in Alexandria. Good match for Node.js + AI.",
    },
    "Alexandria For Programming (AlexApps)": {"name": "Alexandria For Programming", "website": "https://alexforprog.com"},
    "Ten Degrees (TenDegrees)": {"name": "Ten Degrees", "industry": "Mobile app company"},
    "3rabapp (ArabApp)": {"name": "3rabapp"},
    "rank": {"name": "Rank"},
    "Softxpert Egypt": {"industry": "Quality management software"},
    "INOVA": {"careers_url": None, "notes": "Careers link returns 404. Mobile and web app company (Egypt and KSA)."},
    "Integrated Solutions for Ports (ISFP)": {"industry": "Port automation software"},
    "CodeZone": {"industry": "ERP / healthcare software"},
    "Brightskies Technologies": {"industry": "Automotive / HPC software"},
    "Incorta": {"industry": "Data analytics software"},
    "novomind Egypt": {"industry": "E-commerce software"},
    "Sana Commerce": {"industry": "B2B e-commerce software"},
    "Kemet Systems": {"industry": "B2B SaaS"},
    "ArkLeap": {"industry": "Oracle implementation"},
    "Xlab Group": {"industry": "Advertising and software"},
    "All for One Egypt": {"industry": "IT services"},
    "Clarivate": {"industry": "Information services"},
    "Millennium Management LLC": {"industry": "Investment firm"},
    "Ten Degrees (TenDegrees)": {"name": "Ten Degrees", "industry": "Mobile app company"},
}

# Companies from the sheet that are a combined row ("A / B / C") in the source; split into one entry each.
SPLIT_NAMES = {
    "Spectrick / Gaiby / CRMotive / Gen-Z": ["Spectrick", "Gaiby", "CRMotive", "Gen-Z"],
    "Al Mashreq / Wide Horizons (Smouha)": ["Al Mashreq", "Wide Horizons"],
}

# Companies to add that are not in the sheet.
EXTRA = [
    {
        "name": "Eventum Solutions",
        "city": "Alexandria",
        "website": "https://www.eventumsolutions.com",
        "careers_url": "https://www.eventumsolutions.com/careers",
        "ats": "html",
        "ats_slug": None,
        "industry": "IT services / telecom",
        "priority": None,
        "notes": "Solitaire Tower, 14 May Ave. Careers page lists telecom roles only, no software openings now.",
    },
]

ATS_RULES = [
    # (host regex, path regex or None, ats)
    (r"^apply\.workable\.com$", r"^/([^/]+)", "workable"),
    (r"^jobs\.lever\.co$", r"^/([^/?]+)", "lever"),
    (r"^(job-)?boards\.greenhouse\.io$", r"^/([^/?]+)", "greenhouse"),
    (r"^([^.]+)\.zohorecruit\.com$", None, "zoho"),
    (r"^([^.]+)\.bamboohr\.com$", None, "bamboohr"),
    (r"^([^.]+)\.recruitee\.com$", None, "recruitee"),
    (r"^([^.]+)\.teamtailor\.com$", None, "teamtailor"),
    (r"^([^.]+)\.breezy\.hr$", None, "breezy"),
]


def first_url(text):
    if not text:
        return None
    m = URL_RE.search(str(text))
    return m.group(0).rstrip(".,") if m else None


def detect_ats(url):
    """Return (ats, slug) from a careers URL. Unknown hosts give ('html', None) or ('none', None)."""
    if not url:
        return "none", None
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path or "/"
    for host_re, path_re, ats in ATS_RULES:
        hm = re.match(host_re, host)
        if not hm:
            continue
        if path_re is None:
            return ats, hm.group(1)
        pm = re.match(path_re, path)
        if pm:
            return ats, pm.group(1)
        return ats, None
    return "html", None


def clean_notes(text):
    if not text:
        return ""
    text = EMAIL_RE.sub("", str(text)).replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    # Keep the first sentence or two so the yaml stays short.
    sentences = re.split(r"(?<=[.!?])\s+", text)
    short = " ".join(sentences[:2]).strip()
    return short[:220].rstrip()


def row_to_company(row, priority_label=None):
    name, website_raw, careers_raw, notes_raw = row["sheet_name"], row["website"], row["careers"], row["notes"]
    website = first_url(website_raw)
    careers_url = first_url(careers_raw)
    if careers_url and any(h in urlparse(careers_url).netloc for h in JOB_BOARD_HOSTS):
        careers_url = None
    ats, slug = detect_ats(careers_url)
    if ats == "html" and not careers_url:
        ats = "none"
    return {
        "name": name,
        "city": "Alexandria",
        "website": website,
        "careers_url": careers_url,
        "ats": ats,
        "ats_slug": slug if ats not in ("html", "none") else None,
        "industry": "Software house",
        "priority": priority_label,
        "notes": clean_notes(notes_raw),
    }


def apply_override(entry, sheet_name):
    ov = OVERRIDES.get(sheet_name, {})
    for key, value in ov.items():
        if key == "name":
            entry["name"] = value
        elif key in ("careers_url", "website", "industry", "notes"):
            entry[key] = value
    # Re-derive ATS if the careers URL was overridden.
    if "careers_url" in ov:
        ats, slug = detect_ats(entry["careers_url"])
        if ats == "html" and not entry["careers_url"]:
            ats = "none"
        entry["ats"] = ats
        entry["ats_slug"] = slug if ats not in ("html", "none") else None
    return entry


def read_rows(xlsx_path):
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb["Companies"]
    header = [str(c.value).strip() if c.value is not None else "" for c in next(ws.iter_rows(max_row=1))]
    idx = {h: i for i, h in enumerate(header)}
    rows = []
    for values in ws.iter_rows(min_row=2, values_only=True):
        if not values or not any(values):
            continue
        company = values[idx["Company"]]
        if not company:
            continue
        status = str(values[idx["Status"]] or "").lower()
        if any(word in status for word in ("closed", "irrelevant", "dead")):
            continue
        rows.append({
            "sheet_name": str(company).strip(),
            "priority": values[idx["Priority"]],
            "website": values[idx["Website"]],
            "careers": values[idx["Careers page URL"]],
            "notes": values[idx["Notes"]],
        })
    return rows


def build(xlsx_path):
    companies = []
    for r in read_rows(xlsx_path):
        if r["sheet_name"] in SPLIT_NAMES:
            for part in SPLIT_NAMES[r["sheet_name"]]:
                entry = row_to_company(dict(r, website=None, careers=None, notes=r["notes"]), r["priority"])
                entry["name"] = part
                entry["ats"] = "none"
                entry["ats_slug"] = None
                companies.append(entry)
            continue
        entry = row_to_company(r, r["priority"])
        entry = apply_override(entry, r["sheet_name"])
        companies.append(entry)
    companies.extend(EXTRA)
    return companies


def main():
    xlsx = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_XLSX
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUT
    companies = build(xlsx)
    header = (
        "# Alexandria software houses. Generated by scripts/import_alexandria.py from the\n"
        "# spreadsheet, then hand-checked. Priority is the sheet value (1 = apply first).\n"
    )
    body = yaml.safe_dump({"companies": companies}, sort_keys=False, allow_unicode=True, width=120)
    out.write_text(header + body, encoding="utf-8")
    print(f"wrote {len(companies)} companies to {out}")


if __name__ == "__main__":
    main()
