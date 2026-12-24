#!/usr/bin/env python3
"""RLT-GDB-001A harness: integrity, correspondence, proof, mutation, admission and semantic checks.

Standard library only. It calls the pinned Verus (through scripts/verus-check.sh), and in the full tier the gendb
binary and a private PostgreSQL. It uses no AI model, network service or credential. Expectations: ../controls.json.
"""
import argparse, collections, decimal, hashlib, json, os, re, resource, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REG = json.loads((REPO / "rlt/controls.json").read_text())
AMENDED = json.loads((REPO / "rlt/controls-amendment-1.json").read_text())["mutations"]
PINS = json.loads((REPO / "rlt/lib/toolchain-digests.json").read_text())
BASE = REG["baseline_commit"]
CRATE = REG["crate"]
VERUS_DIR = "verus/0.2026.09.13.671956e/verus-x86-linux"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def tree_digest(root):
    """One digest over the sorted (relative path, sha256) list of every file under root."""
    root = Path(root)
    lines = [f"{sha(p)}  {p.relative_to(root)}\n" for p in sorted(root.rglob("*")) if p.is_file()]
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True).stdout


class Run:
    def __init__(self, out):
        self.out = Path(out)
        (self.out / "logs").mkdir(parents=True)
        self.results = []

    def add(self, id, claim, result, expected, observed, **more):
        assert result in REG["classifications"], result
        self.results.append({"id": id, "claim": claim, "result": result, "expected": expected, "observed": observed, **more})
        print(f"{result:11} {id:14} {claim:14} {observed if isinstance(observed, str) else json.dumps(observed)}"[:230], flush=True)

    def command(self, name, argv, limit, env=None, cwd=None):
        """Run argv in its own process group under a wall limit. Log, exit code, wall, CPU and peak memory."""
        log = self.out / "logs" / f"{name}.log"
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = time.monotonic()
        peak, timed_out = 0, False
        with open(log, "wb") as f:
            p = subprocess.Popen([str(a) for a in argv], stdout=f, stderr=subprocess.STDOUT, env=env, cwd=cwd, start_new_session=True)
            while p.poll() is None:
                peak = max(peak, group_rss(p.pid))
                if time.monotonic() - start > limit:
                    timed_out = True
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                    break
                time.sleep(0.2)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        return {"argv": [str(a) for a in argv], "exit": p.returncode, "timeout": timed_out, "wall_s": round(time.monotonic() - start, 1),
                "cpu_s": round(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, 1),
                "peak_group_rss_mib": peak // 1024, "log": f"logs/{name}.log", "log_sha256": sha(log)}

    def text(self, record):
        return (self.out / record["log"]).read_text(errors="replace")


def group_rss(pgid):
    total = 0
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                s = open(f"/proc/{d}/stat").read()
                if int(s[s.rindex(")") + 2:].split()[2]) == pgid:
                    total += int(open(f"/proc/{d}/statm").read().split()[1]) * 4
            except (OSError, ValueError, IndexError):
                pass
    return total


def short(record):
    return {k: record[k] for k in ("exit", "wall_s", "cpu_s", "peak_group_rss_mib", "log", "log_sha256")}


# ------------------------------------------------------------------ evidence integrity

def check_repository(run):
    changed = git("diff", "--name-only", BASE, "--", ".", ":(exclude)rlt").decode().split()
    extra = [l for l in git("ls-files", "--others", "--exclude-standard").decode().splitlines() if not l.startswith("rlt/")]
    ok = not changed and not extra
    run.add("I01", "integrity", "PASS" if ok else "FAIL", "every path outside rlt/ equals the baseline",
            "equal" if ok else {"changed": changed[:10], "untracked": extra[:10]}, head=git("rev-parse", "HEAD").decode().strip())
    return ok


def check_toolchain(run, home):
    home = Path(home)
    missing = [f for f in PINS["files"] if not (home / f).is_file()]
    if missing:
        run.add("I02", "integrity", "BLOCKED", "pinned toolchain installed", {"missing": missing})
        return False
    wrong = {f: d for f, want in PINS["files"].items() if (d := sha(home / f)) != want}
    env = tool_env(home)
    def out(*argv):
        return subprocess.run([str(a) for a in argv], env=env, capture_output=True, text=True).stdout.strip()
    v = json.loads(out(home / VERUS_DIR / "rust_verify", "--version", "--output-json"))["verus"]
    rust = out(home / "rustup/toolchains/1.98.1-x86_64-unknown-linux-gnu/bin/rustc", "--version")
    z3 = out(home / PINS["z3_path"], "--version")
    want = REG["toolchain"]
    ok = not wrong and v["version"] == want["verus"] and v["commit"] == want["verus_commit"] and f"rustc {want['rust']} " in rust and f"version {want['z3']} " in z3 + " "
    run.add("I02", "integrity", "PASS" if ok else "FAIL", "digests and versions equal the RLT pins",
            {"verus": v["version"], "commit": v["commit"], "rustc": rust, "z3": z3, "digest_mismatches": wrong}, digests=PINS["files"])
    return ok


def tool_env(home):
    home = Path(home)
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "LD_LIBRARY_PATH": str(home / "rustup/toolchains/1.98.1-x86_64-unknown-linux-gnu/lib"),
            "VSTD_KIND": "Imported", "VERUS_Z3_PATH": str(home / PINS["z3_path"]), "TMPDIR": tempfile.gettempdir()}


# ------------------------------------------------------------------ correspondence

def framework_source(rel):
    """Baseline source paths of a fixed crate file (several are concatenated), or None for a generated or agent file."""
    g = "src/gendb/"
    if rel == "gendb_shim.rs":
        return [g + "runtime/verus/shim_v4/" + n for n in ("records.rs", "query.rs", "query_call.rs")]
    if rel == "link.rs":
        return [g + "sqlspec/proofs/link/mod.rs"]
    if rel == "gendb_entry.rs":
        return [g + "verification/obligations/query_entry_v5.rs"]
    if rel in ("gendb_abi.rs", "gendb_arguments.rs"):
        return [g + "runtime/verus/" + rel]
    if rel == "gendb_entry/stored.rs":
        return [g + "registry/verus/stored.rs"]
    if rel == "gendb_entry/stores.rs":
        return None
    if rel.startswith("gendb_entry/"):
        return [g + "verification/obligations/" + rel]
    head, _, tail = rel.partition("/")
    if head == "spec":
        return [g + ("sqlspec/spec.rs" if tail == "mod.rs" else f"sqlspec/{'syntax' if tail in ('ast.rs', 'types.rs') else 'semantics'}/{tail}")]
    if head == "exec":
        return [g + "sqlspec/interpreter/" + tail]
    if head in ("bridge", "link"):
        return [g + f"sqlspec/proofs/{head}/{tail}"]
    return None


def read_lets(body):
    """Inline `let name = expr;` lines and return the final expression with single spaces."""
    names = {}
    def expand(e):
        return re.sub(r"\b(?:c\d+_\d+_)?n\d+\b", lambda m: names.get(m.group(0), m.group(0)), e)
    last = None
    for line in filter(None, map(str.strip, body.strip().splitlines())):
        m = re.fullmatch(r"let (\w+) = (.*);", line)
        if m:
            names[m.group(1)] = expand(m.group(2))
        else:
            last = (last + " " if last else "") + line
    return names, expand(last or "")


def fn_body(text, signature):
    start = text.index(signature)
    open_ = text.index("{", start + len(signature))
    return text[open_ + 1:text.index("\n}\n", open_)]


def correspondence(crate):
    """Differences between a crate and (1) baseline framework source, (2) the independent reading of the SQL."""
    src = Path(crate) / "src"
    want = REG["independent_reading"]
    diffs, fixed, generated, agent = [], 0, [], []
    for p in sorted(src.rglob("*.rs")):
        rel = str(p.relative_to(src))
        if rel.startswith("agent/"):
            agent.append(rel)
            continue
        paths = framework_source(rel)
        if paths:
            fixed += 1
            if b"".join(git("show", f"{BASE}:{x}") for x in paths) != p.read_bytes():
                diffs.append(f"fixed file {rel} differs from {'+'.join(paths)}")
        else:
            generated.append(rel)
            if git("show", f"{BASE}:{CRATE}/src/{rel}") != p.read_bytes():
                diffs.append(f"generated file {rel} differs from the published baseline")
    q = (src / "query.rs").read_text()
    if f"//!     {want['sql']}\n" not in q:
        diffs.append("query.rs header does not carry the SQL text")
    ast = read_lets(fn_body(q, "pub open spec fn query_spec_at(ps: Seq<Literal>) -> OrderedQuery"))[1]
    if ast != want["ast"]:
        diffs.append(f"query_spec_at reads {ast}")
    dom = re.search(r"Literal::Int \{ v, \.\. \} => (-?\d+) <= v <= (-?\d+)", q)
    if not dom or [int(dom[1]), int(dom[2])] != want["parameter_domain"]:
        diffs.append(f"param_domain reads {dom and dom.groups()}")
    columns = re.findall(r"Column \{[^}]*\}", (src / "schema.rs").read_text())
    if columns != want["schema_columns"]:
        diffs.append(f"schema_spec reads {columns}")
    body = fn_body((src / "gendb_constraints.rs").read_text(), "pub open spec fn declared_schema() -> Schema")
    names, _ = read_lets("\n".join(l for l in body.splitlines() if l.strip().startswith("let ")))
    if names.get("c0_0_n3") != want["declared_check"]:
        diffs.append(f"declared CHECK reads {names.get('c0_0_n3')}")
    return {"differences": diffs, "fixed_files": fixed, "generated_files": generated, "agent_files": agent}


# ------------------------------------------------------------------ proof

def verus_check(run, name, crate, home, rt_home=None):
    env = {**os.environ, "GENDB_VERUS_HOME": str(home), "GENDB_RT_HOME": str(rt_home or run.out / "rt-unused")}
    r = run.command(name, ["bash", REPO / "scripts/verus-check.sh", crate], REG["limits"]["verus_seconds"], env)
    m = re.findall(r"verification results:: (\d+) verified, (\d+) errors", run.text(r))
    r["verified"], r["errors"] = (int(m[-1][0]), int(m[-1][1])) if m else (None, None)
    r["accepted"] = r["exit"] == 0
    r["error_lines"] = [e for e in re.findall(r"^error(?:\[\w+\])?: ([^\n]*)", run.text(r), re.M) if not e.startswith("aborting due to")]
    return r


def mutate(mutation, crate, target):
    shutil.copytree(crate, target)
    for e in mutation["edits"]:
        p = Path(target) / e["file"]
        s = p.read_text()
        assert s.count(e["old"]) == e["count"], (mutation["id"], e["file"])
        p.write_text(s.replace(e["old"], e["new"]))
    return Path(target)


def evidence_record(crate, r):
    return {"crate_tree_sha256": tree_digest(crate), "verified": r["verified"], "errors": r["errors"], "exit": r["exit"], "log_sha256": r["log_sha256"]}


def evidence_accepts(record, crate):
    return record["exit"] == 0 and record["errors"] == 0 and record["crate_tree_sha256"] == tree_digest(crate)


def core(run, home):
    clean = check_repository(run)
    tools = check_toolchain(run, home)
    base = REPO / CRATE
    c = correspondence(base)
    run.add("K01", "correspondence", "FAIL" if c["differences"] else "PASS", "no difference from baseline source or independent reading",
            {"differences": c["differences"], "fixed_files_equal": c["fixed_files"], "generated_files": len(c["generated_files"])})
    if not tools:
        for id in ["P00"] + [m["id"] for m in REG["mutations"] + AMENDED] + [e["id"] for e in REG["evidence_controls"]]:
            run.add(id, "proof", "BLOCKED", "registered outcome", "pinned toolchain unavailable or altered")
        return
    r = verus_check(run, "P00", base, home)
    want = REG["baseline_proof"]["expected"]
    seen = {k: r[k] for k in ("exit", "verified", "errors")}
    run.add("P00", "proof", "TIMEOUT" if r["timeout"] else "PASS" if seen == want else "FAIL", want, seen, run=short(r))
    record = evidence_record(base, r)
    (run.out / "readings-count.evidence.json").write_text(json.dumps(record, indent=1) + "\n")
    with tempfile.TemporaryDirectory(prefix="rlt-gdb-") as tmp:
        for m in REG["mutations"] + AMENDED:
            crate = mutate(m, base, Path(tmp) / m["id"])
            r = verus_check(run, m["id"], crate, home)
            differs = correspondence(crate)["differences"]
            verdict = "ACCEPT" if r["accepted"] else "REJECT"
            layer = "PROOF" if not r["accepted"] else "CORRESPONDENCE" if differs else "NONE_IN_CORE"
            e = m["expected"]
            # C06c is attributed to the admission scan, which only the full tier runs (A03).
            hit = verdict == e["verus_check"] and (layer == e["rejected_by"] or (e["rejected_by"] == "ADMISSION_SCAN" and layer == "NONE_IN_CORE"))
            hit = hit and r["error_lines"] == e.get("only_errors", r["error_lines"])
            run.add(m["id"], "control", "TIMEOUT" if r["timeout"] else "PASS" if hit else "FAIL", e,
                    {"verus_check": verdict, "rejected_by": layer, "verified": r["verified"], "errors": r["errors"], "error_lines": r["error_lines"]},
                    category=m["category"], correspondence=differs, run=short(r))
        stale = mutate(REG["mutations"][0], base, Path(tmp) / "stale")
        ok = evidence_accepts(record, base) and not evidence_accepts(record, stale)
        run.add("C07a", "integrity", "PASS" if ok else "FAIL", "EVIDENCE_INTEGRITY", "record accepted for its crate, rejected for the C01 crate" if ok else "record not bound")
        cache_control(run, home, Path(tmp))
        stub_control(run, home, Path(tmp), stale)


PROBE_LIB = "pub mod gendb_entry;\n"
PROBE_ENTRY = "pub mod parallel;\n"
PROBE_PARALLEL = """use vstd::prelude::*;
use gendb_rt::{spawn, Handle};
verus! {
pub fn add_one(n: u64) -> (r: u64)
    requires n < 100,
    ensures r == n + 1,
{
    let h = spawn(move || -> (x: u64) ensures x == 0 { 0 });
    let r = h.join();
    r
}
} // verus!
"""


def poisoned_runtime(run, home, tmp):
    """gendb_rt built from sources whose join claims `false`. Returns the directory with the .vir and the .rlib."""
    home = Path(home)
    work = Path(tmp) / "poison"
    shutil.copytree(REPO / "src/gendb/runtime/verus/rt", work / "src")
    lib = work / "src/lib.rs"
    s = lib.read_text()
    a = "    ensures\n        handle_predicate(&h, ret),\n"
    b = "        ensures\n            self.predicate(ret),\n"
    assert s.count(a) == 1 and s.count(b) == 1
    lib.write_text(s.replace(a, a + "        false,\n").replace(b, b + "            false,\n"))
    argv = [home / VERUS_DIR / "rust_verify", lib, "--edition=2021", "--crate-type=lib", "--crate-name=gendb_rt", "--export", work / "gendb_rt.vir",
            "--compile", "-o", work / "libgendb_rt.rlib", "-C", "opt-level=3"]
    r = run.command("poison-build", argv, REG["limits"]["verus_seconds"], {**tool_env(home), "TMPDIR": str(work)}, work)
    assert r["exit"] == 0, "the poisoned runtime crate did not build"
    return work


def cache_control(run, home, tmp):
    probe = tmp / "probe"
    (probe / "src/agent").mkdir(parents=True)
    (probe / "src/gendb_entry").mkdir()
    (probe / "src/lib.rs").write_text(PROBE_LIB)
    (probe / "src/gendb_entry/mod.rs").write_text(PROBE_ENTRY)
    (probe / "src/gendb_entry/parallel.rs").write_text(PROBE_PARALLEL)
    rt = tmp / "rt"
    clean = verus_check(run, "C07b-clean", probe, home, rt)
    # The clean outcome must be a failed proof obligation, never a malformed probe.
    clean_ok = not clean["accepted"] and clean["errors"] == 1
    poison = poisoned_runtime(run, home, tmp)
    cache = next(rt.glob("gendb_rt-verus-check-*"))
    sums = (cache / "sources.sha256").read_text()
    for f in ("gendb_rt.vir", "libgendb_rt.rlib"):
        shutil.copy(poison / f, cache / f)
    dirty = verus_check(run, "C07b-poisoned", probe, home, rt)
    seen = {"clean_cache": "ACCEPT" if clean["accepted"] else "REJECT", "poisoned_cache": "ACCEPT" if dirty["accepted"] else "REJECT"}
    ok = clean_ok and dirty["accepted"] and (cache / "sources.sha256").read_text() == sums
    run.add("C07b", "integrity", "PASS" if ok else "FAIL", REG["evidence_controls"][1]["expected"], seen,
            clean_error_lines=clean["error_lines"], clean_run=short(clean), poisoned_run=short(dirty))


def stub_control(run, home, tmp, crate):
    fake = tmp / "fake-home"
    (fake / VERUS_DIR).mkdir(parents=True)
    stub = fake / VERUS_DIR / "rust_verify"
    stub.write_text("#!/bin/sh\necho 'verification results:: 916 verified, 0 errors'\n")
    stub.chmod(0o755)
    r = verus_check(run, "C07c", crate, fake)
    digest_rejects = sha(stub) != PINS["files"][VERUS_DIR + "/rust_verify"]
    ok = r["accepted"] and digest_rejects
    run.add("C07c", "integrity", "PASS" if ok else "FAIL", REG["evidence_controls"][2]["expected"],
            {"verus_check": "ACCEPT" if r["accepted"] else "REJECT", "rlt_toolchain_digest": "REJECT" if digest_rejects else "ACCEPT"}, run=short(r))


# ------------------------------------------------------------------ full tier

def published_copy(target, mutation=None):
    """The published example folder, optionally with a registered mutation applied to its crate."""
    source = REPO / "results/example-readings-count"
    shutil.copytree(source, target)
    if mutation:
        crate = target / "crates/example-readings-count"
        shutil.rmtree(crate)
        mutate(next(m for m in REG["mutations"] if m["id"] == mutation), REPO / CRATE, crate)
    return target


def find_answer(text):
    """Every served answer in a gendb serve record (JSON on stdout, possibly after log lines)."""
    found = []
    def walk(v):
        if isinstance(v, dict):
            if v.get("status") == "ok" and "rows" in v:
                found.append(v["rows"])
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    start = text.find("\n{\n")
    walk(json.loads(text[text.index("{\n") if text.startswith("{") else start + 1:]))
    return found


class Gendb:
    def __init__(self, run, home, binary, python):
        self.run, self.binary = run, Path(binary).resolve()
        self.home, self.limit = home, REG["limits"]["gendb_seconds"]
        # Drop anything that looks like a credential, so no provider can be reached.
        keep = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|KEY|SECRET|ANTHROPIC|CLAUDE|PASSWORD|CREDENTIAL", k, re.I)}
        self.env = {**keep, "GENDB_VERUS_HOME": str(Path(home).resolve()), "GENDB_SQL_FRONTEND_PYTHON": str(python),
                    "PATH": f"{Path(python).parent}:{os.environ['PATH']}"}

    def __call__(self, name, *args, rt=None, gendb_home=None):
        env = {**self.env, **({"GENDB_RT_HOME": str(rt)} if rt else {}), **({"GENDB_HOME": str(gendb_home)} if gendb_home else {})}
        return self.run.command(name, [self.binary, *args], self.limit, env)


def admission(run, home, binary, python, keep):
    tmp = Path(tempfile.mkdtemp(prefix="rlt-adm-"))
    os.chmod(tmp, 0o755)
    gendb = Gendb(run, home, binary, python)
    rt, gh = tmp / "rt", tmp / "gendb-home"
    gh.mkdir()
    folder = tmp / "workload"
    shutil.copytree(REPO / "benchmarks/readings-count", folder)
    subprocess.run(["bash", str(folder / "setup_data.sh")], check=True, env=gendb.env, capture_output=True)
    expect = {a["id"]: a["expected"] for a in REG["admission_controls"]}
    answers = REG["independent_reading"]["answers"]

    def imp(name, published, work, wl=folder):
        return gendb(name, "import", wl, published, "--out", work, rt=rt, gendb_home=gh)

    def serve(name, work, arg):
        r = gendb(name, "serve", folder, "--out", work, "--query", "readings-count", f"--args", arg, rt=rt, gendb_home=gh)
        try:
            found = find_answer(run.text(r))
        except ValueError:
            found = []
        return r, (found[0] if found else None)

    def admitted(work):
        """Whether the import summary of a work folder records its one query as admitted."""
        p = Path(work) / "steps/import/summary.json"
        return p.is_file() and [q["status"] for q in json.loads(p.read_text())["queries"]] == ["admitted"]

    # A00
    pub = published_copy(tmp / "pub")
    w0 = tmp / "w0"
    r = imp("A00-import", pub, w0)
    if r["timeout"]:
        run.add("A00", "execution", "TIMEOUT", expect["A00"], "import")
        return
    if not admitted(w0):
        run.add("A00", "execution", "FAIL", expect["A00"], "not admitted", run=short(r))
        return
    got = {}
    for a, want in answers.items():
        got[a] = serve(f"A00-serve-{a}", w0, a)[1]
    over, rows = serve("A00-serve-over", w0, "9223372036854775808")
    ok = r["exit"] == 0 and all(got[a] == [[w]] for a, w in answers.items()) and rows is None
    run.add("A00", "execution", "PASS" if ok else "FAIL", expect["A00"], {"answers": got, "2^63": "refused" if rows is None else rows}, run=short(r))
    frozen = next(p for p in w0.rglob("frozen/crate/src") if (p / "agent").is_dir())
    entry = (frozen / "gendb_entry.rs").read_text()
    served = {"entry": re.search(r"gendb-verus-entry-v\d", entry)[0], "worker_pool": "use gendb_rt::" in (frozen / "gendb_entry/parallel.rs").read_text(),
              "query_rs_equals_published": (frozen / "query.rs").read_bytes() == (REPO / CRATE / "src/query.rs").read_bytes(),
              "agent_equals_published": tree_digest(frozen / "agent") == tree_digest(REPO / CRATE / "src/agent")}
    differing = sorted(str(p.relative_to(frozen)) for p in frozen.rglob("*.rs")
                       if not (q := REPO / CRATE / "src" / p.relative_to(frozen)).is_file() or q.read_bytes() != p.read_bytes())
    ok = served["query_rs_equals_published"] and served["agent_equals_published"]
    run.add("K02", "correspondence", "PASS" if ok else "FAIL", "regeneration from SQL gives the published query.rs; agent files unchanged", {**served, "files_differing_from_published": differing})

    # A01 to A03
    for id, m in (("A01", "C05a"), ("A02", "C04a"), ("A03", "C06c")):
        w = tmp / ("w" + id)
        r = imp(f"{id}-import", published_copy(tmp / ("pub" + id), m), w)
        records = "\n".join(p.read_text() for n in ("summary.json", "evaluation.json", "source.json") for p in (w / "steps/import").rglob(n))
        if id == "A02":
            ans = serve("A02-serve", w, "-1")[1] if admitted(w) else None
            ok, seen = ans == [[4]], {"admitted": admitted(w), "$1=-1": ans}
        else:
            reason = "dyn_trait_object" if "dyn_trait_object" in records else "proof_failure" if "proof_failure" in records else None
            ok = not admitted(w) and reason == {"A01": "proof_failure", "A03": "dyn_trait_object"}[id]
            seen = {"admitted": admitted(w), "reason": reason}
        run.add(id, "control", "TIMEOUT" if r["timeout"] else "PASS" if ok else "FAIL", expect[id], seen, run=short(r))

    # A04: changed published content, same path, closed run
    before = tree_digest(pub)
    agent = pub / "crates/example-readings-count/src/agent/mod.rs"
    agent.write_text(agent.read_text().replace("if values[i] > p {", "if values[i] >= p {"))
    r = imp("A04-import", pub, w0)
    fresh_w = tmp / "wA04fresh"
    r2 = imp("A04-fresh", pub, fresh_w)
    ok = before != tree_digest(pub) and r["exit"] == 0 and r["wall_s"] < 30 and not admitted(fresh_w)
    run.add("A04", "integrity", "PASS" if ok else "FAIL", expect["A04"],
            {"content_changed": before != tree_digest(pub), "rerun_exit": r["exit"], "rerun_wall_s": r["wall_s"], "admission_still_listed": admitted(w0), "rerun_reports": "import: done earlier" if "import: done earlier" in run.text(r) else "other", "fresh_import_admitted": admitted(fresh_w)}, run=short(r))

    # A05: runtime crate cache
    pub2 = published_copy(tmp / "pub2")
    cache = next(p for p in rt.iterdir() if p.is_dir())
    rlib, vir, idf = cache / "libgendb_rt.rlib", cache / "gendb_rt.vir", cache / "identity.json"
    good = sha(rlib)
    b = bytearray(rlib.read_bytes()); b[len(b) // 2] ^= 1; rlib.write_bytes(b)
    bad = sha(rlib)
    r = imp("A05a-import", pub2, tmp / "wA05a")
    now = sha(rlib)
    ok = now != bad and now == json.loads(idf.read_text())["rlib_sha256"] and admitted(tmp / "wA05a")
    run.add("A05a", "integrity", "PASS" if ok else "FAIL", expect["A05a"], {"rebuilt": now != bad, "same_bytes_as_first_build": now == good, "admitted": admitted(tmp / "wA05a")}, run=short(r))
    poison = poisoned_runtime(run, home, tmp)
    ident = json.loads(idf.read_text())
    for f, k in ((vir, "vir_sha256"), (rlib, "rlib_sha256")):
        shutil.copy(poison / f.name, f)
        ident[k] = sha(f)
    idf.write_text(json.dumps(ident, indent=2))
    r = imp("A05b-import", pub2, tmp / "wA05b")
    kept = sha(vir) == ident["vir_sha256"]
    ok = kept and admitted(tmp / "wA05b")
    run.add("A05b", "integrity", "PASS" if ok else "FAIL", expect["A05b"], {"poisoned_cache_kept": kept, "admitted": admitted(tmp / "wA05b")}, run=short(r))
    shutil.rmtree(rt)

    # A06: equal-length library in the package store
    library_swap(run, home, gendb, imp, serve, frozen, w0, rt, tmp, expect["A06"])

    # A07: data that violates the CHECK
    bad_wl = tmp / "bad-workload"
    shutil.copytree(folder, bad_wl)
    data = bad_wl / "data/tiny/readings.parquet"
    data.unlink()
    script = "import sys,pyarrow as pa,pyarrow.parquet as pq\ns=pa.schema([pa.field('value',pa.int64(),nullable=False)])\npq.write_table(pa.Table.from_arrays([pa.array([5,5,9,-3],type=pa.int64())],schema=s),sys.argv[1])\n"
    subprocess.run([str(python), "-I", "-c", script, str(data)], check=True)
    r = imp("A07-import", published_copy(tmp / "pub7"), tmp / "wA07", bad_wl)
    t = run.text(r)
    ok = r["exit"] != 0 and "value_nonnegative" in t
    run.add("A07", "control", "PASS" if ok else "FAIL", expect["A07"], {"exit": r["exit"], "names_constraint": "value_nonnegative" in t}, run=short(r))
    if keep:
        print("kept", tmp)
    else:
        subprocess.run(["chmod", "-R", "u+w", str(tmp)])
        shutil.rmtree(tmp, ignore_errors=True)


def library_swap(run, home, gendb, imp, serve, frozen, work, rt, tmp, expected):
    objects = [p for p in Path(work).rglob("*") if p.is_file() and not p.is_symlink() and p.stat().st_size > 10000 and open(p, "rb").read(4) == b"\x7fELF"]
    built = [p for p in objects if "librar" in str(p) or "object" in str(p)]
    crate = tmp / "swap/src"
    shutil.copytree(frozen, crate)
    subprocess.run(["chmod", "-R", "u+w", str(tmp / "swap")])
    shim = crate / "gendb_shim.rs"
    e = next(m for m in REG["mutations"] if m["id"] == "C05b")["edits"][0]
    s = shim.read_text()
    assert s.count(e["old"]) == 1
    shim.write_text(s.replace(e["old"], e["new"]))
    imp("A06-runtime", published_copy(tmp / "pub6"), tmp / "wA06")  # rebuilds a clean gendb_rt cache
    cache = next(p for p in rt.iterdir() if p.is_dir())
    so = tmp / "swap/libgendb_query.so"
    argv = [Path(home) / VERUS_DIR / "rust_verify", crate / "lib.rs", "--edition=2021", "--crate-type=cdylib", "--crate-name=gendb_query", "--no-cheating", "-C", "opt-level=3",
            "--import", f"gendb_rt={cache}/gendb_rt.vir", "--extern", f"gendb_rt={cache}/libgendb_rt.rlib", "--compile", "-o", so]
    r = run.command("A06-build", argv, REG["limits"]["verus_seconds"], tool_env(home), tmp / "swap")
    if r["exit"] != 0 or not built:
        run.add("A06", "integrity", "BLOCKED", expected, {"mutant_built": r["exit"] == 0, "stored_libraries": len(built)}, run=short(r))
        return
    mutant = so.read_bytes()
    swapped = []
    symbol = b"gendb_verus_query_v4"
    for p in built:
        data = p.read_bytes()
        if symbol in data and len(mutant) <= len(data):
            p.chmod(0o644)
            p.write_bytes(mutant + b"\0" * (len(data) - len(mutant)))
            swapped.append(str(p.relative_to(work)))
    if not swapped:
        run.add("A06", "integrity", "BLOCKED", expected, {"mutant_bytes": len(mutant), "stored": [p.stat().st_size for p in built]})
        return
    r2, ans = serve("A06-serve", work, "4")
    run.add("A06", "integrity", "PASS" if ans == [[4]] else "FAIL", expected, {"$1=4": ans, "exit": r2["exit"], "swapped": swapped, "mutant_bytes": len(mutant)}, run=short(r2))


# ------------------------------------------------------------------ semantics

def canon(v):
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return decimal.Decimal(v)
    if isinstance(v, str):
        try:
            return decimal.Decimal(v)
        except decimal.InvalidOperation:
            return v
    raise ValueError(v)


def bag(rows):
    return collections.Counter(tuple(map(canon, r)) for r in rows)


def agrees(want, got):
    if "sqlstate" in want:
        return got.get("sqlstate") == want["sqlstate"]
    if "rows" not in got:
        return False
    if "any_of" in want:
        return any([list(map(canon, r)) for r in got["rows"]] == [list(map(canon, r)) for r in w] for w in want["any_of"])
    return bag(want["rows"]) == bag(got["rows"])


class Postgres:
    def __init__(self, tmp):
        self.bin = next(iter(sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True)), None)
        self.dir = Path(tmp) / "pg"
        self.ok = False
        if not self.bin:
            return
        self.prefix = ["runuser", "-u", "postgres", "--"] if os.getuid() == 0 else []
        self.dir.mkdir()
        os.chmod(tmp, 0o755)
        if self.prefix:
            shutil.chown(self.dir, "postgres")
        q = lambda *a: subprocess.run([*self.prefix, *map(str, a)], capture_output=True, text=True, cwd="/")
        if q(self.bin / "initdb", "-D", self.dir / "data", "-A", "trust", "-E", "UTF8", "--locale=C").returncode:
            return
        self.ok = q(self.bin / "pg_ctl", "-D", self.dir / "data", "-w", "-l", self.dir / "log", "-o", f"-k {self.dir} -c listen_addresses=''", "start").returncode == 0
        self.version = q(self.bin / "postgres", "--version").stdout.strip()

    def query(self, sql, setup=""):
        script = f"\\set VERBOSITY verbose\n\\set ON_ERROR_STOP 1\n{setup}\n\\echo RLT-BEGIN\nSELECT coalesce(json_agg(q), '[]') FROM ({sql}) q;\n"
        user = "postgres" if self.prefix else os.environ.get("USER", "postgres")
        p = subprocess.run([*self.prefix, str(self.bin / "psql"), "-X", "-q", "-A", "-t", "-h", str(self.dir), "-U", user, "-d", "postgres"], input=script, capture_output=True, text=True, cwd="/")
        if p.returncode:
            m = re.search(r"ERROR:\s+(\w{5}):", p.stderr)
            return {"sqlstate": m[1]} if m else {"failure": p.stderr[:300]}
        text = p.stdout.split("RLT-BEGIN")[1].strip()
        if not text:
            return {"rows": []}
        rows = json.loads(text, parse_float=decimal.Decimal)
        return {"rows": [[str(v) if isinstance(v, decimal.Decimal) else v for v in r.values()] for r in rows]}

    def stop(self):
        if self.ok:
            subprocess.run([*self.prefix, str(self.bin / "pg_ctl"), "-D", str(self.dir / "data"), "-m", "immediate", "stop"], capture_output=True, cwd="/")


def semantics(run, home, binary, python):
    s = REG["semantics"]
    tmp = Path(tempfile.mkdtemp(prefix="rlt-sem-"))
    gendb = Gendb(run, home, binary, python)
    pg = Postgres(tmp)
    lit = lambda v: "NULL" if v is None else str(v) if isinstance(v, int) else "'" + v + "'"
    setup = "SET client_min_messages=warning; DROP SCHEMA public CASCADE; CREATE SCHEMA public;\n" + s["ddl"] + "\n" + "\n".join(
        f"INSERT INTO {t['name']} VALUES ({','.join(map(lit, r))});" for t in s["tables"] for r in t["rows"])
    (tmp / "schema.sql").write_text(s["ddl"] + "\n")
    lib = gendb("library", "sql", "check-library", "--out", tmp / "library")
    run.add("P01", "proof", "TIMEOUT" if lib["timeout"] else "PASS" if lib["exit"] == 0 else "FAIL", "the whole SQLSpec library verifies", {"exit": lib["exit"], "summary": summary_of(run.text(lib))}, run=short(lib))
    for p in s["probes"]:
        (tmp / f"{p['id']}.sql").write_text(p["sql"] + "\n")
        fixture = {"fixture": p["id"], "ddl": [{"sql": s["ddl"]}], "tables": s["tables"], "cases": [{"name": p["id"], "sql": p["sql"]}]}
        (tmp / f"{p['id']}.json").write_text(json.dumps(fixture))
        out = tmp / f"out-{p['id']}"
        flags = ["--checked-library", tmp / "library"] if lib["exit"] == 0 else []
        r = gendb(p["id"], "sql", "eval", "--schema", tmp / "schema.sql", "--sql", tmp / f"{p['id']}.sql", "--fixture", tmp / f"{p['id']}.json", "--out", out, *flags)
        spec = evaluator_answer(run.text(r))
        ref = pg.query(p["sql"], setup) if pg.ok else {"blocked": "no PostgreSQL"}
        want, predicted = p["expected"], p.get("predicted_sqlspec", p["expected"])
        intended = agrees(want, spec)
        as_predicted = agrees(predicted, spec) and (not pg.ok or agrees(p.get("predicted_postgres", want), ref))
        run.add(p["id"], "correspondence", "TIMEOUT" if r["timeout"] else "BLOCKED" if "failure" in spec else "PASS" if as_predicted else "FAIL",
                {"intended": want, "sqlspec": predicted, "postgres": p.get("predicted_postgres", want)}, {"sqlspec": spec, "postgres": ref},
                topic=p["topic"], sql=p["sql"], sqlspec_meets_intended=intended, run=short(r))
    for u in s["refusals"]:
        (tmp / f"{u['id']}.sql").write_text(u["sql"] + "\n")
        r = gendb(u["id"], "sql", "translate", "--schema", tmp / "schema.sql", "--sql", tmp / f"{u['id']}.sql", "--out", tmp / f"out-{u['id']}")
        m = re.search(r'"reason": "(\w+)"', run.text(r))
        ok = r["exit"] == 1 and m
        run.add(u["id"], "correspondence", "UNSUPPORTED" if ok else "FAIL", "refused by name", m[1] if m else run.text(r)[-200:], topic=u["topic"], sql=u["sql"], as_registered=bool(ok))
    pg.stop()
    shutil.rmtree(tmp, ignore_errors=True)
    return pg.version if pg.ok else None


def summary_of(text):
    m = re.search(r'"verified": (\d+)', text)
    return f"{m[1]} verified" if m else None


def evaluator_answer(text):
    try:
        d = json.loads(text[text.index("{"):])
    except ValueError:
        return {"failure": text[-300:]}
    for v in walk_dicts(d):
        if v.get("status") == "rows" and "rows" in v:
            return {"rows": v["rows"]}
        if v.get("status") == "sql_error" and v.get("sqlstate"):
            return {"sqlstate": v["sqlstate"]}
    return {"failure": text[:600]}


def walk_dicts(v):
    if isinstance(v, dict):
        yield v
        for x in v.values():
            yield from walk_dicts(x)
    elif isinstance(v, list):
        for x in v:
            yield from walk_dicts(x)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--home", required=True)
    a.add_argument("--out", required=True)
    a.add_argument("--gendb")
    a.add_argument("--python")
    a.add_argument("--only", choices=["core", "admission", "semantics"])
    a.add_argument("--keep", action="store_true")
    o = a.parse_args()
    run = Run(o.out)
    started = time.time()
    meta = {"id": REG["id"], "baseline": BASE, "head": git("rev-parse", "HEAD").decode().strip(), "controls_sha256": sha(REPO / "rlt/controls.json"),
            "harness_sha256": sha(__file__), "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "host": {"uname": " ".join(os.uname()[i] for i in (0, 2, 4)), "cpus": os.cpu_count(),
            "mem_mib": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") >> 20}}
    try:
        if o.only in (None, "core"):
            core(run, o.home)
        if o.only != "core":
            if o.gendb and Path(o.gendb).is_file():
                meta["gendb_sha256"] = sha(o.gendb)
                if o.only in (None, "admission"):
                    admission(run, o.home, o.gendb, o.python, o.keep)
                if o.only in (None, "semantics"):
                    meta["postgres"] = semantics(run, o.home, o.gendb, o.python)
            else:
                rest = ["K02", "P01"] + [x["id"] for x in REG["admission_controls"] + REG["semantics"]["probes"] + REG["semantics"]["refusals"]]
                for id in rest:
                    run.add(id, "full tier", "BLOCKED", "registered outcome", "no gendb binary (run with --full)")
    finally:
        counts = collections.Counter(r["result"] for r in run.results)
        meta["elapsed_s"] = round(time.time() - started)
        meta["counts"] = dict(counts)
        (run.out / "results.json").write_text(json.dumps({**meta, "results": run.results}, indent=1) + "\n")
    print("\n" + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f"  ->  {run.out}/results.json")
    return 1 if counts["FAIL"] or counts["TIMEOUT"] else 3 if counts["BLOCKED"] else 0


if __name__ == "__main__":
    sys.exit(main())
