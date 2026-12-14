"""Selection sees just the query and shuffled catalog. No task IDs or labels."""
import json
import math
import re
from collections import Counter

STOP = set("a an and are as at be by can could do for from get how i in is it me my of on or please that the their this to use what which with would you your using function tool given specific specified".split())


def words(text):
    split = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return {w.removesuffix("s") for w in re.findall("[a-z]{3,}", split.lower()) if w not in STOP}


def features(tool):
    props = tool["parameters"].get("properties", {})
    return (words(tool["name"]), words(tool["description"]), words(" ".join(props)),
            words(" ".join(str(v.get("description", "")) for v in props.values())))


def rank(query, tools):
    terms = words(query)
    docs = [features(t) for t in tools]
    df = Counter(term for doc in docs for term in set.union(*doc))
    weights = {w: 1 + math.log((len(tools)+1)/(df[w]+1)) for w in terms}
    scores = {}
    for t, doc in zip(tools, docs):
        score = sum(scale * sum(weights[w] for w in sorted(part & terms)) /
                    math.sqrt(4+len(part)) for part, scale in zip(doc,(3,2,1,.5)))
        if re.search(r"(?<![\w.])"+re.escape(t["name"])+r"(?!\w)",query,re.I):
            score += 10
        scores[t["name"]] = round(score,6)
    return sorted(scores.items(),key=lambda x:-x[1])


def route(ranked):
    if len(ranked) <= 5:
        return "direct", "small catalog"
    if len(ranked) >= 16:
        return "selector", "large catalog"
    first, second = ranked[0][1],ranked[1][1]
    if first > 0 and second >= .55 * first:
        return "selector", "competing lexical matches"
    return "direct", "no strong competition"


def messages(query, tools, selecting=False):
    instruction = 'Return JSON {"calls":[{"tool":"exact tool name","args":{}}]}. Produce all requested calls.'
    if selecting:
        instruction = ('Choose the minimum set of tools needed for ALL parts of the user request. '
                       'Check each intent against names, descriptions and required fields. '
                       'Ignore related but unrequested operations. A tool may be used repeatedly. '
                       'Return JSON {"tools":["exact name"]} with each selected name once, no arguments.')
    data = json.dumps(dict(query=query,available_tools=tools),ensure_ascii=False,separators=(",",":"))
    return [{"role":"system","content":instruction},{"role":"user","content":data}]


def shortlist(tools, ranked, prediction):
    pool = {name for name,_ in ranked[:12]}
    names = prediction.get("tools")
    valid = isinstance(names,list) and 0 < len(names) <= 12 and all(
        isinstance(n,str) and n in pool for n in names)
    keep = set(names) if valid else set()
    # Keep two lexical candidates as a recall safeguard. An invalid ballot falls back to full Direct.
    keep.update(n for n,_ in ranked[:2])
    chosen = [t for t in tools if t["name"] in keep] if valid else tools
    return chosen,valid
