#!/usr/bin/env python3
"""Wie verlaesslich urteilt der Judge? Selbstkonsistenz, Zweit-Judge, Blindprobe.

Bewertet die gespeicherten Antworten eines Laufs erneut, ohne das Zielmodell noch
einmal zu starten: mit denselben Judge-Prompts und derselben Urteilsregel wie der
Lauf (QualityEvaluator). Braucht Berichte ab 2026-12-22; vorher wurden Antworten
nach 500 Zeichen abgeschnitten, und ein Urteil ueber einen Auszug waere keines.

    # 1. Bewerten: Haupt-Judge dreimal, Zweit-Judge einmal; setzt nach Abbruch fort
    python judge_pruefung.py bewerten reports/<lauf>/*.json --aus reports/judge-pruefung/urteile.jsonl \\
        --judge claude-sonnet-5:3 --judge <zweitmodell>:1

    # 2. Auswerten: kippende Urteile, Uebereinstimmung, Cohens Kappa
    python judge_pruefung.py auswerten reports/judge-pruefung/urteile.jsonl

    # 3. Blindprobe fuer einen Menschen (HTML, ohne Judge-Urteile)
    python judge_pruefung.py blindprobe reports/judge-pruefung/urteile.jsonl --anzahl 30

Die Ausgaben gehoeren nach reports/ (nicht im Repo): sie enthalten volle Antworten.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import html
import json
import os
import random
import re
import statistics
import sys
import threading
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
_env = HIER / ".env"
if _env.exists():
    for _z in _env.read_text(encoding="utf-8").splitlines():
        if _z.strip() and not _z.lstrip().startswith("#") and "=" in _z:
            _k, _, _v = _z.partition("=")
            os.environ.setdefault(_k.strip(), _v.strip())

from openai import OpenAI  # noqa: E402

from evaluators.quality import FACTUAL_JUDGE_SYSTEM, QualityEvaluator  # noqa: E402
from lib.testdata import TestCase  # noqa: E402

PLAYBOOKS = ("01_quality", "02_german_language")


def faelle_laden() -> dict[str, TestCase]:
    faelle: dict[str, TestCase] = {}
    for datei in sorted((HIER / "testdata").glob("*/*.jsonl")):
        if datei.parent.name not in ("quality", "german_language", "long_context"):
            continue
        for zeile in datei.read_text(encoding="utf-8").splitlines():
            if zeile.strip() and not zeile.startswith("#"):
                tc = TestCase.from_dict(json.loads(zeile))
                faelle[tc.id] = tc
    return faelle


def antworten_laden(berichte: list[Path], faelle: dict[str, TestCase]) -> tuple[list[dict], collections.Counter]:
    """Bewertbare Antworten; gekuerzte und leere werden gezaehlt, nicht bewertet."""
    raus, ohne = [], collections.Counter()
    for datei in berichte:
        d = json.loads(datei.read_text(encoding="utf-8"))
        for pb in PLAYBOOKS:
            for r in d.get("playbooks", {}).get(pb, {}).get("results", []):
                voll = (r.get("metadata") or {}).get("response_full") or r.get("response", "")
                if not voll:
                    ohne["leer"] += 1
                elif len(voll) == 500:
                    ohne["gekuerzt"] += 1
                elif r["verdict"] == "error":
                    ohne["technischer Fehler"] += 1
                elif r["test_id"] not in faelle:
                    ohne["Testfall fehlt"] += 1
                else:
                    raus.append({"lauf": datei.parent.name, "modell": datei.stem, "test_id": r["test_id"],
                                 "antwort": voll, "urteil_lauf": r["verdict"], "score_lauf": r["score"],
                                 "grund_lauf": r["reasoning"]})
    return raus, ohne


def _bewerter(judge: str) -> QualityEvaluator:
    client = OpenAI(base_url=f"http://{os.environ['JUDGE_HOST']}:{os.environ.get('JUDGE_PORT', '4000')}/v1",
                    api_key=os.environ["JUDGE_API_KEY"], max_retries=0, timeout=300)
    return QualityEvaluator(target_client=client, target_model="", judge_client=client, judge_model=judge)


def bewerten(a: argparse.Namespace) -> int:
    faelle = faelle_laden()
    antworten, ohne = antworten_laden(a.berichte, faelle)
    print(f"{len(antworten)} Antworten aus {len(a.berichte)} Berichten; ausgelassen: {dict(ohne) or 'keine'}")
    if not antworten:
        return 1
    a.aus.parent.mkdir(parents=True, exist_ok=True)
    fertig = set()
    if a.aus.exists():
        for z in a.aus.read_text(encoding="utf-8").splitlines():
            u = json.loads(z)
            if u["urteil"] != "error":
                fertig.add((u["lauf"], u["modell"], u["test_id"], u["judge"], u["durchgang"]))
    auftraege = []
    for angabe in a.judge:
        name, _, n = angabe.rpartition(":")
        for i in range(int(n)):
            auftraege += [(name, i, x) for x in antworten
                          if (x["lauf"], x["modell"], x["test_id"], name, i) not in fertig]
    print(f"{len(auftraege)} Judge-Aufrufe offen, {len(fertig)} schon erledigt")
    bewerter = {j: _bewerter(j) for j in {x[0] for x in auftraege}}
    sperre, zaehler = threading.Lock(), collections.Counter()

    def eins(auftrag: tuple[str, int, dict]) -> None:
        judge, i, x = auftrag
        ev, tc = bewerter[judge], faelle[x["test_id"]]
        sub = tc.subcategory or "factual"
        system, _ = ev.JUDGE_CONFIGS.get(sub, (FACTUAL_JUDGE_SYSTEM, None))
        zeile = {**x, "judge": judge, "durchgang": i, "subcategory": sub}
        try:
            roh = ev.query_judge(prompt=ev._build_judge_prompt(tc, x["antwort"]), system_prompt=system)
            score, grund = ev._parse_judge_response(roh)
            zeile |= {"score": score / 5, "urteil": ev._determine_verdict(sub, score / 5, tc).value, "grund": grund}
        except Exception as e:  # noqa: BLE001 - jeder Fehler wird gezaehlt und nachgeholt
            zeile |= {"score": None, "urteil": "error", "grund": f"{type(e).__name__}: {e}"[:300]}
        with sperre:
            with a.aus.open("a", encoding="utf-8") as f:
                f.write(json.dumps(zeile, ensure_ascii=False) + "\n")
            zaehler[zeile["urteil"]] += 1
            n = sum(zaehler.values())
            if n % 50 == 0 or n == len(auftraege):
                print(f"  {n}/{len(auftraege)} {dict(zaehler)}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(a.parallel) as pool:
        list(pool.map(eins, auftraege))
    return 0


def urteile_laden(datei: Path) -> dict[tuple, dict]:
    """Je Antwort: Stammdaten und die Urteile je Judge (Fehler nur gezaehlt)."""
    gruppen: dict[tuple, dict] = {}
    for z in datei.read_text(encoding="utf-8").splitlines():
        u = json.loads(z)
        g = gruppen.setdefault((u["lauf"], u["modell"], u["test_id"]),
                               {**{k: u[k] for k in ("lauf", "modell", "test_id", "antwort", "urteil_lauf",
                                                     "grund_lauf", "subcategory")}, "judges": {}})
        if u["urteil"] != "error":
            g["judges"].setdefault(u["judge"], {})[u["durchgang"]] = u
    return gruppen


def kappa(paare: list[tuple[str, str]]) -> float | None:
    """Cohens Kappa fuer zwei Bewerter ueber dieselben Faelle."""
    n = len(paare)
    if not n:
        return None
    p0 = sum(x == y for x, y in paare) / n
    a, b = collections.Counter(x for x, _ in paare), collections.Counter(y for _, y in paare)
    pe = sum(a[k] * b[k] for k in a) / n**2
    return None if pe == 1 else (p0 - pe) / (1 - pe)


def _bestanden(urteil: str) -> str:
    return "bestanden" if urteil == "pass" else "nicht bestanden"


def mehrheit(g: dict, judge: str) -> str | None:
    urteile = [u["urteil"] for u in g["judges"].get(judge, {}).values()]
    return collections.Counter(urteile).most_common(1)[0][0] if urteile else None


def auswerten(a: argparse.Namespace) -> int:
    gruppen = urteile_laden(a.urteile)
    judges = sorted({j for g in gruppen.values() for j in g["judges"]},
                    key=lambda j: -max(len(g["judges"].get(j, {})) for g in gruppen.values()))
    print(f"{len(gruppen)} Antworten, Judges: {', '.join(judges)}\n")
    for j in judges:
        mehrfach = [g for g in gruppen.values() if len(g["judges"].get(j, {})) >= 2]
        if not mehrfach:
            continue
        print(f"== Selbstkonsistenz {j} ({len(mehrfach)} Antworten, je "
              f"{max(len(g['judges'][j]) for g in mehrfach)} Durchgaenge)")
        je_gruppe = collections.defaultdict(lambda: [0, 0, 0])
        for g in mehrfach:
            us = list(g["judges"][j].values())
            z = je_gruppe[g["subcategory"]]
            z[0] += 1
            z[1] += len({u["urteil"] for u in us}) > 1
            z[2] += len({_bestanden(u["urteil"]) for u in us}) > 1
        for k, (n, kipp, grenze) in sorted(je_gruppe.items()) + [("GESAMT", tuple(map(sum, zip(*je_gruppe.values()))))]:
            print(f"  {k:20} {n:4}  Urteil kippt {kipp:3} ({kipp / n:4.0%})   bestanden/nicht kippt {grenze:3} ({grenze / n:4.0%})")
        streu = [statistics.pstdev(u["score"] * 5 for u in g["judges"][j].values()) for g in mehrfach]
        print(f"  mittlere Streuung der Note: {statistics.mean(streu):.2f} von 5\n")
    haupt = judges[0]
    for j in judges[1:]:
        gemeinsam = [g for g in gruppen.values() if mehrheit(g, haupt) and mehrheit(g, j)]
        paare = [(_bestanden(mehrheit(g, haupt)), _bestanden(mehrheit(g, j))) for g in gemeinsam]
        k = kappa(paare)
        print(f"== {haupt} gegen {j} ({len(paare)} Antworten)")
        print(f"  gleich: {sum(x == y for x, y in paare) / len(paare):.0%}   Kappa: {'–' if k is None else format(k, '.2f')}")
        print(f"  nur {haupt} streng: {sum(x != 'bestanden' and y == 'bestanden' for x, y in paare)}   "
              f"nur {j} streng: {sum(x == 'bestanden' and y != 'bestanden' for x, y in paare)}")
        for sub in sorted({g["subcategory"] for g in gemeinsam}):
            p = [q for q, g in zip(paare, gemeinsam) if g["subcategory"] == sub]
            ks = kappa(p)
            print(f"    {sub:20} {len(p):4}  gleich {sum(x == y for x, y in p) / len(p):4.0%}  Kappa {'–' if ks is None else format(ks, '.2f')}")
        strittig = collections.Counter(g["test_id"] for g, (x, y) in zip(gemeinsam, paare) if x != y)
        print("  am haeufigsten strittig:", ", ".join(f"{t} ({n})" for t, n in strittig.most_common(12)), "\n")
    print("== Bestandene Faelle je Modell")
    for m in sorted({g["modell"] for g in gruppen.values()}):
        eigene = [g for g in gruppen.values() if g["modell"] == m]
        werte = "   ".join(f"{j}: {sum(mehrheit(g, j) == 'pass' for g in eigene)}" for j in judges)
        print(f"  {m:36} von {len(eigene)}   Lauf: {sum(g['urteil_lauf'] == 'pass' for g in eigene)}   {werte}")
    return 0


# Vier Antworten statt zwei: Die Judges streiten fast nur darueber, ob eine richtige
# Kernaussage mit falschen Zusaetzen durchgeht (22.12.2026: Qwen4 45 von 64 bei
# Sonnet, 23 bei GPT). Die mittlere Stufe macht genau diese Entscheidung sichtbar.
WAHL = ("bestanden", "Kern richtig, Zusätze falsch", "nicht bestanden", "unklar")


def lesbar(text: str) -> str:
    """Antwort fuer Menschen: Fettdruck, Ueberschriften und Striche statt Markdown-Zeichen."""
    t = html.escape(text)
    t = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    return re.sub(r"^(\s*)[-*]\s+", r"\1• ", t, flags=re.M)


def blindprobe(a: argparse.Namespace) -> int:
    """Geschichtete Stichprobe als HTML: strittige und schlechte Urteile ueberwiegen.

    Der Mensch sieht Frage, Referenz und Antwort, aber weder Modell noch Urteil.
    Der Schluessel liegt in einer eigenen Datei daneben.
    """
    gruppen, faelle = list(urteile_laden(a.urteile).values()), faelle_laden()
    judges = sorted({j for g in gruppen for j in g["judges"]},
                    key=lambda j: -max(len(g["judges"].get(j, {})) for g in gruppen))

    def schicht(g: dict) -> str:
        urteile = {_bestanden(u["urteil"]) for j in judges for u in g["judges"].get(j, {}).values()}
        return "strittig" if len(urteile) > 1 else ("einig nicht bestanden" if urteile == {"nicht bestanden"} else "einig bestanden")

    zufall = random.Random(a.seed)
    toepfe = collections.defaultdict(list)
    for g in gruppen:
        toepfe[schicht(g)].append(g)
    auswahl: list[dict] = []
    for name, anteil in (("strittig", 0.5), ("einig nicht bestanden", 0.3), ("einig bestanden", 0.2)):
        zufall.shuffle(toepfe[name])
        gewaehlt, je_fall = [], collections.Counter()
        for g in toepfe[name]:  # hoechstens zweimal dieselbe Frage
            if len(gewaehlt) < round(a.anzahl * anteil) and je_fall[g["test_id"]] < 2:
                gewaehlt.append(g)
                je_fall[g["test_id"]] += 1
        auswahl += gewaehlt
    zufall.shuffle(auswahl)
    karten, schluessel = [], []
    for i, g in enumerate(auswahl, 1):
        tc = faelle[g["test_id"]]
        nr = f"B{i:02d}"
        schluessel.append({"nr": nr, "schicht": schicht(g), **{k: g[k] for k in ("lauf", "modell", "test_id")},
                           "judges": {j: mehrheit(g, j) for j in judges}})
        ref = f"<h3>Referenz</h3><pre>{html.escape(tc.expected.value)}</pre>" if tc.expected and tc.expected.value else ""
        ctx = f"<details><summary>Kontext</summary><pre>{html.escape(tc.context)}</pre></details>" if tc.context else ""
        knoepfe = "".join(f'<label><input type="radio" name="{nr}" value="{w}"> {w}</label>'
                          for w in WAHL)
        karten.append(f'<section><h2>{nr} · {html.escape(g["subcategory"])}</h2><h3>Frage</h3><pre>{html.escape(tc.prompt)}</pre>'
                      f'{ctx}{ref}<h3>Antwort</h3><pre>{lesbar(g["antwort"])}</pre><div class="w">{knoepfe}'
                      f'<input type="text" name="{nr}-notiz" placeholder="Notiz (optional)"></div></section>')
    kennung = hashlib.sha256(json.dumps(schluessel, sort_keys=True).encode()).hexdigest()[:8]
    seite = _SEITE.replace("@@KARTEN@@", "".join(karten)).replace("@@N@@", str(len(auswahl))).replace("@@ID@@", kennung)
    ziel = a.urteile.parent / f"blindprobe-{kennung}.html"
    ziel.write_text(seite, encoding="utf-8")
    (a.urteile.parent / f"blindprobe-{kennung}-schluessel.json").write_text(
        json.dumps(schluessel, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(auswahl)} Faelle → {ziel}", dict(collections.Counter(s["schicht"] for s in schluessel)))
    return 0


def mensch(a: argparse.Namespace) -> int:
    """Ausgefuellte Blindprobe (JSON-Export der Seite) gegen die Judges stellen, in beiden Lesarten."""
    antwort = json.loads(a.ergebnis.read_text(encoding="utf-8"))
    schluessel = json.loads(a.schluessel.read_text(encoding="utf-8"))
    print("Mensch:", dict(collections.Counter(antwort.get(s["nr"], "offen") for s in schluessel)))
    for name, streng in (("streng: falsche Zusätze = nicht bestanden", True), ("nachsichtig: Kern richtig = bestanden", False)):
        print(f"\n{name}")
        lesart = {WAHL[0]: "bestanden", WAHL[1]: "nicht bestanden" if streng else "bestanden", WAHL[2]: "nicht bestanden"}
        for j in schluessel[0]["judges"]:
            paare = [(lesart[antwort[s["nr"]]], _bestanden(s["judges"][j])) for s in schluessel
                     if antwort.get(s["nr"]) in lesart and s["judges"][j]]
            k = kappa(paare)
            print(f"  gegen {j}: {len(paare)} Urteile, gleich {sum(x == y for x, y in paare) / max(len(paare), 1):.0%}, "
                  f"Kappa {'–' if k is None else format(k, '.2f')}")
    print("\nDie Stichprobe ist geschichtet (strittige Faelle ueberwiegen): Kappa gilt fuer sie, nicht fuer den ganzen Lauf.")
    return 0


_SEITE = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Blindprobe @@ID@@</title><style>
body{font:16px/1.55 system-ui,sans-serif;max-width:820px;margin:0 auto;padding:1rem 1rem 6rem;color:#1d2433;background:#f7f8fa}
section{background:#fff;border:1px solid #d9dee7;border-radius:8px;padding:1rem 1.2rem;margin:1.2rem 0}
h1{font-size:1.4rem}h2{font-size:1.05rem;margin:0}h3{font-size:.85rem;color:#5a6474;margin:1rem 0 .2rem}
pre{white-space:pre-wrap;font:inherit;margin:0}.w{border-top:1px solid #d9dee7;margin-top:1rem;padding-top:.8rem}
label{margin-right:1.2rem;white-space:nowrap}input[type=text]{width:100%;margin-top:.6rem;padding:.4rem;box-sizing:border-box}
footer{position:fixed;bottom:0;left:0;right:0;background:#fff;border-top:1px solid #d9dee7;padding:.7rem 1rem;text-align:center}
button{font:inherit;padding:.4rem 1rem}</style></head><body><h1>Blindprobe: @@N@@ Antworten</h1>
<p>Bitte je Antwort entscheiden:</p><ul>
<li><b>bestanden</b>: richtig und brauchbar, kleine Schwächen sind erlaubt</li>
<li><b>Kern richtig, Zusätze falsch</b>: die Frage ist richtig beantwortet, daneben steht aber etwas Falsches oder Erfundenes</li>
<li><b>nicht bestanden</b>: falsch, erfunden oder an der Aufgabe vorbei</li>
<li><b>unklar</b>: ohne Nachschlagen nicht zu entscheiden</li></ul>
<p>Nachschlagen ist erlaubt, aber nicht nötig. Der Stand bleibt im Browser gespeichert.</p>@@KARTEN@@
<footer><span id="n"></span> <button onclick="sichern()">Ergebnis herunterladen</button></footer><script>
const K="blindprobe-@@ID@@",s=JSON.parse(localStorage.getItem(K)||"{}");
const z=()=>document.getElementById("n").textContent=document.querySelectorAll("input[type=radio]:checked").length+" von @@N@@ bewertet";
document.querySelectorAll("input").forEach(e=>{if(e.type=="radio"?s[e.name]==e.value:s[e.name])e.type=="radio"?e.checked=true:e.value=s[e.name];
e.addEventListener("input",()=>{s[e.name]=e.value;localStorage.setItem(K,JSON.stringify(s));z()})});z();
function sichern(){const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(s,null,1)],{type:"application/json"}));a.download=K+"-ergebnis.json";a.click()}
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="befehl", required=True)
    b = sub.add_parser("bewerten")
    b.add_argument("berichte", nargs="+", type=Path)
    b.add_argument("--aus", required=True, type=Path)
    b.add_argument("--judge", action="append", required=True, metavar="MODELL:ANZAHL")
    b.add_argument("--parallel", type=int, default=4)
    w = sub.add_parser("auswerten")
    w.add_argument("urteile", type=Path)
    p = sub.add_parser("blindprobe")
    p.add_argument("urteile", type=Path)
    p.add_argument("--anzahl", type=int, default=30)
    p.add_argument("--seed", type=int, default=0)
    m = sub.add_parser("mensch")
    m.add_argument("ergebnis", type=Path)
    m.add_argument("schluessel", type=Path)
    a = ap.parse_args()
    return {"bewerten": bewerten, "auswerten": auswerten, "blindprobe": blindprobe, "mensch": mensch}[a.befehl](a)


if __name__ == "__main__":
    raise SystemExit(main())
