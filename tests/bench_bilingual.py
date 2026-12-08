"""Run with python -m tests.bench_bilingual (NANQI_AI_DIR points to installed model)."""
import ctypes
import json
import time
from datetime import date, timedelta
from nanqi.llm import get_manager
from nanqi import schedule_extract
from unittest.mock import patch

# Columns: Chinese input, English input, relative day, expected time, and respective titles.
CASES = """
我在今天晚上九点钟要去洛杉矶开会|I have a meeting in Los Angeles tonight at 9.|0|21:00|洛杉矶 · 会议|Los Angeles · Meeting
明晚和张老师讨论论文第三章|Discuss Chapter 3 of my thesis with Professor Zhang tomorrow evening.|1||和张老师讨论论文第三章|Discuss Chapter 3 of my thesis with Professor Zhang
今天中午十二点吃饭|Lunch today at noon|0|12:00|吃饭|Lunch
明天凌晨零点交稿|Submit draft tomorrow at midnight|1|00:00|交稿|Submit draft
后天下午三点半看展|Visit the gallery day after tomorrow at 3:30 pm|2|15:30|看展|Visit the gallery
明天上午九点半答辩|Defense tomorrow at 9:30 am|1|09:30|答辩|Defense
今天21:00检查日志|Check logs today at 21:00|0|21:00|检查日志|Check logs
今天晚上九点复盘|Review today at 9 pm|0|21:00|复盘|Review
明天早上七点跑步|Run tomorrow at 7 am|1|07:00|跑步|Run
今天下午两点听讲座|Attend seminar today at 2 pm|0|14:00|听讲座|Attend seminar
今天上午十点面试|Interview today at 10 am|0|10:00|面试|Interview
明天中午十二点半吃午饭|Lunch tomorrow at 12:30 pm|1|12:30|吃午饭|Lunch
大后天上午八点体检|Health check 2027-01-03 at 8 am|3|08:00|体检|Health check
今晚八点看电影|Watch a film tonight at 8|0|20:00|看电影|Watch a film
明晚七点见朋友|Meet friends tomorrow evening at 7|1|19:00|见朋友|Meet friends
明天13:45取快递|Collect parcel tomorrow at 13:45|1|13:45|取快递|Collect parcel
今天上午八点十五分背单词|Study vocabulary today at 8:15 am|0|08:15|背单词|Study vocabulary
今天下午四点四十分游泳|Swim today at 4:40 pm|0|16:40|游泳|Swim
明天09:05查邮件|Check email tomorrow at 09:05|1|09:05|查邮件|Check email
今天凌晨一点备份|Backup today at 1 am|0|01:00|备份|Backup
明早八点钟送文件|Deliver papers tomorrow morning at 8|1|08:00|送文件|Deliver papers
后天中午十二点领奖|Collect prize day after tomorrow at noon|2|12:00|领奖|Collect prize
明天下午五点接小王|Pick up Wang tomorrow at 5 pm|1|17:00|接小王|Pick up Wang
今天19:30整理照片|Sort photos today at 19:30|0|19:30|整理照片|Sort photos
明晚和李老师讨论实验一|Discuss experiment 1 with Dr Li tomorrow evening|1||和李老师讨论实验一|Discuss experiment 1 with Dr Li
今天联系编辑|Contact editor today|0||联系编辑|Contact editor
明天商量预算|Discuss budget tomorrow|1||商量预算|Discuss budget
明天上午整理笔记|Organize notes tomorrow morning|1||整理笔记|Organize notes
今天下午排练|Rehearse this afternoon today|0||排练|Rehearse
后天核对合同|Check contract day after tomorrow|2||核对合同|Check contract
明晚参加读书会|Join book club tomorrow evening|1||参加读书会|Join book club
今晚写摘要|Write abstract tonight|0||写摘要|Write abstract
今天去北京开会|Meeting in Beijing today|0||北京 · 会议|Beijing · Meeting
明天去上海开会|Meeting in Shanghai tomorrow|1||上海 · 会议|Shanghai · Meeting
明天晚上九点去成都开会|Meeting in Chengdu tomorrow at 9 pm|1|21:00|成都 · 会议|Chengdu · Meeting
明天下午三点与Alex讨论设计|Discuss design with Alex tomorrow at 3 pm|1|15:00|与Alex讨论设计|Discuss design with Alex
今天上午九点检查报告第2章|Check chapter 2 today at 9 am|0|09:00|检查报告第2章|Check chapter 2
后天10:20接机|Airport pickup day after tomorrow at 10:20|2|10:20|接机|Airport pickup
明天23:59提交作业|Submit homework tomorrow at 23:59|1|23:59|提交作业|Submit homework
今天16:00预约牙医|Book dentist today at 16:00|0|16:00|预约牙医|Book dentist
明天早上六点半乘车|Catch bus tomorrow at 6:30 am|1|06:30|乘车|Catch bus
今天中午十二点取餐|Collect lunch today at 12 pm|0|12:00|取餐|Collect lunch
明天凌晨零点更新系统|Update system tomorrow at 12 am|1|00:00|更新系统|Update system
今天下午一点半练琴|Practice piano today at 1:30 pm|0|13:30|练琴|Practice piano
后天早上十点领票|Collect tickets day after tomorrow at 10 am|2|10:00|领票|Collect tickets
明晚和王医生讨论报告|Discuss results with Dr Wang tomorrow evening|1||和王医生讨论报告|Discuss results with Dr Wang
今天上午九点和Sam讨论第4章|Discuss Chapter 4 with Sam today at 9 am|0|09:00|和Sam讨论第4章|Discuss Chapter 4 with Sam
明天17:15接孩子|Pick up kids tomorrow at 17:15|1|17:15|接孩子|Pick up kids
后天下午两点半修车|Car service day after tomorrow at 2:30 pm|2|14:30|修车|Car service
今晚十点读论文|Read paper tonight at 10|0|22:00|读论文|Read paper
""".strip().splitlines()


def working_set(process):
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (k, ctypes.c_size_t) for k in ("peak", "current", "a", "b", "c", "d", "e", "f")]
    counters = Counters()
    if not ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(int(process._handle)),
                                                   ctypes.byref(counters), ctypes.sizeof(counters)):
        raise ctypes.WinError()
    return round(counters.peak / 2**20, 1)


def main():
    m = get_manager()
    fixed = date(2026, 12, 31)
    resolve = schedule_extract.resolve
    counts = [0, 0]
    with patch.object(schedule_extract, "resolve", lambda raw, text: resolve(raw, text, fixed)):
        for row in CASES:
            zh, en, days, at, ztitle, etitle = row.split("|")
            for i, (source, title) in enumerate(((zh, ztitle), (en, etitle))):
                begin = time.perf_counter()
                m.request_parse(source, [])
                while (job := m.status()["job"])["state"] == "running":
                    time.sleep(.025)
                if job["error"]:
                    raise RuntimeError(job["error"])
                r = job["result"]
                ok = (r["title"], r["date"], r["time"]) == (title, str(fixed + timedelta(days=int(days))), at or None)
                if not at:
                    ok = ok and bool(r["timeQuestion"])
                counts[i] += int(ok)
                print(json.dumps([source, ok, r, round(time.perf_counter()-begin,3)], ensure_ascii=False), flush=True)
    proc = m._server
    print("scores, peak MiB:", counts, working_set(proc), flush=True)
    proc.wait(timeout=130)
    print("idle release confirmed; inference process working set 0 MiB", flush=True)


if __name__ == "__main__":
    main()
