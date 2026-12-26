"""Rank observed labels for the planner. Similarity is never execution authority."""
from collections import Counter
from difflib import SequenceMatcher
import re
import unicodedata

from .registry import ToolError


def words(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c)))


def similarity(query, label):
    left, right = words(query), words(label)
    if not left or not right:
        return 0
    if left == right:
        return 1
    a, b = "".join(left), "".join(right)
    if len(a) < 3 or (re.findall(r"\d+", a) and re.findall(r"\d+", a) != re.findall(r"\d+", b)):
        return 0
    if set(left).symmetric_difference(right) & {
        "not","never","no","uninstall","disable","remove","cancel","delete","discard",
        "send","submit","pay","purchase","buy","reset","erase","password","signout","logout",
    }:
        return 0
    if sorted(left) == sorted(right):
        return .98
    if set(left) <= set(right):
        return .86 + .12 * len(a)/len(b)
    ratio = SequenceMatcher(None,a,b,autojunk=False).ratio()
    if len(a) >= 4 and len(right)>1:
        # Match a typo in the meaningful part of a title with a product suffix.
        ratio = max(ratio, .93 * max(SequenceMatcher(None,a,part).ratio() for part in right))
    return ratio


def ranked(query, names, *, strict=False, limit=5):
    """Exclude indistinguishable duplicates and preserve file extensions."""
    suffix = re.search(r"\.[a-z0-9]{1,8}$", query.casefold())
    scores = []
    for name,count in Counter(iter(names)).items():
        if count != 1 or not name.strip() or len(name)>180 or any(ord(c)<32 for c in name):
            continue
        if suffix and not name.casefold().endswith(suffix[0]):
            continue
        score = similarity(query,name)
        if score >= (.83 if strict else .68):
            scores.append((score,name))
    scores.sort(key=lambda item:(-item[0],len(item[1]),item[1]))
    if strict and len(scores)>1 and scores[0][0]-scores[1][0]<.08:
        return []
    return [name for _,name in scores[:1 if strict else limit]]


class TargetChoices(ToolError):
    """Only a live, pre-action lookup can propose a replacement target."""
    def __init__(self, scope, choices):
        self.scope = scope
        self.choices = choices
        super().__init__(f"Verify the closest {scope} before continuing.", "match")
