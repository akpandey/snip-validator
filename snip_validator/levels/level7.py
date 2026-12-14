"""SNIP Level 7: trading-partner (payer) specific rules, driven by JSON config.

Rules are keyed by payer ID (2010BB NM109). A "*" entry applies to every payer.
Supported rule types (see config/partner_rules.example.json):

  element_pattern     segment[/qualifier] element must match a regex
  allowed_values      segment[/qualifier] element must be in a list
  required_segment    claim must carry segment[/qualifier] (optionally only when
                      a procedure matches `when_procedure`, or POS in `when_pos`)
  max_claim_charge    CLM02 may not exceed `amount`
  max_lines           claim may not exceed `value` service lines
  disallowed_procedures  SV101-2 may not be any of `codes`
  receiver_id         1000B NM109 must equal `value`

Optional on any rule: "severity" ("error"|"warning"), "scope" ("claim" default,
"other_payer" for 2320/2330 COB loops, or "all").
"""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from ..model import Issue, make_issue
from ..x12 import Claim, Interchange, Segment, Transaction

L = 7
STC = {"stc_category": "A3", "stc_status": "21"}


def load_partner_config(path: str | Path | None) -> dict:
    if not path:
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def claim_scope(c: Claim, scope: str = "claim") -> list[Segment]:
    """Segments a rule looks at. 'claim' (default) = HL chain + 2300/2310 + 2400 loops;
    'other_payer' = 2320/2330 only; 'all' = both."""
    if scope == "other_payer":
        return [s for loop in c.other_payer_loops() for s in loop]
    segs: list[Segment] = []
    n = c.hl
    chain = []
    while n is not None:
        chain.append(n)
        n = n.parent
    for node in reversed(chain):
        segs.extend(node.segments)
    segs.extend(c.segments if scope == "all" else c.claim_level_segments())
    for l in c.lines:
        segs.extend(l.segments)
    return segs


def payer_id(c: Claim) -> str:
    sub = c.hl.ancestor("22") if c.hl else None
    pr = sub.first("NM1", "PR") if sub else None
    return pr.el(9) if pr is not None else ""


def check(ic: Interchange, ctx) -> list[Issue]:
    cfg = ctx.partner_config or {}
    partners = cfg.get("partners", {})
    if not partners:
        return []
    out: list[Issue] = []
    for g in ic.groups:
        for t in g.transactions:
            for c in t.claims:
                pid = payer_id(c)
                for key in ("*", pid):
                    p = partners.get(key)
                    if not p:
                        continue
                    for rule in p.get("rules", []):
                        out.extend(_apply(rule, c, t, key, p.get("name", key)))
    return out


def _match(seg: Segment, rule: dict) -> bool:
    if seg.id != rule["segment"]:
        return False
    q = rule.get("qualifier")
    return q is None or seg.el(1) == q


def _value(seg: Segment, rule: dict) -> str:
    comp = rule.get("component")
    return seg.comp(rule["element"], comp) if comp else seg.el(rule["element"])


def _i(rule, msg, seg, t, c, partner, **kw):
    for k, v in STC.items():
        kw.setdefault(k, v)
    return make_issue(L, f"L7.{rule.get('id', rule['type'])}", f"[{partner}] {rule.get('message') or msg}", seg,
                      claim_id=c.id, transaction=t.control_number, severity=rule.get("severity", "error"),
                      rule_source="partner-config", **kw)


def _apply(rule: dict, c: Claim, t: Transaction, key: str, partner: str) -> list[Issue]:
    typ = rule["type"]
    out = []
    scope = claim_scope(c, rule.get("scope", "claim"))
    if typ in ("element_pattern", "allowed_values"):
        for s in (s for s in scope if _match(s, rule)):
            v = _value(s, rule)
            if typ == "element_pattern":
                if v and not re.fullmatch(rule["pattern"], v) or (not v and rule.get("required")):
                    out.append(_i(rule, f"{s.id}{rule['element']:02d} '{v}' does not match {rule['pattern']}",
                                  s, t, c, partner, element=rule["element"]))
            elif v not in rule["values"]:
                out.append(_i(rule, f"{s.id}{rule['element']:02d} '{v}' not in {rule['values']}",
                              s, t, c, partner, element=rule["element"]))
    elif typ == "required_segment":
        procs = [l.first("SV1").comp(1, 2) for l in c.lines if l.first("SV1")]
        applies = True
        if "when_procedure" in rule:
            applies = any(re.fullmatch(rule["when_procedure"], p) for p in procs)
        if "when_pos" in rule:
            applies = applies and c.clm.comp(5, 1) in rule["when_pos"]
        if applies and not any(_match(s, rule) for s in scope):
            q = f"*{rule['qualifier']}" if rule.get("qualifier") else ""
            out.append(_i(rule, f"Segment {rule['segment']}{q} is required by this payer", c.clm, t, c, partner))
    elif typ == "max_claim_charge":
        if Decimal(c.clm.el(2) or "0") > Decimal(str(rule["amount"])):
            out.append(_i(rule, f"Claim charge {c.clm.el(2)} exceeds payer maximum {rule['amount']}",
                          c.clm, t, c, partner, element=2))
    elif typ == "max_lines":
        if len(c.lines) > int(rule["value"]):
            out.append(_i(rule, f"Claim has {len(c.lines)} lines; payer maximum is {rule['value']}",
                          c.clm, t, c, partner))
    elif typ == "disallowed_procedures":
        for l in c.lines:
            sv1 = l.first("SV1")
            if sv1 is not None and sv1.comp(1, 2) in rule["codes"]:
                out.append(_i(rule, f"Procedure {sv1.comp(1, 2)} is not accepted by this payer",
                              sv1, t, c, partner, element=1, component=2))
    elif typ == "receiver_id":
        nm1 = next((s for s in t.header if s.id == "NM1" and s.el(1) == "40"), None)
        if nm1 is not None and nm1.el(9) != rule["value"]:
            out.append(_i(rule, f"Receiver ID '{nm1.el(9)}' must be '{rule['value']}'", nm1, t, c, partner, element=9))
    else:
        raise ValueError(f"Unknown partner rule type: {typ}")
    return out
