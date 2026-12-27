from unittest.mock import patch
import server
from pathlib import Path
models=["c65","cx65","m65","s65","sl65","sk65","cx70","c75","cx75","m75","me75"]
for name in models:
 p=server.BOARDS_DIR/("siemens-"+name+".toml")
 if not p.exists():continue
 b=server.board_info(p)
 print(name, len(b["available_phone_keys"]),b["end_mode"],flush=True)
 assert "center" in b["available_phone_keys"] and "send" in b["available_phone_keys"]
cx=server.board_info(server.BOARDS_DIR/"siemens-cx70.toml")
assert cx["has_end_call"] and cx["peripheral_keys"]["END_KEY"]=="END_CALL"
# Work on a fresh mock manager only; never send a real key to the user's active phone.
e=server.EmulatorManager();e.config={"board_info":cx}
with patch.object(e,"_alive",return_value=True),patch.object(e.qmp,"command") as q:
 r=e.key("end",True);assert r["qcode"]=="f4" and r["fallback"] is None
 r=e.key("end",False);assert r["qcode"]=="f4"
 assert q.call_count==2
 assert q.call_args_list[0].args[1]["events"][0]["data"]["down"] is True
 assert q.call_args_list[1].args[1]["events"][0]["data"]["down"] is False
print("CX70 native END_CALL F4 down/up, mock QMP: PASS",flush=True)

