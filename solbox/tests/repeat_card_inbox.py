"""임시: 고치기 전과 뒤의 시험 서버로 같은 POST 를 되풀이해 연결이 끊긴 수를 센다."""
import collections, sys, threading
from http.server import HTTPServer
from app import card_inbox
from tests import old_card_inbox as old, test_card_inbox as new

import ssl
_ctx = ssl.create_default_context()
ssl.create_default_context = lambda *a, **k: _ctx  # 부를 때마다 인증서를 읽어 느리다
N = int(sys.argv[1])
bad = {}
for name, mod in (("old", old), ("new", new), ("old2", old), ("new2", new)):
    for mode in ("ok", "401"):
        h = mod._Handler
        h.seen, h.mode = [], mode
        s = HTTPServer(("127.0.0.1", 0), h)
        t = threading.Thread(target=s.serve_forever, daemon=True); t.start()
        seen = collections.Counter()
        for _ in range(N):
            try:
                card_inbox.http_call("POST", f"http://127.0.0.1:{s.server_port}/pc/ack", new.TOKEN, {"ids": ["c_abcdefgh0001"]})
                seen["ok"] += 1
            except card_inbox.PullError as e:
                seen[str(e).encode("ascii", "ignore").decode().strip()] += 1
        s.shutdown(); s.server_close()
        print(name, mode, dict(seen), flush=True)
        if name.startswith("new"):
            bad[name, mode] = N - seen["ok" if mode == "ok" else next((k for k in seen if "401" in k), "")]
print("new failures", bad)
sys.exit(any(bad.values()))
