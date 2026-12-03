"""Split whole provenance groups before creating overlapping windows."""

import numpy as np


def leakage_safe_split(records_manifest, train_ratio=0.7, val_ratio=0.15, test_ratio=0.15,
                       random_seed=42, *, group_by="recording_id"):
    """Keep each recording and each selected provenance ID in one split.

    group_by accepts one field or a sequence of fields drawn from recording_id,
    motor_id, setup_id and session_id. IDs must be globally scoped within each
    field. If a row links two groups, their combined group stays together.
    Ratios apply to groups, so small manifests can produce empty splits.
    """
    ratios = np.asarray([train_ratio, val_ratio, test_ratio], dtype=float)
    if not (np.all(np.isfinite(ratios)) and np.all(ratios >= 0)
            and np.isclose(ratios.sum(), 1.0, rtol=0, atol=1e-9)):
        raise ValueError("Split ratios must be finite, nonnegative and sum to 1")

    if isinstance(group_by, str):
        fields = (group_by,)
    elif isinstance(group_by, (list, tuple)):
        fields = tuple(group_by)
    else:
        raise ValueError("group_by must be a field name or a list/tuple of field names")
    allowed = {"recording_id", "motor_id", "setup_id", "session_id"}
    if not fields or any(not isinstance(field, str) or field not in allowed for field in fields):
        raise ValueError("group_by must select recording_id, motor_id, setup_id or session_id")
    fields = tuple(dict.fromkeys(("recording_id", *fields)))
    records = list(records_manifest)

    # Join recordings that share any selected provenance ID.
    parents = list(range(len(records)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    owners = {}
    recording_ids = []
    for index, record in enumerate(records):
        for field in fields:
            value = record.get(field)
            valid_id = (isinstance(value, str) and bool(value.strip())) or (
                isinstance(value, (int, np.integer)) and not isinstance(value, bool)
            )
            if not valid_id:
                raise ValueError(f"Manifest row {index} needs a scalar {field} ID")
            owner = owners.setdefault((field, value), index)
            parents[root(index)] = root(owner)
        recording_ids.append(record["recording_id"])

    # Use the minimum recording ID per group to make assignment input-order independent.
    group_keys = {}
    for index, recording_id in enumerate(recording_ids):
        key = (isinstance(recording_id, str), recording_id)
        group = root(index)
        group_keys[group] = min(key, group_keys.get(group, key))
    groups = sorted(group_keys, key=group_keys.get)
    np.random.RandomState(random_seed).shuffle(groups)

    quotas = len(groups) * ratios / ratios.sum()
    counts = np.floor(quotas).astype(int)
    remainder = len(groups) - counts.sum()
    counts[np.argsort(-(quotas - counts), kind="stable")[:remainder]] += 1
    assignment = {}
    start = 0
    for split_index, count in enumerate(counts):
        assignment.update((group, split_index) for group in groups[start:start + count])
        start += count

    splits = ([], [], [])
    for index, record in enumerate(records):
        splits[assignment[root(index)]].append(record)
    return splits
