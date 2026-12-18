"""Track detection (flutter / se / gap), relevance gate and gap skills."""
from __future__ import annotations

import re

from jobhunter.models import Job, Track
from jobhunter.tailoring.skills import candidate_skills, find_skills, missing_skills

_IRRELEVANT = re.compile(
    r"\b(sales|marketing|hr|human resources|recruit\w*|talent acquisition|accountant|accounting|"
    r"customer (service|support|success)|call cent(er|re)|teacher|tutor|instructor|nurse|driver|"
    r"receptionist|secretary|procurement|warehouse|business development|account manager|"
    r"social media|content (writer|creator)|copywriter|graphic designer|video editor|"
    r"civil engineer|mechanical engineer|electrical engineer|chemical engineer|sales engineer|"
    r"cashier|technician|pharmac\w+|doctor|legal|lawyer|auditor|merchandiser)\b", re.IGNORECASE)
_MOBILE_TITLE = re.compile(r"\b(mobile|android|ios|cross[- ]?platform|app developer|apps? engineer)\b", re.IGNORECASE)
_SPECIAL_TITLE = re.compile(
    r"\b(back[- ]?end|front[- ]?end|devops|sre|qa|tester|testing|quality|data|machine learning|ml|ai|"
    r"security|network|database|dba|embedded|java|\.net|dotnet|php|python|react|angular|vue|node(\.?js)?|"
    r"golang|ruby|salesforce|sap|erp|support|sysadmin|system admin\w*|cloud|game|unity|wordpress|"
    r"automation|bi|etl|scrum|product|ui/?ux|designer|odoo|dynamics|d365|crm|consultant|sharepoint|"
    r"servicenow|oracle|power ?(apps|platform|bi)|operations|mainframe|cobol|rpa|uipath|magento|shopify)\b",
    re.IGNORECASE)
# generic engineering titles; used when there is no description to judge the stack from
_GENERIC_TITLE = re.compile(r"\b(software|developer|engineer|programmer|full[- ]?stack|sde|swe)\b", re.IGNORECASE)
_FLUTTER = re.compile(r"\bflutter\b", re.IGNORECASE)
_DART = re.compile(r"\bdart\b", re.IGNORECASE)
_NATIVE = {"Kotlin", "Swift", "Java", "Objective-C", "Jetpack Compose", "SwiftUI", "React Native"}


def is_relevant(job: Job) -> bool:
    return not _IRRELEVANT.search(job.title or "")


def detect_track(job: Job) -> Track:
    title, desc = job.title or "", job.description or ""
    text = f"{title}\n{desc}"
    if _FLUTTER.search(title) or _DART.search(title):
        return "flutter"
    flutter_desc = bool(_FLUTTER.search(desc))
    if _MOBILE_TITLE.search(title):
        if flutter_desc or _DART.search(desc):
            return "flutter"
        # native-only stack (Kotlin/Swift/Java/...) without Flutter -> gap; unspecified -> flutter
        return "gap" if _NATIVE & set(find_skills(text)) else "flutter"
    if _SPECIAL_TITLE.search(title):
        return "gap"
    if flutter_desc:
        return "flutter"
    if not desc.strip():  # title-only: only clearly generic engineering titles count as SE
        return "se" if _GENERIC_TITLE.search(title) else "gap"
    found = find_skills(text)
    if not found:
        return "se" if len(desc) < 300 else "gap"
    overlap = len(set(found) & candidate_skills()) / len(found)
    return "se" if overlap >= 0.4 else "gap"


def gap_skills(job: Job) -> list[str]:
    return missing_skills(f"{job.title}\n{job.description}")[:8]
