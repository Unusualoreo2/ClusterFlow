"""sacct exports from other sites and Slurm versions (v0.39 spec): unit suffixes without --units=M, old ReqMem
'c'/'n' suffixes, duration forms, JobID forms, state suffixes, layout variants (column order, -p vs -P, CRLF,
BOM, blank lines, Slurm warning lines)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import analysis as a  # noqa: E402

H = "JobID|JobName|User|State|Elapsed|Timelimit|AllocCPUS|TotalCPU|ReqMem|MaxRSS\n"
BASE = ("1|a|u|COMPLETED|01:00:00|02:00:00|4|02:00:00|4000Mc|\n"
        "1.batch|batch|u|COMPLETED|01:00:00||4|02:00:00||8000M\n")


def one(text):
    jobs = a.analyze(text)["jobs"]
    assert len(jobs) == 1
    return jobs[0]


def check_base(j):
    assert j["job_id"] == "1"
    assert j["cpu_efficiency"] == pytest.approx(50.0)
    assert j["req_mem_mb"] == pytest.approx(16000.0)
    assert j["memory_efficiency"] == pytest.approx(50.0)
    assert j["time_used"] == pytest.approx(50.0)


# ---- memory units ------------------------------------------------------------------------------
@pytest.mark.parametrize("text,mb", [("123456K", 123456 / 1024.0), ("1048576K", 1024.0), ("4000M", 4000.0),
                                     ("1.5G", 1536.0), ("2T", 2 * 1024 * 1024.0), ("512", 512.0), ("0", 0.0),
                                     (" 4000M", 4000.0), ("", None), (None, None)])
def test_mem_units(text, mb):
    got = a.parse_mem_mb(text)
    assert got == (pytest.approx(mb) if mb is not None else None)


@pytest.mark.parametrize("text,mb", [("4000Mc", 16000.0), ("4000Mn", 8000.0), ("16Gn", 32768.0), ("4G", 4096.0),
                                     ("0n", 0.0), ("0c", 0.0), ("", None)])
def test_req_mem_suffixes(text, mb):
    got = a.parse_req_mem(text, 4, 2)  # 4 CPUs over 2 nodes
    assert got == (pytest.approx(mb) if mb is not None else None)


def test_export_without_units_m():
    text = (H + "9|a|u|COMPLETED|1-00:00:00|2-00:00:00|4|3-00:00:00|4G|\n"
            "9.batch|b|u|COMPLETED|1-00:00:00||4|3-00:00:00||2097152K\n")
    j = one(text)
    assert j["cpu_efficiency"] == pytest.approx(75.0)
    assert j["memory_efficiency"] == pytest.approx(50.0)
    assert j["time_used"] == pytest.approx(50.0)


def test_per_cpu_reqmem_multiplies_by_cpus():
    check_base(one(H + BASE))


def test_per_node_reqmem_multi_node_is_per_node():
    text = ("JobID|State|Elapsed|AllocCPUS|TotalCPU|ReqMem|MaxRSS|NNodes\n"
            "2|COMPLETED|01:00:00|8|04:00:00|4000Mn||2\n"
            "2.0|COMPLETED|01:00:00|8|04:00:00||2000M|2\n")
    j = one(text)
    assert j["req_mem_mb"] == pytest.approx(4000.0)
    assert j["memory_efficiency"] == pytest.approx(50.0)


def test_reqmem_zero_falls_back_to_alloc_tres():
    # Bug (v0.39): old Slurm writes ReqMem '0n' for --mem=0 (all of the node's memory). The real allocation is
    # in AllocTRES mem=; it was ignored, so the job had no memory figures at all.
    hdr = "JobID|State|Elapsed|AllocCPUS|TotalCPU|ReqMem|MaxRSS|AllocTRES\n"
    for req in ("0n", "0", "0c"):
        text = (hdr + "6|COMPLETED|01:00:00|4|02:00:00|%s||cpu=4,mem=8G,node=1\n"
                      "6.batch|COMPLETED|01:00:00|4|02:00:00||1G|\n" % req)
        j = one(text)
        assert j["req_mem_mb"] == pytest.approx(8192.0), req
        assert j["memory_efficiency"] == pytest.approx(12.5), req


def test_reqmem_zero_without_tres_has_no_memory_efficiency():
    text = H + "6|a|u|COMPLETED|01:00:00|UNLIMITED|4|02:00:00|0n|\n6.batch|b|u|COMPLETED|01:00:00||4|02:00:00||1G\n"
    j = one(text)
    assert j["memory_efficiency"] is None and j["time_used"] is None


def test_empty_reqmem():
    text = H + "6|a|u|COMPLETED|01:00:00|Partition_Limit|4|02:00:00||\n6.batch|b|u|COMPLETED|01:00:00||4|02:00:00||1G\n"
    j = one(text)
    assert j["req_mem_mb"] is None and j["memory_efficiency"] is None and j["time_used"] is None


# ---- durations -----------------------------------------------------------------------------------
@pytest.mark.parametrize("text,s", [("1-02:03:04", 93784.0), ("05:06.789", 306.789), ("1-00:00:00.5", 86400.5),
                                    ("00:00:00", 0.0), ("01:00:00", 3600.0), ("3600", 3600.0),
                                    # Slurm's shorter day forms: D-HH and D-HH:MM (bug: were unreadable)
                                    ("2-00:00", 172800.0), ("1-02", 93600.0), ("1-02:30", 95400.0),
                                    ("UNLIMITED", None), ("Partition_Limit", None), ("INVALID", None), ("", None),
                                    (None, None), ("1-02:03:04:05", None), ("abc", None)])
def test_durations(text, s):
    got = a.parse_duration(text)
    assert got == (pytest.approx(s) if s is not None else None)


def test_mmss_millis_and_empty_elapsed():
    text = H + "9|a|u|COMPLETED|10:00.500|20:00|1|05:00.250|4G|\n9.batch|b|u|COMPLETED|10:00.500||1|05:00.250||0\n"
    j = one(text)
    assert j["cpu_efficiency"] == pytest.approx(300.25 / 600.5 * 100)
    text = H + "9|a|u|COMPLETED||INVALID|1||4G|\n"
    j = one(text)
    assert j["cpu_efficiency"] is None and j["time_used"] is None


# ---- JobID forms --------------------------------------------------------------------------------
def test_heterogeneous_job_components():
    text = (H + "3+0|a|u|COMPLETED|01:00:00|02:00:00|4|02:00:00|4G|\n"
                "3+0.batch|batch|u|COMPLETED|01:00:00||4|02:00:00||1G\n"
                "3+1|a|u|COMPLETED|01:00:00|02:00:00|2|01:00:00|2G|\n"
                "3+1.0|x|u|COMPLETED|01:00:00||2|01:00:00||1G\n")
    jobs = {j["job_id"]: j for j in a.analyze(text)["jobs"]}
    assert sorted(jobs) == ["3+0", "3+1"]
    assert jobs["3+0"]["memory_efficiency"] == pytest.approx(25.0)
    assert jobs["3+1"]["memory_efficiency"] == pytest.approx(50.0)


def test_array_pending_range_and_steps():
    text = (H + "4_[1-5%2]|a|u|PENDING|00:00:00|02:00:00|4|00:00:00|4G|\n"
                "4_6|a|u|COMPLETED|01:00:00|02:00:00|4|02:00:00|4G|\n"
                "4_6.batch|batch|u|COMPLETED|01:00:00||4|02:00:00||1G\n"
                "4_6.extern|extern|u|COMPLETED|01:00:00||4|00:00:00||1M\n"
                "4_6.interactive|i|u|COMPLETED|01:00:00||4|00:00:00||3G\n"
                "4_6.0|x|u|COMPLETED|01:00:00||4|00:00:00||2G\n")
    r = a.analyze(text)
    assert r["skipped"] == 1
    assert [j["job_id"] for j in r["jobs"]] == ["4_6"]
    assert r["jobs"][0]["memory_efficiency"] == pytest.approx(75.0)


def test_steps_before_parent():
    text = H + "7.batch|b|u|COMPLETED|01:00:00||4|02:00:00||1G\n7|a|u|COMPLETED|01:00:00|02:00:00|4|02:00:00|4G|\n"
    assert one(text)["memory_efficiency"] == pytest.approx(25.0)


# ---- states ---------------------------------------------------------------------------------------
def _state_text(st):
    return H + "5|a|u|%s|01:00:00|02:00:00|4|02:00:00|4G|\n5.batch|batch|u|%s|01:00:00||4|02:00:00||1G\n" % (st, st)


def test_cancelled_by_uid():
    j = one(H + "2|a|u|CANCELLED by 12345|01:00:00|02:00:00|4|02:00:00|4000Mn|\n"
                "2.0|x|u|CANCELLED|01:00:00||4|02:00:00||1G\n")
    assert j["state"].startswith("CANCELLED")
    outcomes, _ = a.summarize_outcomes(a.analyze(_state_text("CANCELLED by 12345"))["jobs"])
    assert outcomes["cancelled"] == 1


@pytest.mark.parametrize("st", ["NODE_FAIL", "PREEMPTED", "BOOT_FAIL"])
def test_system_ended_states(st):
    r = a.analyze(_state_text(st))
    assert len(r["jobs"]) == 1 and r["jobs"][0]["system_ended"]


@pytest.mark.parametrize("st", ["COMPLETED", "FAILED", "OUT_OF_MEMORY", "TIMEOUT", "DEADLINE"])
def test_finished_states_analysed(st):
    j = one(_state_text(st))
    assert j["state"] == st and j["cpu_efficiency"] == pytest.approx(50.0) and not j["system_ended"]


def test_requeued_is_skipped():
    r = a.analyze(_state_text("REQUEUED"))
    assert r["jobs"] == [] and r["skipped"] == 1


# ---- layout -----------------------------------------------------------------------------------------
def test_bom_crlf_trailing_pipe_blank_lines():
    check_base(one("﻿" + H + BASE))
    check_base(one((H + BASE).replace("\n", "\r\n")))
    check_base(one((H + BASE).replace("\n", "|\n")))           # sacct -p (--parsable) ends lines with '|'
    check_base(one((H + BASE).replace("\n", "|\r\n")))
    check_base(one("\n\n" + H.replace("\n", "\n\n") + BASE.replace("\n", "\n\n") + "\n"))


def test_columns_reordered_and_unknown_columns():
    text = ("State|MaxRSS|Foo|JobID|ReqMem|Elapsed|TotalCPU|AllocCPUS|Bar\n"
            "COMPLETED||x|7|4G|01:00:00|02:00:00|4|y\n"
            "COMPLETED|1G|x|7.batch||01:00:00|02:00:00|4|y\n")
    r = a.analyze(text)
    j = r["jobs"][0]
    assert j["cpu_efficiency"] == pytest.approx(50.0) and j["memory_efficiency"] == pytest.approx(25.0)
    assert any(w.startswith("Timelimit column missing") for w in r["warnings"])


def test_minimal_columns():
    r = a.analyze("JobID|State\n8|COMPLETED\n")
    assert len(r["jobs"]) == 1 and r["jobs"][0]["cpu_efficiency"] is None


@pytest.mark.parametrize("msg", ["sacct: warning: Conflicting options, ignoring -S",
                                 "sacct: error: slurmdbd: Getting response to message type: DBD_GET_JOBS_COND",
                                 "sacct: fatal: Problem talking to the database",
                                 "error: Unable to resolve host",
                                 "﻿sacct: warning: x"])
def test_slurm_message_lines_are_ignored(msg):
    # Bug (v0.39): with 2>&1 or a paste, a Slurm message before the header was taken as the header (the export was
    # refused as fixed-width), and one after it became a fake job named after the message.
    check_base(one(msg + "\n" + H + BASE))
    check_base(one(H + BASE + msg + "\n"))
    check_base(one(H + "1|a|u|COMPLETED|01:00:00|02:00:00|4|02:00:00|4000Mc|\n" + msg + "\r\n"
                   + "1.batch|batch|u|COMPLETED|01:00:00||4|02:00:00||8000M\n"))


def test_slurm_message_before_header_only_export():
    with pytest.raises(ValueError) as e:
        a.analyze("sacct: warning: x\n" + H)
    assert "No jobs" in str(e.value)


def test_fixed_width_still_refused():
    text = ("JobID    JobName  State\n------------ -------- ----------\n"
            "123      test     COMPLETED\n")
    with pytest.raises(ValueError) as e:
        a.analyze(text)
    assert "fixed-width" in str(e.value)
