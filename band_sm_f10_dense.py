"""smokedry-10 并发双请求脚本：同时送出整房停熏和单杆摘除，看互斥牌只放一路。

先起服务（uvicorn 或 docker compose），再跑：

    python band_sm_f10_dense.py

环境变量：
    SMOKE_BASE  服务根，缺省 http://127.0.0.1:14111（compose 映射时用 http://127.0.0.1:14120）
    SMOKE_RUN   房次号，缺省 R-2401

退出码：0 互斥牌守住（只有一路落笔）；1 两套处置都写上或状态对不上。
"""

import json
import os
import sys
import threading
import urllib.error
import urllib.request

BASE = os.environ.get("SMOKE_BASE", "http://127.0.0.1:14111").rstrip("/")
RUN = os.environ.get("SMOKE_RUN", "R-2401")
PATH = "/api/smoke/choices/density-band"


def call(method, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            return err.code, json.loads(raw)
        except json.JSONDecodeError:
            return err.code, {"detail": raw}


def login():
    status, body = call("POST", "/api/smoke/session/enter", {"username": "smoke01", "password": "smoke01"})
    if status != 200:
        print(f"登录失败：{status} {body}")
        sys.exit(1)
    return body["token"]


def main():
    token = login()
    barrier = threading.Barrier(2)
    results = {}

    def fire(name, payload):
        barrier.wait(timeout=10)
        results[name] = call("POST", PATH, {"run_code": RUN, **payload}, token)

    threads = [
        threading.Thread(target=fire, args=("整房停熏", {"choice": "整房停熏"})),
        threading.Thread(target=fire, args=("单杆摘除", {"choice": "单杆摘除", "rod_no": "R1C1"})),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    for name, (status, body) in sorted(results.items()):
        text = body.get("observation", {}).get("text") or body.get("detail", "")
        wrote = body.get("wrote")
        print(f"{name}: HTTP {status} wrote={wrote} {text}")

    applied = [name for name, (status, body) in results.items() if status == 200 and body.get("wrote")]
    detail_status, detail = call("GET", f"/api/smoke/kiln-runs/{RUN}", token=token)
    rods_status, rods = call("GET", f"/api/smoke/kiln-runs/{RUN}/hang-rods", token=token)
    shadow_status, shadows = call("GET", f"/api/smoke/shadow-isolates?run_code={RUN}", token=token)
    if detail_status != 200 or rods_status != 200 or shadow_status != 200:
        print("回读房次册或挂杆册失败")
        return 1

    disposition = detail.get("band_disposition")
    stopped = detail.get("phase") == "停熏"
    pulled = any(item["rod_no"] == "R1C1" for item in shadows)
    marked = sum(1 for cell in rods["cells"] if cell.get("stop_marked"))
    print(
        f"落账：处置={disposition and disposition['choice']} 阶段={detail.get('phase')} "
        f"停熏杆标记={marked} 影子匣R1C1={'有' if pulled else '无'}"
    )

    if len(applied) > 1 or (stopped and pulled):
        print("互斥牌失守：两套处置都写上")
        return 1
    if not applied and disposition is None:
        print("两路都被拒且簿上无处置，越带没有落账")
        return 1
    if not applied:
        print("两路都撞在当日已选定的互斥牌上（此前已落一笔），口径成立")
        return 0
    print(f"互斥牌守住：只有{applied[0]}落笔")
    return 0


if __name__ == "__main__":
    sys.exit(main())
