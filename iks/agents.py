from iks.corpus import matched_concepts, tokenize
from iks.models import CheckedFinding, Comparison, Extraction, Finding, Verification


def has_quote(quote: str, text: str) -> bool:
    return len(quote.strip()) >= 3 and " ".join(quote.split()) in " ".join(text.split())


def extract(claim, sources, model=None):
    if model:
        result = model.ask("extraction agent", "Identify the language, write a short English summary, and list the subjects, "
                           "uses and explicit technical limitations. Produce at most five short search terms suitable for finding "
                           "traditional equivalents, including English translations or well-known aliases if relevant. "
                           "Preserve uncertainty. Do not invent a claim element.", {"claim": claim}, Extraction, 700)
        return Extraction(language=result.language[:40], english_summary=result.english_summary[:600],
                          **{field: [item[:120] for item in getattr(result, field)[:7]]
                             for field in ("subjects", "uses", "limitations", "search_terms")})
    subjects, uses = [], []
    for source in sources:
        matches = dict(matched_concepts(claim, source))
        groups = [group[0] for group in source.concepts if group]
        if groups and groups[0] in matches:
            subjects.append(groups[0])
            uses.extend(name for name in groups[1:] if name in matches)
    language = "Devanagari script" if any("\u0900" <= c <= "\u097f" for c in claim) else (
        "Tamil" if any("\u0b80" <= c <= "\u0bff" for c in claim) else "Script not classified")
    return Extraction(language=language, english_summary="", subjects=list(dict.fromkeys(subjects)),
                      uses=list(dict.fromkeys(uses)), limitations=[], search_terms=list(dict.fromkeys(subjects + uses)))


def compare(claim, candidates, model=None, *, baseline=False):
    if not candidates:
        return []
    if model:
        role = "single-pass RAG baseline" if baseline else "comparison agent"
        result = model.ask(role, "Compare this claim with each supplied source. Return at most one finding per source and "
                           "omit candidates sharing only a material or topic without a substantive match in use or method. "
                           "Cite the source ID and exact, contiguous quotes from the original claim and supplied passage, each within 45 words. "
                           "Use 'partial' if a limitation is absent, or if the source is a retrospective summary or contribution. "
                           "Explain the shared claim elements and list missing elements. A historical practice or later summary "
                           "does not establish legal novelty. Use concise English even when the quoted text is multilingual.",
                           {"claim": claim, "sources": [{"id": item.source.id, "passage": item.source.passage,
                            "passage_type": item.source.passage_type, "chronology": item.chronology} for item in candidates]},
                           Comparison, 1500)
        return result.findings[:4]

    findings = []
    for item in candidates:
        source = item.source
        matches = matched_concepts(claim, source)
        if not source.concepts or not source.concepts[0] or len(matches) < (1 if baseline else 2):
            continue
        if matches[0][0] != source.concepts[0][0]:
            continue
        positions = [(claim.find(span), claim.find(span) + len(span)) for _, span in matches]
        quote = claim if len(claim.split()) <= 45 else claim[min(start for start, _ in positions):max(end for _, end in positions)]
        missing = []
        if source.id == "TK-NEEM" and "surfactant" in tokenize(claim):
            missing = ["The specified extraction solvent and emulsifying surfactant require separate evidence."]
        if source.id == "TK-BASMATI" and "starch" in tokenize(claim):
            missing = ["The numerical grain, chemical, and index ranges are not established by the APEDA description."]
        findings.append(Finding(source_id=source.id, claim_quote=quote, source_quote=source.passage,
                                explanation="Shared concepts: " + ", ".join(label for label, _ in matches) + ".",
                                missing_elements=missing, strength="partial"))
    return findings


def verify(claim, candidates, findings, model=None):
    sources = {item.source.id: item.source for item in candidates}
    checks, valid = [], []
    seen = set()
    for finding in findings:
        source = sources.get(finding.source_id)
        if source and finding.source_id not in seen and has_quote(finding.claim_quote, claim) and has_quote(finding.source_quote, source.passage):
            if source.passage_type != "excerpt" and finding.strength == "strong":
                finding = finding.model_copy(update={"strength": "partial"})
            valid.append(finding)
            seen.add(finding.source_id)
        else:
            checks.append(CheckedFinding(finding=finding, accepted=False,
                                         reason="Source ID, duplicate citation, or exact text check failed."))

    judgments = {}
    if model and valid:
        result = model.ask("verification agent", "Independently check each proposed finding against the original claim "
                           "and linked corpus passage. Accept only if the cited text supports a substantive overlap and the explanation "
                           "does not overstate the overlap or omit a material gap. Treat retrospective summaries as contextual evidence. "
                           "Return a supported boolean and short reason for each supplied source ID.", {
                               "claim": claim, "items": [{"finding": item.model_dump(),
                               "passage": sources[item.source_id].passage,
                               "passage_type": sources[item.source_id].passage_type} for item in valid],
                           }, Verification, 950)
        judgments = {item.source_id: item for item in result.checks}

    for item in valid:
        if model:
            judgment = judgments.get(item.source_id)
            accepted = bool(judgment and judgment.supported)
            reason = judgment.reason if judgment else "The verifier omitted this finding."
        else:
            accepted = len(matched_concepts(item.claim_quote, sources[item.source_id])) >= 2
            reason = "Claim and source spans checked against the stored passages." if accepted else "Insufficient shared concepts."
        checks.append(CheckedFinding(finding=item, accepted=accepted, reason=reason))
    return checks
