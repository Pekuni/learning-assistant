"""Reset all passwords in users.jsonl to known values for testing."""
import bcrypt
import json
from pathlib import Path

fp = Path(".nanobot/students/users.jsonl")
lines = fp.read_text(encoding="utf-8").strip().splitlines()
new_lines = []
for line in lines:
    rec = json.loads(line)
    role = rec.get("role", "student")
    plain = "teacher2026" if role == "teacher" else "rl2026"
    rec["password"] = bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()
    new_lines.append(json.dumps(rec, ensure_ascii=False))

fp.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

for line in fp.read_text(encoding="utf-8").strip().splitlines():
    rec = json.loads(line)
    role = rec.get("role", "student")
    plain = "teacher2026" if role == "teacher" else "rl2026"
    ok = bcrypt.checkpw(plain.encode(), rec["password"].encode())
    print(f"  {rec['id']} ({role}): password={plain} -> match={ok}")
