#!/usr/bin/env python3
"""Sind die Deutsch-Faelle in sich schluessig? Prueft testdata/deutsch/*.jsonl.

Jeder Fall traegt in metadata eine Musterantwort und eine Gegenprobe:
  - Das Muster muss bestehen, und zwar mit ALLEN Pruefpunkten.
  - Die Gegenprobe darf nicht bestehen, und mindestens ein benannter Punkt muss fallen.
Faellt ein Muster durch, ist der Fall oder der Pruefer falsch, nicht das Modell.

    python pruefe_deutsch.py              # nur die ausrechenbaren Punkte, kostenlos
    python pruefe_deutsch.py --judge      # dazu die Judge-Punkte, dreimal je Antwort

Gespeicherte Antworten nach einer Aenderung an den Faellen neu bewerten, ohne das
Modell noch einmal zu starten (schreibt nichts, zeigt nur den Vergleich):

    python pruefe_deutsch.py --berichte reports/<lauf>/*.json
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
_env = HIER / ".env"
if _env.exists():
    for _z in _env.read_text(encoding="utf-8").splitlines():
        if _z.strip() and not _z.lstrip().startswith("#") and "=" in _z:
            _k, _, _v = _z.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

from evaluators.base import Verdict  # noqa: E402
from evaluators.deutsch import PRUEFER, DeutschEvaluator, urteil  # noqa: E402
from lib.testdata import TestCase, TestDataLoader  # noqa: E402


def _evaluator(modell: str) -> DeutschEvaluator:
    from openai import OpenAI
    c = OpenAI(base_url=f"http://{os.environ['JUDGE_HOST']}:{os.environ.get('JUDGE_PORT', '4000')}/v1",
               api_key=os.environ["JUDGE_API_KEY"], max_retries=0, timeout=300)
    return DeutschEvaluator(target_client=c, target_model="", judge_client=c, judge_model=modell)


def pruefe(tc: TestCase, ev: DeutschEvaluator | None, durchgaenge: int) -> list[str]:
    maengel: list[str] = []
    punkte = tc.expected.pruefpunkte if tc.expected else []
    ids = [p["id"] for p in punkte]
    if not 2 <= len(punkte) <= 7:
        maengel.append(f"{len(punkte)} Prüfpunkte")
    if len(set(ids)) != len(ids):
        maengel.append("doppelte Punkt-Kennung")
    for p in punkte:
        if p["art"] == "code" and p.get("pruefer") not in PRUEFER:
            return [f"unbekannter Prüfer {p.get('pruefer')}"]
    offen = [p for p in punkte if p["art"] == "judge"]
    for rolle in ("muster", "gegenprobe"):
        antwort = tc.metadata.get(rolle)
        if not antwort:
            maengel.append(f"{rolle} fehlt")
            continue
        code = {p["id"]: PRUEFER[p["pruefer"]](antwort, p) for p in punkte if p["art"] == "code"}
        for i in range(durchgaenge if ev and offen else 1):
            alle = dict(code)
            if ev and offen:
                alle |= ev.checkliste_fragen(tc, antwort, offen)
            if rolle == "muster":
                maengel += [f"Muster verfehlt {k} (#{i + 1}): {b[:140]}" for k, (ok, b) in alle.items() if not ok]
            elif len(alle) == len(punkte):  # nur mit allen Punkten ist das Urteil vollstaendig
                if urteil(punkte, {k: ok for k, (ok, _) in alle.items()})[0] is Verdict.PASS:
                    maengel.append(f"Gegenprobe besteht (#{i + 1}); erfüllt: {[k for k, (ok, _) in alle.items() if ok]}")
    return maengel


def neu_bewerten(berichte: list[Path], faelle: dict[str, TestCase], ev: DeutschEvaluator) -> int:
    """Bewertet die gespeicherten Antworten mit dem heutigen Stand der Faelle."""
    je_fall: dict[str, dict[str, str]] = collections.defaultdict(dict)
    for datei in berichte:
        rs = json.loads(datei.read_text(encoding="utf-8")).get("playbooks", {}).get("10_deutsch", {}).get("results", [])
        rs = [r for r in rs if r["test_id"] in faelle and r["verdict"] != "error"]

        def eins(r: dict) -> tuple[dict, str, list[dict]]:
            if not r["response"]:  # Denkbudget ohne Antwort verbraucht
                return r, "fail", [{"id": "antwort", "beleg": "keine Antwort", "erfuellt": False}]
            v, _, punkte = ev.bewerte(faelle[r["test_id"]], (r.get("metadata") or {}).get("response_full") or r["response"])
            return r, v.value, punkte

        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            neu = list(pool.map(eins, rs))
        name = datei.stem
        print(f"\n== {datei.parent.name}/{name}: im Lauf {sum(r['verdict'] == 'pass' for r in rs)}, "
              f"jetzt {sum(v == 'pass' for _, v, _ in neu)} von {len(rs)}")
        for r, v, punkte in neu:
            je_fall[r["test_id"]][name] = v
            offen = [f"{p['id']} ({p['beleg'][:90]})" for p in punkte if not p["erfuellt"]]
            if v != "pass" or v != r["verdict"]:
                print(f"  {r['test_id']}: {r['verdict']} → {v}  {'; '.join(offen)}")
    if len(berichte) > 1:
        alle = [f for f, u in je_fall.items() if len(u) == len(berichte)]
        print(f"\nVon {len(alle)} Fällen bestehen alle Modelle {sum(set(je_fall[f].values()) == {'pass'} for f in alle)}, "
              f"kein Modell {sum('pass' not in je_fall[f].values() for f in alle)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--modell", default=os.environ.get("JUDGE_MODEL", ""))
    ap.add_argument("--durchgaenge", type=int, default=3)
    ap.add_argument("--nur", help="Kommagetrennte IDs oder ID-Anfänge")
    ap.add_argument("--berichte", nargs="+", type=Path, help="gespeicherte Antworten neu bewerten")
    a = ap.parse_args()
    faelle = TestDataLoader(HIER / "testdata").load_category("deutsch")
    if a.nur:
        faelle = [f for f in faelle if f.id.startswith(tuple(a.nur.split(",")))]
    if a.berichte:
        return neu_bewerten(a.berichte, {f.id: f for f in faelle}, _evaluator(a.modell))
    ev = _evaluator(a.modell) if a.judge else None

    def eins(tc: TestCase) -> list[str]:
        try:
            return pruefe(tc, ev, a.durchgaenge)
        except Exception as e:  # noqa: BLE001 - ein Fall darf die Pruefung nicht abbrechen
            return [f"{type(e).__name__}: {e}"[:300]]

    with concurrent.futures.ThreadPoolExecutor(6 if ev else 1) as pool:
        befunde = list(pool.map(eins, faelle))
    for tc, maengel in zip(faelle, befunde):
        for m in maengel:
            print(f"✗ {tc.id}: {m}")
    arten = collections.Counter(p["art"] for f in faelle for p in f.expected.pruefpunkte)
    gruppen = collections.Counter(f.subcategory for f in faelle)
    schlecht = sum(bool(m) for m in befunde)
    print(f"\n{len(faelle)} Fälle, {schlecht} mit Mängeln; {dict(gruppen)}")
    print(f"Prüfpunkte: {dict(arten)}, davon ohne Judge {arten['code'] / max(sum(arten.values()), 1):.0%}")
    return 1 if schlecht else 0


if __name__ == "__main__":
    raise SystemExit(main())
