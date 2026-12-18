"""How many runs one machine carries at once: the one place placement's capacity comes from.

An EC2 Hive or an SSH machine runs every task it is given side by side on its own cores and
memory, so past a point each run makes every other run on it slower. On a 4-vCPU machine a
backend test suite that took about 6 minutes with one run took about 10 with three, while
Elastic Workers (one microVM per task, ``capacity`` None) stayed at about 4. So placement
(core/carriers/placement) passes over a machine that already holds ``capacity`` runs, and a
named machine is still used past it, its card saying so.

The rule: one run per ``RUN_VCPU`` vCPU and per ``RUN_MEMORY_GB`` GB of memory, whichever
gives fewer, and at least one. A machine whose size is not known (an EC2 type missing from
``EC2_SIZES``, an SSH machine whose install did not say) has no capacity (None): it is placed
as before, by load alone.
"""
from __future__ import annotations

import re
from typing import Any, Optional

#: vCPU one run needs: a run builds and tests in parallel, and a second run on the same two
#: cores doubles the time of both
RUN_VCPU = 2
#: memory one run needs (GB): a run's agent, its language servers and a test suite's workers
#: together; the same size as an Elastic Workers microVM's baseline
RUN_MEMORY_GB = 8

#: vCPU and memory (GiB) of each EC2 instance type a Hive may have
#: (hive/provisioner.ALLOWED_INSTANCE_TYPES; tests/test_carriers_capacity.py keeps the two equal)
EC2_SIZES: dict[str, tuple[int, int]] = {
    "m7g.medium": (1, 4), "m7g.large": (2, 8), "m7g.xlarge": (4, 16), "m7g.2xlarge": (8, 32),
    "c7g.medium": (1, 2), "c7g.large": (2, 4), "c7g.xlarge": (4, 8), "c7g.2xlarge": (8, 16),
    "t4g.medium": (2, 4), "t4g.large": (2, 8), "t4g.xlarge": (4, 16), "t4g.2xlarge": (8, 32),
}

#: what an SSH machine's install records about it (hive/ssh_provisioner: ``x86_64 · 4 vCPU ·
#: 15 GB``): its ``nproc`` and its MemTotal in whole GiB, rounded down
_SSH_DESC_RE = re.compile(r"(\d{1,4})\s*vCPU\s*·\s*(\d{1,5})\s*GB")
#: MemTotal is what the kernel left after its own reservation, about 4% under the
#: machine's size, and the install rounds it down: a 16 GB machine reports 15, a 64 GB one
#: 62. The size is estimated back from it (``_ssh_memory_gb``) so the machine gets the
#: capacity of its size
_SSH_MEMTOTAL_SHARE = 0.96


def runs_for(vcpu: int, memory_gb: float) -> int:
    """The runs a machine of *vcpu* cores and *memory_gb* GB carries at once (module rule)."""
    return max(1, min(int(vcpu) // RUN_VCPU, int(memory_gb // RUN_MEMORY_GB)))


def of_ec2(instance_type: Any) -> Optional[int]:
    """An EC2 Hive's capacity from its instance type, None for a type not in EC2_SIZES."""
    size = EC2_SIZES.get(instance_type) if isinstance(instance_type, str) else None
    return runs_for(*size) if size else None


def of_ssh(description: Any) -> Optional[int]:
    """An SSH machine's capacity from what its install recorded (``hive_instances.instance_type``),
    None when it did not say how many cores and how much memory it has."""
    m = _SSH_DESC_RE.search(description) if isinstance(description, str) else None
    if not m or int(m.group(1)) < 1 or int(m.group(2)) < 1:
        return None
    return runs_for(int(m.group(1)), _ssh_memory_gb(int(m.group(2))))


def _ssh_memory_gb(reported: int) -> int:
    """The machine's memory size from its MemTotal rounded down to whole GB (16 -> 15 -> 16)."""
    return round((reported + 0.5) / _SSH_MEMTOTAL_SHARE)


def load(open_runs: int, in_flight: int) -> int:
    """What counts against a machine's capacity: this Host's runs open on it and its
    dispatches to it in progress (``Offer.open_runs`` + ``Offer.in_flight``)."""
    return int(open_runs) + int(in_flight)


def words(open_runs: Optional[int], capacity: Optional[int]) -> Optional[str]:
    """``open/capacity`` as the card and ``hives`` show it, or None without a capacity."""
    if capacity is None or open_runs is None:
        return None
    return f"{open_runs}/{capacity}"
