#!/usr/bin/env python3
"""RLT-GDB-001C runner: SQLSpec's verified evaluator against PostgreSQL 18. Standard library only; no AI model.

usage: run.py --home TOOLCHAIN_HOME --gendb BIN --python PY312 --pg PG_BIN_DIR --out NEW_DIR [--jobs 2] [--only ID,ID]
Exit: 0 every registered prediction met, 1 a FAIL or TIMEOUT, 3 something was BLOCKED.
"""
import argparse, collections, concurrent.futures, decimal, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
REG = json.loads((HERE / "controls.json").read_text())
SEP, END, NULL = "\x1f", "\x1e", "\x02NULL"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def git(*a):
    return subprocess.run(["git", "-C", str(REPO), *a], check=True, capture_output=True, text=True).stdout


# ------------------------------------------------------------------ outcomes

def cell(v):
    """A comparable value: numbers by value, everything else as itself."""
    if v is None or isinstance(v, bool):
        return v
    try:
        return decimal.Decimal(str(v))
    except decimal.InvalidOperation:
        return v


def key(outcome, ordered):
    """A hashable outcome: the SQLSTATE, or the rows as a bag (a sequence when ordered)."""
    if "sqlstate" in outcome:
        return ("error", outcome["sqlstate"])
    if "rows" not in outcome:
        return ("other", json.dumps(outcome, sort_keys=True))
    rows = [tuple(map(cell, r)) for r in outcome["rows"]]
    return ("rows", tuple(rows) if ordered else frozenset(collections.Counter(rows).items()))


def shown(outcome, ordered):
    """The rows as printed text, to compare display scales."""
    rows = [tuple("" if v is None else str(v) for v in r) for r in outcome.get("rows", [])]
    return rows if ordered else sorted(rows)


def classify(basis, intended, spec, postgres, ordered=False):
    """The registered rule. `spec`: SQLSpec outcomes (one per row order); `postgres`: every PostgreSQL outcome."""
    if spec[0].get("refused"):
        return "RESTRICTION"
    if any(s.get("capacity") for s in spec):
        return "CAPACITY"
    s = {key(x, ordered) for x in spec}
    p = {key(x, ordered) for x in postgres}
    want = key(intended, ordered) if intended else None
    if s == p and len(p) == 1:
        return "SHARED_DEVIATION" if basis == "DEFINED" and want and s != {want} else "CORRESPONDS"
    if s <= p:
        return "PLAN_DEPENDENT"
    if basis != "DEFINED":
        return "UNSPECIFIED_DIVERGENCE"
    return "POSTGRES_DEVIATION" if want and s == {want} else "SPEC_DEFECT_CANDIDATE"


# ------------------------------------------------------------------ PostgreSQL

class Postgres:
    def __init__(self, bindir, tmp):
        self.bin, self.dir = Path(bindir), Path(tmp) / "pg"
        self.prefix = ["runuser", "-u", "postgres", "--"] if os.getuid() == 0 else []
        self.dir.mkdir()
        os.chmod(tmp, 0o755)
        if self.prefix:
            shutil.chown(self.dir, "postgres")
        self.sh("initdb", "-D", self.dir / "data", "-U", "rlt", "-A", "trust", "-E", "UTF8", "--locale=C")
        self.sh("pg_ctl", "-D", self.dir / "data", "-w", "-l", self.dir / "log", "-o", f"-k {self.dir} -c listen_addresses=''", "start")
        self.version = self.sh("postgres", "--version").strip()
        for order in REG["variants"]["row_orders"]:
            self.load(order, "")
        self.load("icu", " TEMPLATE template0 LOCALE_PROVIDER icu ICU_LOCALE 'en-US'")

    def sh(self, tool, *args, stdin=None, check=True):
        p = subprocess.run([*self.prefix, str(self.bin / tool), *map(str, args)], input=stdin, capture_output=True, text=True, cwd="/")
        if check and p.returncode:
            raise RuntimeError(f"{tool}: {p.stderr[:500]}")
        return p if not check else p.stdout

    def psql(self, db, script, check=False):
        return self.sh("psql", "-X", "-q", "-A", "-t", "-h", self.dir, "-U", "rlt", "-d", db, "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose",
                       "-P", f"fieldsep={SEP}", "-P", f"recordsep={END}", "-P", f"null={NULL}", stdin=script, check=check)

    def load(self, name, options):
        self.psql("postgres", f"CREATE DATABASE rlt_{name}{options};", check=True)
        quote = lambda v: "NULL" if v is None else str(v) if isinstance(v, (int, bool)) else "'" + v + "'"
        script = REG["ddl"] + "\n"
        for t in REG["tables"]:
            rows = t["rows"][::-1] if name == "reversed" else t["rows"]
            for r in rows:
                script += f"INSERT INTO {t['name']} VALUES ({','.join(map(quote, r))});\n"
        self.psql(f"rlt_{name}", script, check=True)

    def query(self, db, sql, setup):
        # ANALYZE runs in a transaction that is rolled back, so that each variant starts from the same statistics.
        p = self.psql(f"rlt_{db}", f"BEGIN;\n{setup}\n\\echo RLT-BEGIN\n{sql};\n\\echo RLT-END\nROLLBACK;\n")
        if p.returncode:
            m = re.search(r"ERROR:\s+(\w{5}):", p.stderr)
            return {"sqlstate": m[1]} if m else {"failure": p.stderr[:300]}
        body = p.stdout.split("RLT-BEGIN\n", 1)[1].rsplit("RLT-END\n", 1)[0]
        body = body[:-1] if body.endswith(("\n", END)) else body
        if not body:
            return {"rows": []}
        return {"rows": [[None if v == NULL else v for v in rec.split(SEP)] for rec in body.split(END)]}

    def plan(self, db, sql, setup):
        p = self.psql(f"rlt_{db}", f"BEGIN;\n{setup}\n\\echo RLT-BEGIN\nEXPLAIN (VERBOSE, COSTS OFF) {sql};\nROLLBACK;\n")
        return p.stderr.strip()[:300] if p.returncode else p.stdout.split("RLT-BEGIN\n", 1)[1].replace(END, "\n").strip()

    def stop(self):
        self.sh("pg_ctl", "-D", self.dir / "data", "-m", "immediate", "stop", check=False)


# ------------------------------------------------------------------ SQLSpec

class SqlSpec:
    def __init__(self, a, tmp, logs):
        self.gendb, self.tmp, self.logs = Path(a.gendb).resolve(), Path(tmp), logs
        keep = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|KEY|SECRET|ANTHROPIC|CLAUDE|PASSWORD|CREDENTIAL", k, re.I)}
        self.env = {**keep, "GENDB_VERUS_HOME": str(Path(a.home).resolve()), "GENDB_SQL_FRONTEND_PYTHON": str(Path(a.python).absolute())}
        (self.tmp / "schema.sql").write_text(REG["ddl"] + "\n")
        for order in REG["variants"]["row_orders"]:
            tables = [{**t, "rows": t["rows"][::-1] if order == "reversed" else t["rows"]} for t in REG["tables"]]
            (self.tmp / f"{order}.json").write_text(json.dumps({"fixture": order, "ddl": [{"sql": REG["ddl"]}], "tables": tables, "cases": []}))

    def run(self, name, limit, *args):
        log = self.logs / f"{name}.log"
        start = time.monotonic()
        with open(log, "wb") as f:
            p = subprocess.Popen([str(self.gendb), "sql", *map(str, args)], stdout=f, stderr=subprocess.STDOUT, env=self.env, start_new_session=True)
            try:
                p.wait(limit)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                return {"timeout": True}, time.monotonic() - start
        text = log.read_text(errors="replace")
        try:
            return {**json.loads(text[text.index("{"):]), "exit": p.returncode}, time.monotonic() - start
        except ValueError:
            return {"unreadable": text[-300:]}, time.monotonic() - start

    def outcome(self, record):
        """The outcome in an `eval` or `run` record: rows, SQLSTATE, capacity or a named refusal."""
        if record.get("timeout"):
            return record
        run = record.get("result") or record
        status = run.get("status")
        if status == "rows":
            return {"rows": run["rows"]}
        if status == "sql_error":
            return {"sqlstate": run["sqlstate"]}
        if status == "capacity":
            return {"capacity": True}
        reason = re.search(r'"reason": "(\w+)"', json.dumps(record))
        return {"refused": True, "reason": reason[1]} if reason else {"failure": json.dumps(record)[:300]}

    def probe(self, p):
        sql = self.tmp / f"{p['id']}.sql"
        sql.write_text(p["sql"] + "\n")
        out = self.tmp / f"out-{p['id']}"
        library = ["--checked-library", self.tmp / "library"]
        record, wall = self.run(p["id"], REG["limits"]["build_seconds"], "eval", "--schema", self.tmp / "schema.sql", "--sql", sql, "--fixture", self.tmp / "forward.json", "--out", out, *library)
        first = self.outcome(record)
        if first.get("refused") or first.get("timeout") or first.get("failure"):
            return [first], wall
        second, more = self.run(p["id"] + "-reversed", REG["limits"]["run_seconds"], "run", "--build", out / "build", "--fixture", self.tmp / "reversed.json", "--out", self.tmp / f"{p['id']}-reversed.json")
        return [first, self.outcome(second)], wall + more


# ------------------------------------------------------------------ probes

def judge(p, spec, wall, pg):
    ordered = p.get("ordered", False)
    runs, plans = {}, {}
    for order in REG["variants"]["row_orders"]:
        for name, setup in REG["variants"]["plans"].items():
            runs[f"{order}/{name}"] = pg.query(order, p["sql"], setup)
            plans[f"{order}/{name}"] = pg.plan(order, p["sql"], setup)
    result = {"id": p["id"], "topic": p["topic"], "sql": p["sql"], "basis": p["basis"], "predicted": p["predicted"]["classification"], "wall_s": round(wall, 1)}
    bad = [x for x in [*spec, *runs.values()] if x.get("failure") or x.get("timeout") or x.get("unreadable")]
    refused = spec[0].get("refused")
    if bad and not (refused and not any(x in spec for x in bad)):
        return {**result, "classification": None, "result": "TIMEOUT" if any(x.get("timeout") for x in bad) else "BLOCKED", "detail": bad[:2]}, plans
    cls = classify(p["basis"], p.get("intended"), spec, list(runs.values()), ordered)
    want = p["predicted"]
    distinct = {key(x, ordered): x for x in runs.values()}
    spec_keys = {key(x, ordered) for x in spec}
    if want["sqlspec"].get("refused"):
        spec_ok, pg_ok = bool(refused), want["postgres"][0].get("any") or set(distinct) == {key(x, ordered) for x in want["postgres"]}
    elif p.get("bulk"):
        spec_ok, pg_ok = spec_keys == set(distinct), True
    else:
        spec_ok, pg_ok = spec_keys == {key(want["sqlspec"], ordered)}, set(distinct) == {key(x, ordered) for x in want["postgres"]}
    if p.get("icu"):
        result["icu_en_US"] = pg.query("icu", p["sql"], "")
        pg_ok = pg_ok and key(result["icu_en_US"], ordered) == key(p["icu"], ordered)
    trim = lambda x: {"rows": x["rows"][:6], "row_count": len(x["rows"]), "sha256": hashlib.sha256(json.dumps(shown(x, ordered)).encode()).hexdigest()} if len(x.get("rows", [])) > 12 else x
    result.update({"classification": cls, "reproducible": not (spec_keys & set(distinct)) if not refused else None,
                   "meets_documentation": None if refused or not p.get("intended") else spec_keys == {key(p["intended"], ordered)},
                   "sqlspec": trim(spec[0]), "sqlspec_row_order_independent": len(spec_keys) == 1 if len(spec) > 1 else None,
                   "postgres": [trim(x) for x in distinct.values()],
                   "postgres_runs": {k: list(distinct).index(key(v, ordered)) for k, v in runs.items()},
                   "result": "PASS" if cls == want["classification"] and spec_ok and pg_ok else "FAIL",
                   "prediction": {"sqlspec": spec_ok, "postgres": bool(pg_ok), "classification": cls == want["classification"]}})
    if "rows" in spec[0] and not refused:
        result["scale_equal"] = any(shown(spec[0], ordered) == shown(x, ordered) for x in runs.values() if "rows" in x)
    return result, plans


def main():
    a = argparse.ArgumentParser()
    for f in ("home", "gendb", "python", "pg", "out"):
        a.add_argument("--" + f, required=True)
    a.add_argument("--jobs", type=int, default=2)
    a.add_argument("--only")
    a = a.parse_args()
    out = Path(a.out)
    (out / "logs").mkdir(parents=True)
    (out / "plans").mkdir()
    started = time.time()
    results = []

    def add(r):
        results.append(r)
        print(f"{r['result']:8} {r['id']:5} {str(r.get('classification')):24} {json.dumps(r.get('sqlspec') or r.get('observed') or r.get('detail'))[:70]:70} | {json.dumps(r.get('postgres', ''))[:90]}", flush=True)

    sealed = REG["sealed_001a_commit"]
    changed = git("diff", "--name-only", sealed, "--", ".", ":(exclude)rlt/001c").split()
    add({"id": "I01", "result": "FAIL" if changed else "PASS", "observed": changed or "upstream files and 001A evidence equal the sealed commit"})
    for k in REG["classifier_controls"]:
        c = classify(k["basis"], k["intended"], [k["sqlspec"]], k["postgres"], k.get("ordered", False))
        ok = c == k["expected"]
        if "scale_equal" in k:
            ok = ok and (shown(k["sqlspec"], False) == shown(k["postgres"][0], False)) == k["scale_equal"]
        add({"id": k["id"], "result": "PASS" if ok else "FAIL", "classification": c, "observed": k["title"]})
    tmp = Path(tempfile.mkdtemp(prefix="rlt-1c-"))
    pg = Postgres(a.pg, tmp)
    version_ok = "18.7" in pg.version
    add({"id": "I02", "result": "PASS" if version_ok else "FAIL", "observed": pg.version})
    try:
        spec = SqlSpec(a, tmp, out / "logs")
        record, wall = spec.run("library", REG["limits"]["build_seconds"], "check-library", "--out", tmp / "library")
        verified = re.search(r'"verified": (\d+)', json.dumps(record))
        add({"id": "I03", "result": "PASS" if verified and record.get("exit") == 0 else "FAIL", "observed": f"SQLSpec library: {verified and verified[1]} verified", "wall_s": round(wall, 1)})
        probes = [p for p in REG["probes"] if not a.only or p["id"] in a.only.split(",")]
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            jobs = [(p, pool.submit(spec.probe, p)) for p in probes]
            for p, job in jobs:
                r, plans = judge(p, *job.result(), pg)
                (out / "plans" / f"{p['id']}.json").write_text(json.dumps(plans, indent=1) + "\n")
                add(r)
                shutil.rmtree(tmp / f"out-{p['id']}", ignore_errors=True)
    finally:
        pg.stop()
        counts = collections.Counter(r["result"] for r in results)
        classes = collections.Counter(r["classification"] for r in results if r["id"][0] not in "IK")
        meta = {"id": REG["id"], "head": git("rev-parse", "HEAD").strip(), "controls_sha256": sha(HERE / "controls.json"), "runner_sha256": sha(__file__),
                "gendb_sha256": sha(a.gendb), "postgres": pg.version, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started)),
                "elapsed_s": round(time.time() - started), "counts": counts, "classes": classes}
        (out / "results.json").write_text(json.dumps({**meta, "results": results}, indent=1) + "\n")
        subprocess.run(["chmod", "-R", "u+w", str(tmp)])
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n" + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), "|", ", ".join(f"{k} {v}" for k, v in classes.most_common()))
    return 1 if counts["FAIL"] or counts["TIMEOUT"] else 3 if counts["BLOCKED"] else 0


if __name__ == "__main__":
    sys.exit(main())
