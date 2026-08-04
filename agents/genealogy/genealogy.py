"""AI Genealogy - restore old photos, OCR old documents, build a family tree.

Pipeline:
  1. member add/list/show   keep people and parent-child edges in members.json
  2. interview              LLM-guided conversation that extracts people and
                            facts into pending.json
  3. import-pending         validate and commit pending facts as members/edges
  4. tree                   render the family tree (ascii or json)
  5. export-gedcom          emit GEDCOM 5.5 for import into real genealogy apps
  6. restore                print/run the GFPGAN + Real-ESRGAN + ImageMagick
                            chain to restore an old photo
  7. ocr                    OCR a document with tesseract, optionally clean the
                            raw text into structured notes via the LLM

Store: ~/.all-in-one-ai/family/ (override with --store or env FAMILY_STORE).
Layout: members.json (people), pending.json (facts to commit), assets/.

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
Every LLM call is guarded and degrades to a printed fallback when offline.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

DEFAULT_STORE = os.path.join(os.path.expanduser("~"), ".all-in-one-ai", "family")

SAMPLE_QUESTIONS = [
    "Who were your grandparents? Give names, birth years and places.",
    "What was your mother's maiden name and where was she born?",
    "Which of your relatives are still alive, and where do they live?",
    "Do you remember the town your great-grandparents came from?",
]

EXTRACT_SYSTEM = (
    "You extract genealogy facts from a conversational answer. Output one fact "
    "per line, nothing else:\n"
    "member|<name>|<birth year or empty>|<birth place or empty>\n"
    "edge|<parent name>|<child name>\n"
    "Only include facts you are confident about. No commentary, no bullets."
)


class FamilyStore:
    def __init__(self, store_dir=None):
        if store_dir:
            self.root = Path(store_dir)
        else:
            env_dir = os.environ.get("FAMILY_STORE")
            self.root = Path(env_dir) if env_dir else Path(DEFAULT_STORE)
        self.assets = self.root / "assets"
        self.members_path = self.root / "members.json"
        self.pending_path = self.root / "pending.json"
        self._ensure()

    def _ensure(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.assets.mkdir(parents=True, exist_ok=True)

    def load_members(self):
        if self.members_path.exists():
            try:
                data = json.loads(self.members_path.read_text(encoding="utf-8"))
                return data.get("members", {})
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def save_members(self, members):
        self._ensure()
        self.members_path.write_text(
            json.dumps({"members": members}, indent=2), encoding="utf-8")

    def load_pending(self):
        if self.pending_path.exists():
            try:
                data = json.loads(self.pending_path.read_text(encoding="utf-8"))
                return data.get("facts", [])
            except (json.JSONDecodeError, OSError):
                return []
        return []

    def save_pending(self, facts):
        self._ensure()
        self.pending_path.write_text(
            json.dumps({"facts": facts}, indent=2), encoding="utf-8")


def empty_member(name):
    return {"name": name, "born": None, "place": None, "parents": [], "children": []}


def ancestors(members, name):
    seen = set()

    def walk(n):
        for p in members.get(n, {}).get("parents", []):
            if p not in seen:
                seen.add(p)
                walk(p)

    walk(name)
    return seen


def link(members, parent, child):
    parent = parent.strip()
    child = child.strip()
    if parent == child:
        raise ValueError("%s cannot be their own parent" % child)
    members.setdefault(parent, empty_member(parent))
    members.setdefault(child, empty_member(child))
    anc = ancestors(members, parent)
    if child in anc:
        raise ValueError(
            "%s would become their own ancestor via %s" % (child, parent))
    if parent not in members[child]["parents"]:
        members[child]["parents"].append(parent)
    if child not in members[parent]["children"]:
        members[parent]["children"].append(child)


def add_member(members, name, born=None, place=None, parents=None):
    name = name.strip()
    member = members.setdefault(name, empty_member(name))
    if born:
        member["born"] = str(born)
    if place:
        member["place"] = place
    for p in (parents or []):
        link(members, p, name)
    return member


def roots(members):
    return [name for name, m in members.items() if not m["parents"]]


def render_ascii(members):
    lines = []

    def walk(name, depth):
        lines.append("  " * depth + name)
        for c in members[name]["children"]:
            walk(c, depth + 1)

    for r in roots(members):
        walk(r, 0)
    return "\n".join(lines)


def render_json(members):
    def node(name):
        return {"name": name, "children": [node(c) for c in members[name]["children"]]}

    return [node(r) for r in roots(members)]


def split_name(name):
    parts = name.split()
    if len(parts) == 1:
        return name, "?"
    return " ".join(parts[:-1]), parts[-1]


def gedcom(members):
    lines = ["0 HEAD", "1 GEDC", "2 VERS 5.5", "1 SOUR all-in-one-ai genealogy"]
    index = {name: i + 1 for i, name in enumerate(members)}
    for name, m in members.items():
        n = index[name]
        given, surname = split_name(name)
        lines.append("0 @I%d@ INDI" % n)
        lines.append("1 NAME %s /%s/" % (given, surname))
        lines.append("2 GIVN %s" % given)
        lines.append("2 SURN %s" % surname)
        if m.get("born"):
            lines.append("1 BIRT")
            lines.append("2 DATE %s" % m["born"])
    groups = {}
    order = []
    for name, m in members.items():
        parents = tuple(m["parents"])
        if not parents:
            continue
        if parents not in groups:
            groups[parents] = []
            order.append(parents)
        groups[parents].append(name)
    for fam_no, parents in enumerate(order, start=1):
        lines.append("0 @F%d@ FAM" % fam_no)
        lines.append("1 HUSB @I%d@" % index[parents[0]])
        if len(parents) > 1:
            lines.append("1 WIFE @I%d@" % index[parents[1]])
        for child in groups[parents]:
            lines.append("1 CHIL @I%d@" % index[child])
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def build_router():
    env = load_env()
    providers = []
    cloud = (
        ("openrouter", env.get("OPENROUTER_KEY"), "https://openrouter.ai/api/v1",
         "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("groq", env.get("GROQ_KEY"), "https://api.groq.com/openai",
         "meta-llama/llama-3.3-70b-versatile"),
        ("nvidia", env.get("NVIDIA_NIM_KEY"), "https://integrate.api.nvidia.com/v1",
         "nvidia/nemotron-3-ultra-550b-a55b"),
        ("cerebras", env.get("CEREBRAS_KEY"), "https://api.cerebras.ai/v1", "zai-glm-4.7"),
        ("google", env.get("GEMINI_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai",
         "gemini-3.5-flash"),
    )
    for name, key, url, model in cloud:
        if key:
            providers.append(OpenAIProvider(url, api_key=key, model=model, name=name))
    providers.append(AndroidLLM("http://127.0.0.1:8080", model="auto", name="androidllm"))
    return Router(providers)


def ask(router, messages, max_tokens=1024, temperature=0.3):
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    if isinstance(resp, dict):
        text = resp.get("choices", [{}])[0].get("message", {}).get("content")
    else:
        text = None
    return name, text


def clean_notes(raw_text, router=None):
    if router is None:
        router = build_router()
    try:
        name, text = ask(router, [
            {"role": "system", "content": EXTRACT_SYSTEM},
            {"role": "user", "content": raw_text[:8000]},
        ])
        return text
    except Exception:
        return None


def parse_facts(text):
    facts = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if not parts:
            continue
        kind = parts[0].lower()
        if kind == "member" and len(parts) >= 2 and parts[1]:
            facts.append({
                "kind": "member",
                "name": parts[1],
                "born": parts[2] if len(parts) > 2 and parts[2] else None,
                "place": parts[3] if len(parts) > 3 and parts[3] else None,
            })
        elif kind == "edge" and len(parts) >= 3 and parts[1] and parts[2]:
            facts.append({"kind": "edge", "parent": parts[1], "child": parts[2]})
    return facts


def extract_facts(answer, router=None):
    if router is None:
        router = build_router()
    try:
        name, text = ask(router, [
            {"role": "system", "content": EXTRACT_SYSTEM},
            {"role": "user", "content": answer},
        ])
        return name, parse_facts(text)
    except Exception:
        return None, []


def build_restore_chain(photo, out_dir, which_fn=None):
    which_fn = which_fn or shutil.which
    tools = ("gfpgan", "realesrgan-ncnn-vulkan", "magick")
    found = {t: bool(which_fn(t)) for t in tools}
    steps = []
    if found["gfpgan"]:
        out = os.path.join(out_dir, "01_gfpgan")
        steps.append('gfpgan -i "{photo}" -o "{out}" --upscale 2'
                     .format(photo=photo, out=out))
        prev = os.path.join(out, "restored.png")
    else:
        prev = photo
    if found["realesrgan-ncnn-vulkan"]:
        out = os.path.join(out_dir, "02_esrgan")
        steps.append('realesrgan-ncnn-vulkan -i "{prev}" -o "{out}" -n realesrgan-x4plus'
                     .format(prev=prev, out=out))
        prev = os.path.join(out, "enhanced.png")
    if found["magick"]:
        final = os.path.join(out_dir, "final.jpg")
        steps.append('magick "{prev}" -auto-level -unsharp 0x1 "{final}"'
                     .format(prev=prev, final=final))
    missing = [t for t in tools if not found[t]]
    return {"tools": found, "steps": steps, "missing": missing, "command": "\n".join(steps)}


def cmd_member_add(args, store=None):
    store = store or FamilyStore()
    members = store.load_members()
    try:
        member = add_member(members, args.name, born=args.born, place=args.place,
                            parents=args.parent)
    except ValueError as e:
        print("error: %s" % e)
        return 1
    store.save_members(members)
    print("added member: %s" % member["name"])
    if member["parents"]:
        print("  parents: " + ", ".join(member["parents"]))
    return 0


def cmd_member_list(args, store=None):
    store = store or FamilyStore()
    members = store.load_members()
    if args.json:
        print(json.dumps(list(members.values()), indent=2))
        return 0
    if not members:
        print("(no members)")
        return 0
    for name, m in members.items():
        born = m.get("born") or "?"
        place = m.get("place") or "?"
        print("%s  (born %s, %s)" % (name, born, place))
    return 0


def cmd_member_show(args, store=None):
    store = store or FamilyStore()
    members = store.load_members()
    member = members.get(args.name)
    if not member:
        print("unknown member: %s" % args.name)
        return 1
    print("name:     " + member["name"])
    print("born:     " + (member.get("born") or "unknown"))
    print("place:    " + (member.get("place") or "unknown"))
    print("parents:  " + (", ".join(member["parents"]) if member["parents"] else "unknown"))
    print("children: " + (", ".join(member["children"]) if member["children"] else "none"))
    return 0


def cmd_tree(args, store=None):
    store = store or FamilyStore()
    members = store.load_members()
    if args.format == "json":
        print(json.dumps(render_json(members), indent=2))
    else:
        print(render_ascii(members) or "(no members)")
    return 0


def cmd_export_gedcom(args, store=None):
    store = store or FamilyStore()
    members = store.load_members()
    out = Path(args.file) if args.file else store.root / "out.ged"
    out.write_text(gedcom(members), encoding="utf-8")
    print("wrote %s (%d members)" % (out, len(members)))
    return 0


def cmd_restore(args, which_fn=None):
    chain = build_restore_chain(args.photo, args.out, which_fn=which_fn)
    if not chain["steps"]:
        print("No restoration tool found. Install one of:")
        print("  GFPGAN:       pip install gfpgan")
        print("  Real-ESRGAN:  https://github.com/xinntao/Real-ESRGAN")
        print("  ImageMagick:  https://imagemagick.org  (magick on PATH)")
        return 1
    print("Restore chain:")
    for step in chain["steps"]:
        print("  " + step)
    if chain["missing"]:
        print("skipping (not installed): " + ", ".join(chain["missing"]))
    if args.run:
        for step in chain["steps"]:
            subprocess.run(step, shell=True, check=True)
        print("done -> " + args.out)
    return 0


def cmd_ocr(args, which_fn=None, router=None):
    which_fn = which_fn or shutil.which
    if not which_fn("tesseract"):
        print("tesseract not found. Install one of:")
        print("  Windows:  choco install tesseract")
        print("  macOS:    brew install tesseract")
        print("  Debian:   sudo apt install tesseract-ocr")
        return 1
    text = None
    if args.run:
        proc = subprocess.run(["tesseract", args.doc, "stdout"],
                              capture_output=True, text=True)
        text = proc.stdout.strip()
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print("ocr text written to " + args.out)
        else:
            print(text)
    else:
        print('Would run: tesseract "%s" stdout' % args.doc)
    if args.llm:
        if text is None:
            proc = subprocess.run(["tesseract", args.doc, "stdout"],
                                  capture_output=True, text=True)
            text = proc.stdout.strip()
        cleaned = clean_notes(text, router=router)
        if cleaned is None:
            print("LLM unavailable - raw OCR text above; add facts manually via:")
            print('  genealogy.py member add --name "..." --born YYYY --place "..."')
        else:
            print("Cleaned notes:")
            print(cleaned)
    return 0


def cmd_interview(args, store=None, router=None):
    store = store or FamilyStore()
    if router is None:
        router = build_router()
    question = args.q
    if not question:
        try:
            name, q = ask(router, [
                {"role": "system", "content": "You are a genealogy interviewer. "
                                              "Ask one question at a time about family "
                                              "members, birth years, places and "
                                              "relationships."},
                {"role": "user", "content": "Ask the next question for building a "
                                            "family tree."},
            ], max_tokens=200)
            if q:
                question = q.strip()
        except Exception:
            question = None
    if not question:
        question = SAMPLE_QUESTIONS[0]
    print("Q: " + question)

    def queue_facts(answer):
        name, facts = extract_facts(answer, router=router)
        if not facts:
            print("LLM unavailable - no facts extracted. Try:")
            for s in SAMPLE_QUESTIONS:
                print("  " + s)
            print('  Then add manually: genealogy.py member add --name "Name" '
                  '--born YYYY --place "Place"')
            return 1
        pending = store.load_pending()
        pending.extend(facts)
        store.save_pending(pending)
        print("[via %s] queued %d fact(s) into pending.json" % (name, len(facts)))
        return 0

    if args.answer is not None:
        return queue_facts(args.answer)
    while True:
        try:
            answer = input("A: ")
        except EOFError:
            break
        if not answer.strip():
            break
        queue_facts(answer)
    return 0


def cmd_import_pending(args, store=None):
    store = store or FamilyStore()
    pending = store.load_pending()
    members = store.load_members()
    committed = 0
    failed = 0
    remaining = []
    for fact in pending:
        try:
            kind = fact.get("kind")
            if kind == "member":
                add_member(members, fact.get("name", ""), born=fact.get("born"),
                           place=fact.get("place"))
            elif kind == "edge":
                link(members, fact.get("parent", ""), fact.get("child", ""))
            else:
                raise ValueError("unknown fact kind: %s" % fact)
            committed += 1
        except (ValueError, KeyError) as e:
            failed += 1
            print("skipping invalid fact: %s" % e)
            remaining.append(fact)
    store.save_members(members)
    store.save_pending(remaining)
    print("committed %d fact(s), skipped %d, %d still pending"
          % (committed, failed, len(remaining)))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="genealogy", description=__doc__)
    parser.add_argument("--store", help="family data directory "
                                        "(default %s, env FAMILY_STORE)" % DEFAULT_STORE)
    sub = parser.add_subparsers(dest="cmd", required=True)

    pmember = sub.add_parser("member", help="manage people")
    msub = pmember.add_subparsers(dest="member_cmd", required=True)
    pa = msub.add_parser("add", help="add a person")
    pa.add_argument("--name", required=True)
    pa.add_argument("--born", help="birth year YYYY")
    pa.add_argument("--place", help="birth place")
    pa.add_argument("--parent", action="append", help="name of a parent")
    pl = msub.add_parser("list", help="list people")
    pl.add_argument("--json", action="store_true")
    ps = msub.add_parser("show", help="show a person")
    ps.add_argument("name")

    ptree = sub.add_parser("tree", help="render family tree")
    ptree.add_argument("--format", choices=["ascii", "json"], default="ascii")

    pged = sub.add_parser("export-gedcom", help="write GEDCOM 5.5 file")
    pged.add_argument("--file", help="output path (default <store>/out.ged)")

    prestore = sub.add_parser("restore", help="plan photo restoration chain")
    prestore.add_argument("photo")
    prestore.add_argument("--out", required=True, help="output directory")
    prestore.add_argument("--run", action="store_true", help="execute the chain")

    pocr = sub.add_parser("ocr", help="OCR a document with tesseract")
    pocr.add_argument("doc")
    pocr.add_argument("--out", help="write OCR text to this file")
    pocr.add_argument("--run", action="store_true", help="run tesseract now")
    pocr.add_argument("--llm", action="store_true", help="clean raw OCR via LLM")

    pint = sub.add_parser("interview", help="build the tree from conversation")
    pint.add_argument("--q", help="question to ask")
    pint.add_argument("--answer", help="non-interactive: one round with this answer")

    sub.add_parser("import-pending", help="commit queued pending facts")

    args = parser.parse_args(argv)

    def make_store():
        return FamilyStore(args.store) if getattr(args, "store", None) else FamilyStore()

    if args.cmd == "member":
        if args.member_cmd == "add":
            return cmd_member_add(args, store=make_store())
        if args.member_cmd == "list":
            return cmd_member_list(args, store=make_store())
        if args.member_cmd == "show":
            return cmd_member_show(args, store=make_store())
    if args.cmd == "tree":
        return cmd_tree(args, store=make_store())
    if args.cmd == "export-gedcom":
        return cmd_export_gedcom(args, store=make_store())
    if args.cmd == "restore":
        return cmd_restore(args)
    if args.cmd == "ocr":
        return cmd_ocr(args)
    if args.cmd == "interview":
        return cmd_interview(args, store=make_store())
    if args.cmd == "import-pending":
        return cmd_import_pending(args, store=make_store())
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
