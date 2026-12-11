import sys, glob, time, json
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from fastapi.testclient import TestClient
from app.main import app
def main():
    c = TestClient(app)
    print([r.path for r in app.routes if hasattr(r,'path')][:20])
    res = {}
    for d in sorted([x for x in glob.glob("/tmp/claude-1000/s/042016737737/scratchpad/p2/pairs/*/") if __import__("os").path.exists(x+"old.pdf")]):
        name = d.rstrip("/").split("/")[-1]
        t = time.time()
        with open(d+"old.pdf","rb") as a, open(d+"new.pdf","rb") as b:
            r = c.post("/api/v1/comparisons/structured/pdf", files={"old_file": ("old.pdf", a, "application/pdf"), "new_file": ("new.pdf", b, "application/pdf")})
        r2 = None
        with open(d+"old.pdf","rb") as a, open(d+"new.pdf","rb") as b:
            r2 = c.post("/api/v1/comparisons/pdf", files={"old_file": ("old.pdf", a, "application/pdf"), "new_file": ("new.pdf", b, "application/pdf")})
        print(f"{name:26s} structured={r.status_code} text={r2.status_code} {round(time.time()-t,1)}s")
        if r.status_code==200:
            j=r.json(); local=json.load(open(d+"result.json"))
            same = [ (a["category"],a["review_priority"]) for a in j["alignments"]]==[(a["category"],a["review_priority"]) for a in local["alignments"]]
            if not same: print("   API result differs from direct job result!")
        else: print("  ", r.text[:300])

if __name__ == '__main__':
    main()
