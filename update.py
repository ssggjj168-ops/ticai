# 每天自动从中国体彩官网抓取开奖号码，写入 data.json
import json, os, sys, time, datetime
from curl_cffi import requests as cffi_requests

GAMES = {
    "dlt": {"no": "85",     "rng": [(1, 35)] * 5 + [(1, 12)] * 2},
    "qxc": {"no": "04",     "rng": [(0, 9)] * 6 + [(0, 14)]},
    "pl3": {"no": "35",     "rng": [(0, 9)] * 3},
    "pl5": {"no": "350133", "rng": [(0, 9)] * 5},
}
URL = ("https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
       "?gameNo={no}&provinceId=0&pageSize={ps}&isVerify=1&pageNo=1")
HEAD = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://www.lottery.gov.cn/",
    "Origin": "https://www.lottery.gov.cn",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
KEEP = 200  # 每个玩法最多保留多少期


def fetch(no, ps):
    last = None
    url = URL.format(no=no, ps=ps)
    for k in range(3):
        try:
            r = cffi_requests.get(url, headers=HEAD, impersonate="chrome124", timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last = e
            time.sleep(3 * (k + 1))
    raise RuntimeError("请求失败：%s" % last)


def parse(js, rng):
    items = js["value"]["list"]
    out = []
    for it in items:
        issue = str(it["lotteryDrawNum"]).strip()
        nums = [int(x) for x in str(it["lotteryDrawResult"]).split()]
        if len(nums) != len(rng):
            continue
        if any(not (a <= v <= b) for v, (a, b) in zip(nums, rng)):
            continue
        out.append({"i": issue, "n": nums})
    return out


def main():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
    try:
        old = json.load(open(path, encoding="utf-8"))
    except Exception:
        old = {}
    games = old.get("games", {})
    ok = 0
    for gk, g in GAMES.items():
        try:
            rows = parse(fetch(g["no"], 100), g["rng"])
            if not rows:
                raise RuntimeError("官网返回的数据为空或格式变了")
            merged = {r["i"]: r for r in games.get(gk, [])}
            for r in rows:
                merged[r["i"]] = r
            lst = sorted(merged.values(), key=lambda r: int(r["i"]))[-KEEP:]
            games[gk] = lst
            print("OK  %s 共%d期，最新第%s期 %s" % (gk, len(lst), lst[-1]["i"], lst[-1]["n"]))
            ok += 1
        except Exception as e:
            print("失败 %s：%s" % (gk, e))
    if ok == 0:
        print("四个玩法都没抓到，data.json 保持不变")
        sys.exit(1)
    cst = datetime.timezone(datetime.timedelta(hours=8))
    out = {"updated": datetime.datetime.now(cst).strftime("%Y-%m-%d %H:%M"), "games": games}
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    if ok < len(GAMES):
        sys.exit(1)


if __name__ == "__main__":
    main()
