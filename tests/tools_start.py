"""Runs in a node's image, with the signed tools beside it, and says which would not start there.

What loads a program is asked what it finds for it, and the program itself does not run. What it does
not find is a library the image does not have, or a version newer than the one it has.
"""

import json
import os
import struct
import subprocess
import sys
import tarfile
import tempfile

NAME = "org.opencontainers.image.ref.name"

tools = tarfile.open(sys.argv[1])
members = {os.path.normpath(member.name): member for member in tools}


def read(path):
    return tools.extractfile(members[path]).read()


def blob(digest):
    return read("blobs/" + digest.replace(":", "/"))


def programs():
    """Each signed tool, by its latest version, and its program for this system."""
    for entry in json.loads(read("index.json"))["manifests"]:
        name, _, tag = entry.get("annotations", {}).get(NAME, "").rpartition(":")
        if tag == "latest":
            for layer in json.loads(blob(entry["digest"]))["layers"]:
                program = blob(layer["digest"])
                if program.startswith(b"\x7fELF"):
                    yield name.removeprefix("biochef-plugins-"), program


def has_loader(program):
    """Whether something loads it. One with all it needs inside starts anywhere."""
    (headers,), (size, count) = struct.unpack_from("<Q", program, 32), struct.unpack_from("<HH", program, 54)
    return any(struct.unpack_from("<I", program, headers + i * size) == (3,) for i in range(count))


def lacking(program, folder):
    if not has_loader(program):
        return []
    path = os.path.join(folder, "tool")
    with open(path, "wb") as file:
        file.write(program)
    os.chmod(path, 0o755)
    said = subprocess.run([path], env={"LD_TRACE_LOADED_OBJECTS": "1"}, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=60)
    found = {line.split(" (required by")[0].split(": ")[-1].strip()
             for line in (said.stdout + said.stderr).splitlines() if "not found" in line}
    if said.returncode and not found:
        found = {(said.stderr or said.stdout).strip()[:200]}
    return sorted(found)


with tempfile.TemporaryDirectory() as folder:
    found = {name: lacking(program, folder) for name, program in programs()}
json.dump({"looked": len(found), "lacks": {name: what for name, what in found.items() if what}}, sys.stdout)
