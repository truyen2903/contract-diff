import re, json, html, sys, glob
tot=0; bad=[]
for path in sorted(glob.glob("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/*/result.json")):
    d=path.rsplit("/",1)[0]; name=d.split("/")[-1]
    r=json.load(open(path)); H=open(d+"/report.html",encoding="utf8").read()
    arts=re.findall(r"<article>(.*?)</article>",H,flags=re.S)
    rows=[a for a in r["alignments"] if a["category"]!="UNCHANGED" or a.get("change_types") or a["needs_review"] or a.get("table_diffs")]
    if len(arts)!=len(rows): bad.append((name,"count",len(arts),len(rows))); continue
    on={n["node_id"]:n for n in r["old_document"]["nodes"]}; nn={n["node_id"]:n for n in r["new_document"]["nodes"]}
    for art,row in zip(arts,rows):
        pres=re.findall(r"<pre>(.*?)</pre>",art,flags=re.S)
        if len(pres)!=2: bad.append((name,"pre",len(pres))); continue
        for side,pre,nodes in (("old",pres[0],on),("new",pres[1],nn)):
            nid=row[side+"_node_id"]
            if not nid: continue
            n=nodes[nid]
            marks=[html.unescape(m) for m in re.findall(r"<mark class=\"diff-mark (?:deleted|inserted|modified|format)\"[^>]*>(.*?)</mark>",pre,flags=re.S)]
            exp=[]
            for w in row["word_changes"]:
                sp=w.get(side+"_span")
                if sp: exp.append(n["own_text"][sp["start"]:sp["end"]])
            tot+=1
            # plain text equality
            plain=html.unescape(re.sub(r"<[^>]+>","",pre.replace("┆","")))
            if plain!=n["own_text"]: bad.append((name,side,"TEXT_MISMATCH",plain[:60],n["own_text"][:60]))
            if marks!=exp: bad.append((name,side,"MARKS",marks[:4],exp[:4]))
print("checked",tot,"bad",len(bad))
for b in bad[:12]: print(str(b)[:300])
