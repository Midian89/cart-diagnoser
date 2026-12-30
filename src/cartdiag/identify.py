"""Partial identification against the No-Intro catalogue (V2 spec).

The V1 matcher compares a dump byte-for-byte against registered
reference dumps -- useless for a faulty dump of a game we do not own a
clean copy of. The catalogue matcher works from metadata only (the
DAT carries titles, sizes and hashes of the CLEAN roms; a faulty
dump's hashes never match, so hashes are never used here). It scores
each size-matched candidate on the header fragments that survive the
dump's own fault pattern:

- the Genesis header title fields (domestic + overseas), compared
  only at byte positions the fault left informative, with
  separator equivalence (space / '-' / '_') because header titles
  and DAT titles punctuate differently ('RED-ZONE' vs 'Red Zone');
- the header serial field against the DAT serial (product code),
  when the DAT records one;
- exact ROM size (a filter, not a score).

Honesty rules: a position counts only when the analysis proves the
byte carrying it survived (no constant word lane, no constant byte
bits garbling it). Catalogue-only identification is capped at
'provisional' -- a ranked candidate list with the evidence used and
missing per candidate, never a single claimed identity. Byte-exact
identity remains the fingerprint/matcher path.
"""

import re

from .sanitize import sanitize_text

PLATFORM_NAMES = {"genesis": "Sega Genesis"}

_TITLE_LEN = 48
_SERIAL_LEN = 14
_SEPARATORS = {" ", "-", "_"}


def _base_title(dat_name):
    """'Red Zone (USA, Europe)' -> 'RED ZONE' (header form)."""
    name = re.sub(r"\s*[\(\[][^\(\)\[\]]*[\)\]]", "", dat_name or "")
    return name.strip().upper()


def _informative_positions(analysis):
    """Per-position byte reliability for Genesis header fields.

    Returns a function pos -> bool. A position is informative when
    the byte lane carrying it is not held constant (word-bit
    analysis) and no byte bit is held constant (which would garble
    the character itself, e.g. a nibble-masked read).
    """
    if analysis.get("constant_zero_byte_bits") or \
            analysis.get("constant_one_byte_bits"):
        return lambda pos: False
    dead_word_bits = set()
    for name in (analysis.get("constant_zero_data_bits", [])
                 + analysis.get("constant_one_data_bits", [])):
        try:
            dead_word_bits.add(int(name[1:]))
        except (ValueError, IndexError):
            pass
    high_dead = all(b in dead_word_bits for b in range(8, 16))
    low_dead = all(b in dead_word_bits for b in range(0, 8))

    def informative(pos):
        if pos % 2 == 0 and high_dead:
            return False
        if pos % 2 == 1 and low_dead:
            return False
        return True

    return informative


def _char_eq(a, b):
    if a == b:
        return True
    return a in _SEPARATORS and b in _SEPARATORS


def _fragment_agreement(dump_field, candidate_text, informative):
    """Agreement over informative positions where either side carries
    a non-padding character. Returns (agreement, compared)."""
    cand = (candidate_text or "").ljust(len(dump_field))
    matched = compared = 0
    for i, raw in enumerate(dump_field):
        if not informative(i):
            continue
        d = chr(raw) if raw not in (0x00,) else " "
        c = cand[i] if i < len(cand) else " "
        if d == " " and c == " ":
            continue
        compared += 1
        if _char_eq(d, c):
            matched += 1
    if compared == 0:
        return 0.0, 0
    return matched / compared, compared


_RESULT_STATUS = {
    "provisional": "partial",
    "multiple_candidates": "ambiguous",
    "not_identified": "unknown",
}

_SCORE_SEMANTICS = (
    "Scores are ranking/similarity scores over surviving header "
    "evidence. They are NOT probabilities and NOT confidence "
    "percentages.")

_EVIDENCE_EXCLUDED = [
    {"item": "ROM hashes (CRC32/MD5/SHA-1)",
     "reason": "a faulty dump's hashes never match clean reference "
               "hashes; hash identity is the fingerprint path"},
    {"item": "header positions on lanes the fault held constant",
     "reason": "positions proven uninformative by the fault analysis "
               "are excluded from scoring"},
]


def _empty_explanation(catalogue_total=0, size_matched=0):
    return {
        "candidate_set": {
            "catalogue_total": catalogue_total,
            "size_matched": size_matched,
            "filter_basis": "exact ROM size equality (a filter, "
                            "not a score)",
        },
        "evidence_used": [],
        "evidence_excluded": [dict(e) for e in _EVIDENCE_EXCLUDED],
        "distinguishing": {
            "top": None, "runner_up": None, "score_gap": None,
            "fields_compared": ["header_title", "header_serial"],
            "what_would_distinguish": (
                "No candidate pair exists to distinguish: the "
                "candidate set is empty or unscored."),
        },
        "score_semantics": _SCORE_SEMANTICS,
    }


def rank_catalogue_candidates(conn, data, analysis, limit=10):
    """Rank catalogue candidates for a dump. Returns a matcher-shaped
    dict: {state, best, separation, candidates, source, ...}.

    Round 1, item 6: the result also carries "result_status" (the
    user-facing status mapped from state) and an "explanation" of
    the candidate set, the evidence used and excluded, and what
    would distinguish the top two candidates. Scores are ranking /
    similarity scores -- never probabilities.
    """
    platform_name = PLATFORM_NAMES.get(analysis.get("platform"))
    result = {"state": "not_identified", "best": None,
              "separation": None, "candidates": [],
              "source": "no-intro-catalogue", "reason": None,
              "result_status": "unknown",
              "explanation": _empty_explanation()}
    if platform_name is None or analysis.get("platform") != "genesis":
        result["reason"] = "catalogue ranking is Genesis-only in v2"
        return result
    if len(data) < 0x200:
        result["reason"] = "dump too small to carry a Genesis header"
        return result

    # The catalogue total counts the DAT-imported catalogue rows
    # for the platform (the set this ranking actually draws from),
    # not locally registered reference dumps.
    catalogue_total = conn.execute(
        "SELECT COUNT(*) FROM rom_reference rr"
        " JOIN game_variant gv ON gv.id = rr.game_variant_id"
        " JOIN game g ON g.id = gv.game_id"
        " JOIN platform p ON p.id = g.platform_id"
        " WHERE p.name = ? AND gv.notes = 'DAT import'",
        (platform_name,)).fetchone()[0]

    rows = conn.execute(
        "SELECT g.title AS title, gv.product_code AS serial,"
        " rr.expected_size AS size FROM rom_reference rr"
        " JOIN game_variant gv ON gv.id = rr.game_variant_id"
        " JOIN game g ON g.id = gv.game_id"
        " JOIN platform p ON p.id = g.platform_id"
        " WHERE p.name = ? AND rr.expected_size = ?",
        (platform_name, len(data))).fetchall()
    if not rows:
        result["reason"] = "no catalogue candidates at this size"
        result["explanation"] = _empty_explanation(
            catalogue_total=catalogue_total, size_matched=0)
        return result

    informative = _informative_positions(analysis)
    domestic = data[0x120:0x120 + _TITLE_LEN]
    overseas = data[0x150:0x150 + _TITLE_LEN]
    serial_field = data[0x180:0x180 + _SERIAL_LEN]

    scored = []
    for row in rows:
        base = _base_title(row["title"])
        t_dom, n_dom = _fragment_agreement(domestic, base, informative)
        t_ovs, n_ovs = _fragment_agreement(overseas, base, informative)
        if n_ovs >= n_dom:
            title_agreement, compared = t_ovs, n_ovs
        else:
            title_agreement, compared = t_dom, n_dom
        used = ["size"]
        missing = []
        if compared:
            used.append("header_title")
        else:
            missing.append("header_title")
        serial_agreement = None
        serial_compared = 0
        serial = (row["serial"] or "").strip().upper()
        if serial:
            best_s = 0.0
            best_n = 0
            for form in (serial, "GM " + serial):
                s, n = _fragment_agreement(
                    serial_field, form, informative)
                if n > best_n or (n == best_n and s > best_s):
                    best_s, best_n = s, n
            if best_n:
                serial_agreement, serial_compared = best_s, best_n
                used.append("header_serial")
            else:
                missing.append("header_serial")
        else:
            missing.append("header_serial")
        if serial_agreement is not None:
            score = 0.75 * title_agreement + 0.25 * serial_agreement
        else:
            score = title_agreement
        scored.append({
            "name": row["title"],
            "agreement": score,
            "title_agreement": title_agreement,
            "serial_agreement": serial_agreement,
            "compared_positions": compared,
            "serial_compared_positions": serial_compared,
            "size": row["size"],
            "evidence_used": used,
            "evidence_missing": missing,
        })
    scored.sort(key=lambda c: (-c["agreement"], c["name"]))
    top = scored[0]
    second = scored[1] if len(scored) > 1 else None
    separation = (top["agreement"]
                  - (second["agreement"] if second else 0.0))
    result["separation"] = separation
    result["candidates"] = scored[:limit]
    result["candidate_count"] = len(scored)
    if top["title_agreement"] >= 0.999 and top["compared_positions"] >= 4:
        if separation >= 0.05:
            result["state"] = "provisional"
            result["best"] = top["name"]
        else:
            result["state"] = "multiple_candidates"
            result["best"] = top["name"]
    elif top["agreement"] >= 0.9:
        result["state"] = ("provisional" if separation >= 0.05
                           else "multiple_candidates")
        result["best"] = top["name"]
    else:
        result["reason"] = (
            "best catalogue candidate scores %.3f (< 0.9); surviving "
            "header evidence does not separate a candidate"
            % top["agreement"])
    result["result_status"] = _RESULT_STATUS[result["state"]]
    dead_lines = (list(analysis.get("constant_zero_data_bits", []))
                  + list(analysis.get("constant_one_data_bits", [])))
    if second is not None:
        lanes = (", ".join(dead_lines) if dead_lines
                 else "the dead lane(s)")
        distinguish = (
            f"The top two candidates' expected header titles differ "
            f"('{_base_title(top['name'])}' vs "
            f"'{_base_title(second['name'])}'); a read with {lanes} "
            f"alive would expose the full title and serial "
            f"characters and separate them.")
    else:
        distinguish = (
            "Only one candidate was size-matched, so there is no "
            "runner-up to distinguish it from; a read with the dead "
            "lane(s) alive would expose the full title and serial "
            "characters and confirm or refute it.")
    result["explanation"] = {
        "candidate_set": {
            "catalogue_total": catalogue_total,
            "size_matched": len(rows),
            "filter_basis": "exact ROM size equality (a filter, "
                            "not a score)",
        },
        "evidence_used": list(top["evidence_used"]),
        "evidence_excluded": [dict(e) for e in _EVIDENCE_EXCLUDED],
        "distinguishing": {
            "top": top["name"],
            "runner_up": second["name"] if second else None,
            "score_gap": separation,
            "fields_compared": ["header_title", "header_serial"],
            "what_would_distinguish": distinguish,
        },
        "score_semantics": _SCORE_SEMANTICS,
    }
    return result


# ------------------------------------------- display candidate policy
#
# Round 2, item 6: exact-match candidate hygiene. This is a
# PRESENTATION-ONLY policy shared by the report and the GUI: it
# decides which candidates a surface may SHOW for a given
# identification state. The catalogue, the stored matcher results
# and all evidence are untouched -- filtering happens here, at
# display time, and nowhere else.
#
# States (the Round 1 result_status vocabulary):
# - exact:     show the exact result plus relevant variant/region
#              distinctions ONLY (same base title, different
#              region/variant suffix). Zero-score unrelated titles
#              are never shown.
# - partial:   a strong partial -- show ranked alternatives with
#              their evidence, best first. Zero-score candidates
#              carry no evidence and are not shown.
# - ambiguous: show the competing candidates (those within the
#              ambiguity window of the top score) plus what
#              separates them.
# - unknown:   show no candidates; show the explanation of why
#              nothing was identified instead.

AMBIGUITY_WINDOW = 0.05
DISPLAY_LIMIT = 5


def _display_entry(candidate, origin, kind):
    used = list(candidate.get("evidence_used")
                or ["surviving-bit agreement"])
    missing = list(candidate.get("evidence_missing") or [])
    return {
        "name": sanitize_text(candidate.get("name") or ""),
        "score": candidate.get("agreement"),
        "score_label": ("ranking score (similarity, not a "
                        "probability)" if origin == "catalogue"
                        else "surviving-bit agreement"),
        "origin": origin,
        "kind": kind,
        "evidence_used": used,
        "evidence_missing": missing,
        "title_agreement": candidate.get("title_agreement"),
        "serial_agreement": candidate.get("serial_agreement"),
        "coverage": candidate.get("coverage"),
    }


def candidate_display(summary=None, fingerprint=None, byte_match=None,
                      catalogue=None, limit=DISPLAY_LIMIT):
    """The display candidate list + state for one diagnosis.

    summary: the report's identification_summary dict.
    fingerprint: the sha256 fingerprint row (exact identity), if any.
    byte_match: the engine.match_references result, if any.
    catalogue: the rank_catalogue_candidates result, if any.

    Returns {"state", "best", "candidates", "explanation",
    "what_separates", "source"}. Candidate names are sanitized for
    display (see sanitize.py); scores and evidence are copied, never
    recomputed.
    """
    summary = summary or {}
    status = summary.get("status")
    byte_match = byte_match if isinstance(byte_match, dict) else None
    catalogue = catalogue if isinstance(catalogue, dict) else None
    # A byte-match dict handed in via the catalogue slot (the service
    # stores the catalogue result under the same report field when no
    # byte candidates exist) is recognised by its source tag.
    if catalogue is not None and byte_match is not None and \
            byte_match.get("source") == "no-intro-catalogue":
        byte_match = None

    exact_name = None
    if fingerprint and fingerprint.get("game_title"):
        exact_name = fingerprint["game_title"]
    elif status == "exact":
        exact_name = summary.get("best")

    if exact_name:
        entries = [{
            "name": sanitize_text(exact_name),
            "score": None,
            "score_label": "sha256 fingerprint of a registered "
                           "reference",
            "origin": "fingerprint",
            "kind": "exact",
            "evidence_used": ["sha256"],
            "evidence_missing": [],
            "title_agreement": None,
            "serial_agreement": None,
        }]
        base = _base_title(exact_name)
        seen = {sanitize_text(exact_name)}
        for origin, result in (("byte_reference", byte_match),
                               ("catalogue", catalogue)):
            for cand in (result or {}).get("candidates", []):
                name = cand.get("name") or ""
                if _base_title(name) != base or not name:
                    continue
                shown = sanitize_text(name)
                if shown in seen:
                    continue
                # A variant distinction is relevant only when it
                # carries some evidence of its own.
                if not (cand.get("agreement") or 0) > 0:
                    continue
                seen.add(shown)
                entries.append(_display_entry(cand, origin, "variant"))
                if len(entries) >= limit:
                    break
            if len(entries) >= limit:
                break
        return {
            "state": "exact",
            "best": sanitize_text(exact_name),
            "candidates": entries,
            "explanation": (
                "Exact sha256 fingerprint match. Only the exact "
                "result and same-title variant/region distinctions "
                "with supporting evidence are shown; unrelated "
                "candidates are not displayed."),
            "what_separates": None,
            "source": "sha256 fingerprint of a registered reference",
        }

    # Non-exact: the catalogue ranking is the richer surface; the
    # byte matcher is used when it is the only ranked source.
    ranked = None
    origin = None
    if catalogue and catalogue.get("candidates"):
        ranked, origin = catalogue, "catalogue"
    elif byte_match and byte_match.get("candidates"):
        ranked, origin = byte_match, "byte_reference"
    state = status
    if state not in ("partial", "ambiguous", "unknown"):
        state = (ranked or {}).get("result_status") or {
            "provisional": "partial",
            "multiple_candidates": "ambiguous",
            "high_confidence": "partial",
        }.get((ranked or {}).get("state"), "unknown")

    if ranked is None or state == "unknown":
        reason = None
        for result in (catalogue, byte_match):
            if result and result.get("reason"):
                reason = result["reason"]
                break
        return {
            "state": "unknown",
            "best": None,
            "candidates": [],
            "explanation": (
                "No candidate identified. " + (reason or (
                    "The surviving header evidence does not separate "
                    "any candidate."))),
            "what_separates": None,
            "source": None,
        }

    cands = [c for c in ranked["candidates"]
             if (c.get("agreement") or 0) > 0]
    cands.sort(key=lambda c: (-(c["agreement"] or 0),
                              c.get("name") or ""))
    if state == "ambiguous":
        top_score = cands[0]["agreement"] if cands else 0.0
        competing = [c for c in cands
                     if top_score - (c["agreement"] or 0)
                     <= AMBIGUITY_WINDOW][:limit]
        dist = ((ranked.get("explanation") or {})
                .get("distinguishing") or {})
        return {
            "state": "ambiguous",
            "best": sanitize_text(ranked.get("best")),
            "candidates": [_display_entry(c, origin, "competing")
                           for c in competing],
            "explanation": (
                "Competing candidates are within %.2f of the top "
                "ranking score; the evidence does not separate them."
                % AMBIGUITY_WINDOW),
            "what_separates": dist.get("what_would_distinguish"),
            "source": ranked.get("source"),
        }
    # partial: ranked alternatives + evidence. When both ranked
    # sources exist, each surface section shows its own source's
    # entries (the list is origin-tagged); the primary source leads.
    entries = [_display_entry(c, origin, "ranked")
               for c in cands[:limit]]
    if byte_match is not None and origin != "byte_reference":
        extra = [c for c in byte_match.get("candidates", [])
                 if (c.get("agreement") or 0) > 0]
        extra.sort(key=lambda c: (-(c["agreement"] or 0),
                                  c.get("name") or ""))
        entries += [_display_entry(c, "byte_reference", "ranked")
                    for c in extra[:limit]]
    return {
        "state": "partial",
        "best": sanitize_text(ranked.get("best")),
        "candidates": entries,
        "explanation": (
            "Strong partial identification: ranked alternatives "
            "with the evidence used and missing for each. Scores "
            "are ranking/similarity scores, not probabilities."),
        "what_separates": None,
        "source": ranked.get("source"),
    }


def display_for_report(report):
    """candidate_display() built from a report dict's fields.

    Used by surfaces (report text, GUI) that hold only the report:
    the byte matcher result and the catalogue result are told apart
    by the catalogue's source tag.
    """
    match = report.get("identification_candidates")
    catalogue = report.get("catalogue_identification")
    byte_match = None
    if isinstance(match, dict) and \
            match.get("source") != "no-intro-catalogue":
        byte_match = match
    fingerprint = None
    ident = report.get("identification")
    if ident and ident.get("game"):
        fingerprint = {"game_title": ident["game"]}
    return candidate_display(
        summary=report.get("identification_summary"),
        fingerprint=fingerprint, byte_match=byte_match,
        catalogue=catalogue)
