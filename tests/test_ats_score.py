from pathlib import Path

import docx
import pytest

from jobhunter.tailoring import ats_score as a

JD = """Mobile Developer (Flutter)
About us: we build apps.
Requirements:
- Strong Flutter and Dart, Flutter state management
- Experience with Python backend scripts
Nice to have:
- Kotlin
- Swift
"""
CV = "Software Engineer. Built Flutter apps with Dart and BLoC. Used Mobile Developer practices."


def kws():
    return a.jd_keywords("Senior Flutter Mobile Developer", JD)


def test_ordering():
    k = kws()
    assert k[0] == "Flutter"
    assert k.index("Dart") < k.index("Kotlin")
    assert k.index("Python") < k.index("Swift")
    assert "mobile developer" in k and "flutter mobile developer" in k
    assert {"Kotlin", "Swift"} <= set(k.nice)


def test_score_bounds_and_coverage():
    k = kws()
    s = a.score(CV, k)
    assert 0 < s < 100
    assert a.score("", k) == 0
    assert a.score(CV, []) == 0
    assert a.score(CV + " Python Kotlin Swift State Management flutter mobile developer", k) == 100
    cov, unc = a.coverage(CV, k)
    assert "Flutter" in cov and "Python" in unc and sorted(cov + unc) == sorted(k)


def test_honest_vs_missing():
    k = kws()
    assert "Kotlin" in a.honest_additions(CV, k)
    assert "Python" not in a.honest_additions(CV, k)
    assert {"Python", "Swift"} <= set(a.truly_missing(CV, k))
    assert "Kotlin" not in a.truly_missing(CV, k)


def test_docx_text_with_table(tmp_path):
    d = docx.Document()
    d.add_paragraph("Summary line")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Skills"
    t.cell(0, 1).text = "Flutter, Dart"
    p = tmp_path / "x.docx"
    d.save(p)
    txt = a.docx_text(p)
    assert "Summary line" in txt and "Flutter, Dart" in txt


def test_real_cv_smoke():
    p = Path(__file__).resolve().parents[1] / "private" / "cv_flutter.docx"
    if not p.exists():
        pytest.skip("private CV absent")
    assert len(a.docx_text(p)) > 100
