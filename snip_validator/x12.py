"""Minimal, dependency-free X12 5010 tokenizer and envelope/loop model.

The parser is deliberately tolerant: it never raises on bad structure. Instead it
records structural problems as `ParseProblem`s so that SNIP Level 1 can report
them, and later levels can still run on whatever could be recovered.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Delimiters:
    element: str = "*"
    component: str = ":"
    repetition: str = "^"
    segment: str = "~"


@dataclass
class Segment:
    id: str
    elements: list[str]          # elements[0] is the segment id, so el(1) == elements[1]
    position: int                # 1-based ordinal within the whole file
    raw: str
    delims: Delimiters
    st_position: int = 0         # 1-based ordinal within its ST/SE (0 if outside)

    def el(self, n: int) -> str:
        return self.elements[n] if n < len(self.elements) else ""

    def comp(self, n: int, k: int) -> str:
        parts = self.el(n).split(self.delims.component)
        return parts[k - 1] if k - 1 < len(parts) else ""

    def comps(self, n: int) -> list[str]:
        v = self.el(n)
        return v.split(self.delims.component) if v else []

    @property
    def element_count(self) -> int:
        return len(self.elements) - 1

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<{self.raw}>"


@dataclass
class ParseProblem:
    code: str
    message: str
    segment: Optional[Segment] = None


@dataclass
class ServiceLine:
    lx: Segment
    segments: list[Segment] = field(default_factory=list)  # includes LX

    def first(self, seg_id: str, q1: Optional[str] = None) -> Optional[Segment]:
        for s in self.segments:
            if s.id == seg_id and (q1 is None or s.el(1) == q1):
                return s
        return None

    def all(self, seg_id: str, q1: Optional[str] = None) -> list[Segment]:
        return [s for s in self.segments if s.id == seg_id and (q1 is None or s.el(1) == q1)]


@dataclass
class Claim:
    clm: Segment
    segments: list[Segment] = field(default_factory=list)  # 2300-2330 segments incl. CLM
    lines: list[ServiceLine] = field(default_factory=list)
    hl: Optional["HLNode"] = None   # the HL (22 or 23) the claim hangs under

    @property
    def id(self) -> str:
        return self.clm.el(1)

    def first(self, seg_id: str, q1: Optional[str] = None) -> Optional[Segment]:
        for s in self.segments:
            if s.id == seg_id and (q1 is None or s.el(1) == q1):
                return s
        return None

    def all(self, seg_id: str, q1: Optional[str] = None) -> list[Segment]:
        return [s for s in self.segments if s.id == seg_id and (q1 is None or s.el(1) == q1)]

    def claim_level_segments(self) -> list[Segment]:
        """2300 + 2310x only (stops at the first 2320 SBR)."""
        out = []
        for s in self.segments:
            if s.id == "SBR":
                break
            out.append(s)
        return out

    def other_payer_loops(self) -> list[list[Segment]]:
        """Split 2320/2330 loops, each starting at an SBR."""
        loops: list[list[Segment]] = []
        for s in self.segments:
            if s.id == "SBR":
                loops.append([s])
            elif loops:
                loops[-1].append(s)
        return loops


@dataclass
class HLNode:
    hl: Segment
    segments: list[Segment] = field(default_factory=list)  # HL + segments before first child HL/CLM
    claims: list[Claim] = field(default_factory=list)
    parent: Optional["HLNode"] = None
    children: list["HLNode"] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.hl.el(1)

    @property
    def level_code(self) -> str:
        return self.hl.el(3)

    def first(self, seg_id: str, q1: Optional[str] = None) -> Optional[Segment]:
        for s in self.segments:
            if s.id == seg_id and (q1 is None or s.el(1) == q1):
                return s
        return None

    def ancestor(self, level_code: str) -> Optional["HLNode"]:
        n: Optional[HLNode] = self
        while n is not None:
            if n.level_code == level_code:
                return n
            n = n.parent
        return None


@dataclass
class Transaction:
    st: Segment
    se: Optional[Segment]
    segments: list[Segment]                  # ST..SE inclusive
    header: list[Segment] = field(default_factory=list)   # BHT, 1000A, 1000B
    hl_nodes: list[HLNode] = field(default_factory=list)
    claims: list[Claim] = field(default_factory=list)

    @property
    def control_number(self) -> str:
        return self.st.el(2)


@dataclass
class FunctionalGroup:
    gs: Segment
    ge: Optional[Segment]
    transactions: list[Transaction] = field(default_factory=list)


@dataclass
class Interchange:
    isa: Segment
    iea: Optional[Segment]
    isa_raw: str
    delims: Delimiters
    groups: list[FunctionalGroup] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    problems: list[ParseProblem] = field(default_factory=list)


class X12ParseError(Exception):
    """Raised only when the file cannot be tokenized at all (no usable ISA)."""


def detect_delimiters(raw: str) -> Delimiters:
    if not raw.startswith("ISA") or len(raw) < 106:
        raise X12ParseError("File does not start with a 106-character ISA segment")
    d = Delimiters(element=raw[3], component=raw[104], segment=raw[105])
    isa_elements = raw[:105].split(d.element)
    if len(isa_elements) > 11 and isa_elements[12] >= "00501":
        d.repetition = isa_elements[11]
    return d


def tokenize(raw: str) -> tuple[Delimiters, list[Segment], str]:
    raw = raw.lstrip("﻿")
    raw_stripped = raw.lstrip()
    d = detect_delimiters(raw_stripped)
    isa_raw = raw_stripped[:106]
    segments: list[Segment] = []
    pos = 0
    for chunk in raw_stripped.split(d.segment):
        text = chunk.strip("\r\n")
        if not text.strip():
            continue
        pos += 1
        elements = text.split(d.element)
        segments.append(Segment(id=elements[0], elements=elements, position=pos, raw=text, delims=d))
    return d, segments, isa_raw


def parse(raw: str) -> Interchange:
    d, segs, isa_raw = tokenize(raw)
    ic = Interchange(isa=segs[0], iea=None, isa_raw=isa_raw, delims=d, segments=segs)
    group: Optional[FunctionalGroup] = None
    txn_segs: Optional[list[Segment]] = None

    for seg in segs[1:]:
        if seg.id == "GS":
            if group is not None and group.ge is None:
                ic.problems.append(ParseProblem("GE_MISSING", "GS opened before previous group was closed by GE", seg))
            group = FunctionalGroup(gs=seg, ge=None)
            ic.groups.append(group)
        elif seg.id == "ST":
            if txn_segs is not None:
                ic.problems.append(ParseProblem("SE_MISSING", "ST opened before previous transaction was closed by SE", seg))
                _close_txn(group, txn_segs, None)
            if group is None:
                ic.problems.append(ParseProblem("GS_MISSING", "ST found outside a functional group", seg))
                group = FunctionalGroup(gs=seg, ge=None)
                ic.groups.append(group)
            txn_segs = [seg]
            seg.st_position = 1
        elif seg.id == "SE":
            if txn_segs is None:
                ic.problems.append(ParseProblem("ST_MISSING", "SE found without a matching ST", seg))
                continue
            seg.st_position = len(txn_segs) + 1
            txn_segs.append(seg)
            _close_txn(group, txn_segs, seg)
            txn_segs = None
        elif seg.id == "GE":
            if txn_segs is not None:
                ic.problems.append(ParseProblem("SE_MISSING", "GE found while a transaction was still open", seg))
                _close_txn(group, txn_segs, None)
                txn_segs = None
            if group is None:
                ic.problems.append(ParseProblem("GS_MISSING", "GE found without a matching GS", seg))
                continue
            group.ge = seg
            group = None
        elif seg.id == "IEA":
            if txn_segs is not None:
                ic.problems.append(ParseProblem("SE_MISSING", "IEA found while a transaction was still open", seg))
                _close_txn(group, txn_segs, None)
                txn_segs = None
            if group is not None and group.ge is None:
                ic.problems.append(ParseProblem("GE_MISSING", "IEA found while a functional group was still open", seg))
            ic.iea = seg
        elif seg.id == "ISA":
            ic.problems.append(ParseProblem("MULTI_ISA", "Multiple interchanges in one file are not supported; extra ISA ignored", seg))
        else:
            if txn_segs is None:
                ic.problems.append(ParseProblem("OUTSIDE_TXN", f"Segment {seg.id} is outside any ST/SE envelope", seg))
                continue
            seg.st_position = len(txn_segs) + 1
            txn_segs.append(seg)

    if txn_segs is not None:
        ic.problems.append(ParseProblem("SE_MISSING", "File ended while a transaction was still open", txn_segs[-1]))
        _close_txn(group, txn_segs, None)
    if group is not None and group.ge is None and not any(p.code == "GE_MISSING" for p in ic.problems):
        ic.problems.append(ParseProblem("GE_MISSING", "File ended while a functional group was still open", None))
    if ic.iea is None:
        ic.problems.append(ParseProblem("IEA_MISSING", "Interchange trailer IEA is missing", None))
    return ic


def _close_txn(group: Optional[FunctionalGroup], segs: list[Segment], se: Optional[Segment]) -> None:
    txn = Transaction(st=segs[0], se=se, segments=segs)
    _build_837_structure(txn)
    if group is not None:
        group.transactions.append(txn)


def _build_837_structure(txn: Transaction) -> None:
    """Assign segments to header / HL nodes / claims / service lines.

    This is a pragmatic positional walker for 837P: HL starts a hierarchical
    node, CLM starts a claim under the current HL, LX starts a service line under
    the current claim. It is not a full schema-driven loop parser, but it is
    sufficient for the SNIP checks implemented here.
    """
    by_id: dict[str, HLNode] = {}
    node: Optional[HLNode] = None
    claim: Optional[Claim] = None
    line: Optional[ServiceLine] = None
    body = txn.segments[1:-1] if txn.se is not None else txn.segments[1:]

    for seg in body:
        if seg.id == "HL":
            node = HLNode(hl=seg, segments=[seg])
            parent_id = seg.el(2)
            if parent_id and parent_id in by_id:
                node.parent = by_id[parent_id]
                node.parent.children.append(node)
            by_id[seg.el(1)] = node
            txn.hl_nodes.append(node)
            claim, line = None, None
        elif seg.id == "CLM" and node is not None:
            claim = Claim(clm=seg, segments=[seg], hl=node)
            node.claims.append(claim)
            txn.claims.append(claim)
            line = None
        elif seg.id == "LX" and claim is not None:
            line = ServiceLine(lx=seg, segments=[seg])
            claim.lines.append(line)
        elif line is not None:
            line.segments.append(seg)
        elif claim is not None:
            claim.segments.append(seg)
        elif node is not None:
            node.segments.append(seg)
        else:
            txn.header.append(seg)
