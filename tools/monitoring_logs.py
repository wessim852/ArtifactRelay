"""Measure loss by sequence number, independently of the application log stream."""
import subprocess

from failure_checks import MIB

# Each write is one newline-terminated record, smaller than Docker's line limit.
PRODUCER = """
import os, sys, time
count, delay = int(sys.argv[1]), float(sys.argv[2])
for i in range(count):
    line = (f'{i:08d} ' + 'x' * 1890 + '\\n').encode()
    assert os.write(1, line) == 1900
    if delay and i % 25 == 0:
        time.sleep(delay)
time.sleep(.3)
os.write(1, b'end\\n')
"""


def logs(campaign, count, delay):
    name = campaign.name + "-logs"
    campaign.compose("run", "-d", "--no-deps", "--pull", "never", "--name", name,
                     "--entrypoint", "python", "harness", "-c", PRODUCER, count, delay)
    try:
        campaign.inspect(name, "harness")
        assert campaign.docker("wait", name).strip() == "0"
        command = ["rtk", "proxy", "docker", "logs", name]
        report = {"argv": command, "produced": count, "bytes": 0, "lost_inside": 0}
        campaign.record["commands"].append(report)
        previous = None
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            for line in proc.stdout:
                report["bytes"] += len(line)
                assert report["bytes"] < 10 * MIB
                if line == b"end\n":
                    report["end"] = True
                    continue
                assert len(line) == 1900
                i = int(line[:8])
                if previous is None:
                    report["first"] = i
                else:
                    assert i > previous
                    report["lost_inside"] += i - previous - 1
                previous = i
            assert proc.wait(timeout=10) == 0
        report["last"] = previous
        assert report["end"] and previous is not None
        report["lost_tail"] = count - previous - 1
        return report
    finally:
        campaign.docker("rm", "-f", name)
