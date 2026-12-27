"""SEG2102 experiments: MongoDB index/schema design, validation and RBAC.
Usage: MONGOD=/path/to/mongod python experiments.py   (needs pymongo; starts its own server)"""
import os, json, time, random, shutil, subprocess, statistics as st, datetime as dt, platform
import pymongo
from pymongo import MongoClient, ASCENDING as A, DESCENDING as D
from pymongo.errors import OperationFailure, WriteError

MONGOD = os.environ.get("MONGOD", "mongod"); PORT = 27099; PATH = "./dbdata"
SEED, SIZES, READS, TRIALS = 42, [10_000, 100_000, 500_000], 100, 5
STATUS = ["pending", "paid", "shipped", "delivered", "cancelled"]
BASE = dt.datetime(2025, 1, 1)
R = {}

def start(auth=False):
    os.makedirs(PATH, exist_ok=True)
    args = [MONGOD, "--dbpath", PATH, "--port", str(PORT), "--bind_ip", "127.0.0.1",
            "--wiredTigerCacheSizeGB", "1", "--quiet", "--logpath", "mongod.log"]
    p = subprocess.Popen(args + (["--auth"] if auth else []), stdout=subprocess.DEVNULL)
    MongoClient(port=PORT, serverSelectionTimeoutMS=60000).admin.command("ping")
    return p

def stop(p): p.terminate(); p.wait()

def orders(n, seed=SEED):
    r = random.Random(seed)
    for i in range(n):
        items = [{"sku": f"P{r.randrange(2000):04d}", "qty": r.randint(1, 5),
                  "price": round(r.uniform(2, 200), 2)} for _ in range(r.randint(1, 5))]
        yield {"_id": i, "customer_id": r.randrange(max(1, n // 20)), "status": r.choice(STATUS),
               "created": BASE + dt.timedelta(minutes=r.randrange(525600)), "items": items,
               "total": round(sum(x["qty"] * x["price"] for x in items), 2)}

def load(c, docs, batch=5000):
    buf = []
    for d in docs:
        buf.append(d)
        if len(buf) == batch: c.insert_many(buf); buf = []
    if buf: c.insert_many(buf)

INDEXES = {"none": [], "single": [[("customer_id", A)], [("status", A)], [("created", A)]],
           "compound": [[("customer_id", A), ("created", D)], [("status", A), ("created", D)]]}

def queries(n, r):
    day = BASE + dt.timedelta(days=r.randrange(358))
    return {"Q1": ({"customer_id": r.randrange(n // 20)}, [("created", D)], 10),
            "Q2": ({"status": r.choice(STATUS), "created": {"$gte": day, "$lt": day + dt.timedelta(days=7)}},
                   [("created", D)], 50)}

def pct(xs): xs = sorted(xs); return {"median": st.median(xs), "p95": xs[int(.95 * len(xs)) - 1]}

def timed(f):
    t = time.perf_counter(); f(); return (time.perf_counter() - t) * 1000

def exp_index(db):
    out = []
    for n in SIZES:
        c = db.orders; c.drop(); load(c, orders(n))
        for name, specs in INDEXES.items():
            c.drop_indexes()
            for s in specs: c.create_index(s)
            for q in ("Q1", "Q2"):
                r = random.Random(7); params = [queries(n, r)[q] for _ in range(READS)]
                run = lambda p: list(c.find(p[0]).sort(p[1]).limit(p[2]))
                for p in params[:10]: run(p)
                lat = [timed(lambda: run(p)) for p in params]
                ex = [c.find(p[0]).sort(p[1]).limit(p[2]).explain()["executionStats"] for p in params[:20]]
                stats = db.command("collStats", "orders")
                out.append(dict(n=n, index=name, q=q, **pct(lat),
                    docs_examined=st.mean(e["totalDocsExamined"] for e in ex),
                    index_mb=stats["totalIndexSize"] / 2**20))
            print(n, name, out[-2:], flush=True)
    return out

def exp_write(db):
    docs = list(orders(50_000)); res = {k: [] for k in INDEXES}
    r = random.Random(1)
    for t in range(TRIALS):
        for name in r.sample(list(INDEXES), 3):
            c = db.w; c.drop(); db.create_collection("w")
            for s in INDEXES[name]: c.create_index(s)
            ms = timed(lambda: load(c, (dict(d) for d in docs), 1000))
            res[name].append(len(docs) / ms * 1000)
    return {k: {"mean": st.mean(v), "sd": st.stdev(v)} for k, v in res.items()}

SCHEMA = {"bsonType": "object", "required": ["customer_id", "status", "created", "items", "total"],
  "properties": {"customer_id": {"bsonType": "int", "minimum": 0}, "status": {"enum": STATUS},
    "created": {"bsonType": "date"}, "total": {"bsonType": ["double", "int"], "minimum": 0},
    "items": {"bsonType": "array", "minItems": 1, "items": {"bsonType": "object",
      "required": ["sku", "qty", "price"], "properties": {"sku": {"bsonType": "string"},
      "qty": {"bsonType": "int", "minimum": 1}, "price": {"bsonType": ["double", "int"], "minimum": 0}}}}}}

def exp_valid(db):
    docs = list(orders(50_000)); res = {"off": [], "on": []}; r = random.Random(2)
    for t in range(TRIALS):
        for mode in r.sample(["off", "on"], 2):
            db.v.drop()
            db.create_collection("v", **({"validator": {"$jsonSchema": SCHEMA}} if mode == "on" else {}))
            ms = timed(lambda: load(db.v, (dict(d) for d in docs), 1000))
            res[mode].append(len(docs) / ms * 1000)
    good = docs[0]
    bad = {"missing field": {k: v for k, v in good.items() if k != "total"},
           "wrong type": {**good, "customer_id": "12"}, "unknown status": {**good, "status": "lost"},
           "negative total": {**good, "total": -5.0}, "empty item list": {**good, "items": []},
           "zero quantity": {**good, "items": [{"sku": "P1", "qty": 0, "price": 1.0}]},
           "wrong total (cross-field)": {**good, "total": good["total"] + 1000}}
    rej = {}
    for mode in ("off", "on"):
        db.v.drop()
        db.create_collection("v", **({"validator": {"$jsonSchema": SCHEMA}} if mode == "on" else {}))
        for i, (k, d) in enumerate(bad.items()):
            try: db.v.insert_one({**d, "_id": i}); ok = False
            except WriteError: ok = True
            rej.setdefault(k, {})[mode] = ok
    return {"throughput": {k: {"mean": st.mean(v), "sd": st.stdev(v)} for k, v in res.items()}, "rejected": rej}

def exp_schema(db):
    n = 100_000; db.emb.drop(); db.ref.drop(); db.items.drop()
    load(db.emb, orders(n))
    load(db.ref, ({k: v for k, v in d.items() if k != "items"} for d in orders(n)))
    load(db.items, ({"order_id": d["_id"], **i} for d in orders(n) for i in d["items"]))
    db.items.create_index("order_id")
    ids = random.Random(3).sample(range(n), 500)
    f = {"embedded": lambda i: db.emb.find_one({"_id": i}),
         "referenced": lambda i: list(db.ref.aggregate([{"$match": {"_id": i}}, {"$lookup": {
             "from": "items", "localField": "_id", "foreignField": "order_id", "as": "items"}}]))}
    out = {}
    for name, fn in f.items():
        for i in ids[:50]: fn(i)
        colls = ["emb"] if name == "embedded" else ["ref", "items"]
        s = [db.command("collStats", c) for c in colls]
        out[name] = dict(pct([timed(lambda: fn(i)) for i in ids]),
            data_mb=sum(x["size"] for x in s) / 2**20, index_mb=sum(x["totalIndexSize"] for x in s) / 2**20)
    return out

def read_bench(db):
    r = random.Random(9); ids = [r.randrange(100_000) for _ in range(2000)]
    for i in ids[:200]: db.emb.find_one({"_id": i})
    return pct([timed(lambda: db.emb.find_one({"_id": i})) for i in ids])

def exp_rbac():
    out = {"latency": {"off": [], "on": []}}
    p = start(); c = MongoClient(port=PORT)
    c.admin.command("createUser", "root", pwd="LabOnly-root1", roles=["root"])
    s = c.shop
    s.command("createRole", "orderClerk", roles=[], privileges=[
        {"resource": {"db": "shop", "collection": "emb"}, "actions": ["find", "insert", "update"]}])
    s.command("createRole", "analyst", roles=[], privileges=[
        {"resource": {"db": "shop", "collection": "emb"}, "actions": ["find"]}])
    for u, role in (("clerk", "orderClerk"), ("analyst", "analyst")):
        s.command("createUser", u, pwd="LabOnly-user1", roles=[role])
    c.close(); stop(p)
    for t in range(TRIALS):
        for mode in ("off", "on"):
            p = start(mode == "on")
            kw = dict(username="clerk", password="LabOnly-user1", authSource="shop") if mode == "on" else {}
            c = MongoClient(port=PORT, **kw)
            out["latency"][mode].append(read_bench(c.shop)["median"]); c.close(); stop(p)
    p = start(True); matrix = {}
    for u in ("anonymous", "analyst", "clerk"):
        kw = {} if u == "anonymous" else dict(username=u, password="LabOnly-user1", authSource="shop")
        c = MongoClient(port=PORT, **kw); db = c.shop
        ops = {"read orders": lambda: db.emb.find_one(), "insert order": lambda: db.emb.insert_one({"_id": "x" + u}),
               "update order": lambda: db.emb.update_one({"_id": 1}, {"$set": {"status": "paid"}}),
               "delete order": lambda: db.emb.delete_one({"_id": "x" + u}),
               "read other collection": lambda: db.items.find_one(), "drop collection": lambda: db.emb.drop()}
        for k, f in ops.items():
            try: f(); ok = "allow"
            except OperationFailure: ok = "deny"
            matrix.setdefault(k, {})[u] = ok
        c.close()
    stop(p); out["matrix"] = matrix
    out["latency"] = {k: {"mean": st.mean(v), "sd": st.stdev(v)} for k, v in out["latency"].items()}
    return out

if __name__ == "__main__":
    shutil.rmtree(PATH, ignore_errors=True)
    p = start(); c = MongoClient(port=PORT); db = c.shop
    R["env"] = {"mongodb": c.server_info()["version"], "pymongo": pymongo.version,
                "python": platform.python_version(), "cpus": os.cpu_count()}
    R["index"] = exp_index(db); R["write"] = exp_write(db); R["valid"] = exp_valid(db)
    R["schema"] = exp_schema(db); c.close(); stop(p)
    R["rbac"] = exp_rbac()
    json.dump(R, open("results.json", "w"), indent=1)
    print(json.dumps({k: v for k, v in R.items() if k != "index"}, indent=1))
