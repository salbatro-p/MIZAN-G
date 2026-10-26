"""Bounded lexical fallback; does not pretend to infer Python's full call graph."""
import re


def locate(files: dict[str, str], issue: str, context_limit: int = 65000) -> tuple[list[dict], dict[str, str]]:
    terms = {word.lower() for word in re.findall(r"[A-Za-z_][A-Za-z_0-9]{2,}", issue)}
    terms -= {"the", "and", "for", "must", "should", "only", "from", "with", "when", "that"}
    ranking = []
    for name, text in files.items():
        score = sum(5 * (term in name.lower()) + min(3, text.lower().count(term)) for term in terms)
        ranking.append({"path": name, "score": score, "method": "bounded_lexical_search"})
    ranking.sort(key=lambda item: (-item["score"], item["path"]))
    selected, size = {}, 0
    for item in ranking:
        name = item["path"]
        length = len(files[name].encode()) + len(name.encode())
        if size + length <= context_limit:
            selected[name] = files[name]
            size += length
    if not selected:
        raise ValueError("No complete source file fits the inference context budget")
    return ranking[:20], selected
