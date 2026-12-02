from difflib import SequenceMatcher
import re

def tokenize_with_spans(text):
    result =[]
    for match in re.finditer(r"\S+", text):
        result.append({
            "text":match.group(),
            "start": match.start(),
            "end":match.end()
        })
    return result

def diff_words(old_text: str, new_text: str) -> list[dict]:
    return [
        {k: v for k, v in item.items() if k not in ("old_anchor", "new_anchor")}
        for item in diff_words_with_anchors(old_text, new_text)
    ]


def diff_words_with_anchors(old_text: str, new_text: str) -> list[dict]:
    old_tokens = tokenize_with_spans(old_text)
    new_tokens = tokenize_with_spans(new_text)
    old = [token["text"] for token in old_tokens]
    new = [token["text"] for token in new_tokens]
    changes = []
    if old == new:
        return changes
    matcher = SequenceMatcher(
        a=old,
        b=new,
        autojunk=False,
    )

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        old_span = None
        new_span = None
        old_anchor = None
        new_anchor = None
        if i1 < i2:
            old_span = {
                "start": old_tokens[i1]["start"],
                "end": old_tokens[i2 - 1]["end"],
            }
        else:
            # Zero-length opposite-side insertion anchor in old_text.
            if i1 < len(old_tokens):
                old_anchor = old_tokens[i1]["start"]
            elif i1 > 0:
                old_anchor = old_tokens[i1 - 1]["end"]
            else:
                old_anchor = 0
        if j1 < j2:
            new_span = {
                "start": new_tokens[j1]["start"],
                "end": new_tokens[j2 - 1]["end"],
            }
        else:
            # Zero-length opposite-side deletion anchor in new_text.
            if j1 < len(new_tokens):
                new_anchor = new_tokens[j1]["start"]
            elif j1 > 0:
                new_anchor = new_tokens[j1 - 1]["end"]
            else:
                new_anchor = 0
        old_fragment = ""
        new_fragment = ""
        if old_span is not None:
            old_fragment = old_text[old_span["start"]:old_span["end"]]
        if new_span is not None:
            new_fragment = new_text[new_span["start"]:new_span["end"]]
        changes.append({
            "type": tag,
            "old_text": old_fragment,
            "new_text": new_fragment,
            "old_span": old_span,
            "new_span": new_span,
            "old_anchor": old_anchor,
            "new_anchor": new_anchor,
        })
    return changes