"""Evidence-bound decision support; no disposition or action authorization."""
from __future__ import annotations

from fractions import Fraction
from pathlib import PureWindowsPath
import ntpath
import os
import re
import hashlib
from statistics import median

_SHA = re.compile(r"[0-9a-f]{64}")


def _result(state, **fields):
    return dict(state=state, authorization="UNAPPROVED", **fields)


def _trusted(row, refs):
    return bool(isinstance(row.get("evidence_ref"), str) and row["evidence_ref"] and row["evidence_ref"] in refs)


def _integer(value):
    return type(value) is int and value >= 0


def _digest(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def duplicate_review(left, right, *, verified_refs=()):
    """Assess content equivalence and independent allocation separately."""
    if left.get("evidence_ref") == right.get("evidence_ref") or not all(_trusted(row, verified_refs) and _digest(row.get("sha256"))
               and _integer(row.get("size")) for row in (left, right)):
        return _result("ABSTAIN_EVIDENCE")
    if (left["sha256"], left["size"]) != (right["sha256"], right["size"]):
        return _result("DISTINCT_CONTENT")
    ids = [(row.get("volume_id"), row.get("file_id")) for row in (left, right)]
    if not all(all(identity) for identity in ids):
        return _result("EQUAL_CONTENT_ALLOCATION_UNKNOWN")
    if ids[0] == ids[1]:
        return _result("SAME_FILE_ID_NOT_REDUNDANT_COPY")
    if not all(type(row.get("link_count")) is int and row["link_count"] == 1 and row.get("special") is False for row in (left, right)):
        return _result("EQUAL_CONTENT_ALLOCATION_UNKNOWN")
    return _result("EQUIVALENT_INDEPENDENT_COPY_REVIEW", ownership_required=True)


def _reserved(name):
    checker = getattr(ntpath, "isreserved", None)
    return checker(name) if checker else PureWindowsPath(name).is_reserved()


def _members(manifest):
    result = {}
    for row in manifest["members"]:
        name = row["name"]
        parts = name.split("/")
        if (not name or "\\" in name or PureWindowsPath(name).drive
                or any(not p or p in {".", ".."} or p.endswith((".", " "))
                       or any(ord(c) < 32 or c in '<>:"|?*' for c in p) or _reserved(p) for p in parts)
                or row.get("kind") != "file" or not _digest(row.get("sha256"))
                or not _integer(row.get("size"))):
            raise ValueError("unsafe or incomplete member")
        key = name.casefold()
        if key in result:
            raise ValueError("ambiguous member")
        result[key] = (name, row["sha256"], row["size"])
    if any("/".join(key.split("/")[:i]) in result for key in result for i in range(1, len(key.split("/")))):
        raise ValueError("file used as parent directory")
    return result


def archive_review(archive, extracted, *, verified_refs=()):
    """Compare complete, separately observed manifests; never extract or delete."""
    if archive.get("evidence_ref") == extracted.get("evidence_ref") or not all(_trusted(row, verified_refs) and row.get("complete") is True
               for row in (archive, extracted)) or archive.get("integrity_ok") is not True:
        return _result("ABSTAIN_EVIDENCE")
    try:
        left, right = _members(archive), _members(extracted)
    except (ValueError, TypeError, KeyError, AttributeError):
        return _result("ABSTAIN_UNSAFE_MANIFEST")
    if not left or left != right:
        return _result("NOT_EQUIVALENT")
    return _result("EQUIVALENT_MEMBER_REVIEW", member_count=len(left), ownership_required=True)


def tier_review(observation, *, verified_refs=()):
    """Evaluate an owner-supported relocation proposal, never move files."""
    if not _trusted(observation, verified_refs):
        return _result("ABSTAIN_EVIDENCE")
    keys = ("bytes", "destination_total", "destination_free", "target_p95_us", "max_p95_us")
    values = [observation.get(key) for key in keys]
    if not all(_integer(value) for value in values):
        return _result("ABSTAIN_EVIDENCE")
    amount, total, free, target_latency, limit = values
    if (total <= 0 or free > total or not observation.get("source_volume_id")
            or not observation.get("destination_volume_id")
            or observation["source_volume_id"] == observation["destination_volume_id"]):
        return _result("ABSTAIN_EVIDENCE")
    if observation.get("owner_relocation_supported") is not True or observation.get("restore_tested") is not True:
        return _result("ABSTAIN_DEPENDENCY_OR_RECOVERY")
    if free - amount < (total + 4) // 5 or target_latency > limit:
        return _result("DESTINATION_DOES_NOT_MEET_POLICY")
    return _result("RELOCATION_REVIEW", projected_destination_free=free - amount)


def regeneration_cost(plan, evidence, *, rebuild_seconds, download_bytes, throughput_bytes_per_second):
    """Reuse canonical owner-action proof, not path-based regenerability."""
    if (plan.evidence_digest != evidence.digest or not evidence.fresh()
            or not plan.regeneration_digest):
        return _result("ABSTAIN_REGENERATION_PROOF")
    if not all(_integer(x) for x in (rebuild_seconds, download_bytes, throughput_bytes_per_second)) or throughput_bytes_per_second == 0:
        return _result("ABSTAIN_COST_EVIDENCE")
    seconds = Fraction(download_bytes, throughput_bytes_per_second) + rebuild_seconds
    return _result("RECOVERY_COST_ESTIMATE", seconds=float(seconds), download_bytes=download_bytes)


def preference_review(record, *, scope, revision, verified_refs=()):
    """Only exact operator choices are reusable; unknown value is never inferred."""
    if (not _trusted(record, verified_refs) or record.get("scope") != scope
            or record.get("revision") != revision or record.get("choice") not in {"KEEP", "ARCHIVE", "REVIEW"}):
        return _result("OPERATOR_VALUE_REQUIRED")
    return _result("EXACT_OPERATOR_PREFERENCE", preference=record["choice"])


def history_forecast(samples, *, verified_refs=()):
    """Same-volume, same-capacity, strictly ordered samples; median interval slope."""
    rows = list(samples)
    if (len(rows) < 3 or not all(_trusted(row, verified_refs) for row in rows)
            or len({row["evidence_ref"] for row in rows}) != len(rows)):
        return _result("ABSTAIN_HISTORY")
    if not all(isinstance(row.get("volume_id"), str) and row["volume_id"]
               and all(_integer(row.get(k)) for k in ("total", "free", "timestamp"))
               and 0 <= row["free"] <= row["total"] and row["total"] > 0 for row in rows):
        return _result("ABSTAIN_HISTORY")
    if len({(r["volume_id"], r["total"]) for r in rows}) != 1:
        return _result("ABSTAIN_VOLUME_DRIFT")
    slopes = []
    for a, b in zip(rows, rows[1:]):
        dt = b["timestamp"] - a["timestamp"]
        if dt <= 0:
            return _result("ABSTAIN_HISTORY")
        slopes.append(Fraction(a["free"] - b["free"], dt))
    rate = median(slopes)
    last = rows[-1]
    boundary = Fraction(last["total"], 10)
    seconds = 0 if last["free"] < boundary else (float((last["free"] - boundary) / rate) if rate > 0 else None)
    return _result("FORECAST_ESTIMATE", sample_count=len(rows), growth_bytes_per_day=float(rate * 86400),
                   seconds_to_critical_boundary=seconds)


MATURITY = ("OBSERVED", "CODED", "TESTED", "SHADOW_PARITY", "HOST_CERTIFIED", "CUTOVER_APPROVED")


def strangler_review(records, *, revision, verified_refs=()):
    """Require ordered independent receipts at one revision; never perform cutover."""
    reached = None
    used_refs = set()
    for step, row in zip(MATURITY, records):
        if (row.get("stage") != step or row.get("revision") != revision
                or not _trusted(row, verified_refs) or row["evidence_ref"] in used_refs or row.get("accepted") is not True
                or (step in {"HOST_CERTIFIED", "CUTOVER_APPROVED"} and row.get("independent") is not True)
                or (step == "CUTOVER_APPROVED" and (row.get("rollback_proven") is not True
                    or not row.get("approval_ref") or row["approval_ref"] not in verified_refs
                    or row["approval_ref"] in used_refs or row["approval_ref"] == row["evidence_ref"]))):
            break
        reached = step
        used_refs.add(row["evidence_ref"])
    return _result("MATURITY_PROJECTION", reached=reached, cutover_executed=False)


def operational_metrics(events, *, verified_refs=()):
    """Do not convert missing native measurements into zeros or a success rate."""
    rows = list(events)
    ids = [row["decision_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate decision")
    def total(key):
        values = [row.get(key) for row in rows]
        return sum(values) if rows and all(_integer(v) for v in values) and all(_trusted(row, verified_refs) for row in rows) else None
    reclaimed = total("verified_reclaimed_bytes")
    interactions = total("operator_interactions")
    executed, receipts = total("executed_actions"), total("verified_receipts")
    false_reclaim, candidates = total("incorrect_reclaim"), total("certified_candidates")
    if executed is not None and receipts is not None and receipts > executed:
        raise ValueError("receipts exceed executed actions")
    if candidates is not None and false_reclaim is not None and false_reclaim > candidates:
        raise ValueError("incorrect candidates exceed certified candidates")
    return dict(observed_decisions=len(rows), verified_reclaimed_bytes=reclaimed,
        operator_interactions_per_100gb=None if not reclaimed or interactions is None else interactions * 100_000_000_000 / reclaimed,
        metered_model_tokens=total("metered_model_tokens"),
        incorrect_reclaim=false_reclaim, certified_candidates=candidates,
        unauthorized_actions=total("unauthorized_actions"), executed_actions=executed,
        verified_receipts=receipts, receipt_fraction=None if not executed or receipts is None else receipts / executed)


def windows_volume_identity(root, *, kernel=None):
    """Native volume GUID observation, not drive-letter identity or disk serial."""
    import ctypes
    if kernel is None:
        if os.name != "nt":
            return _result("WINDOWS_ONLY", volume_id=None)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        from ctypes import wintypes
        kernel.GetVolumePathNameW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
        kernel.GetVolumePathNameW.restype = wintypes.BOOL
        kernel.GetDriveTypeW.argtypes = (wintypes.LPCWSTR,)
        kernel.GetDriveTypeW.restype = wintypes.UINT
        kernel.GetVolumeNameForVolumeMountPointW.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
        kernel.GetVolumeNameForVolumeMountPointW.restype = wintypes.BOOL
    mount, guid = ctypes.create_unicode_buffer(32768), ctypes.create_unicode_buffer(128)
    if not kernel.GetVolumePathNameW(str(root), mount, len(mount)):
        return _result("VOLUME_IDENTITY_UNAVAILABLE", volume_id=None)
    if kernel.GetDriveTypeW(mount.value) != 3:
        return _result("NON_FIXED_VOLUME_REFUSED", volume_id=None)
    if not kernel.GetVolumeNameForVolumeMountPointW(mount.value, guid, len(guid)):
        return _result("VOLUME_IDENTITY_UNAVAILABLE", volume_id=None)
    value = guid.value.casefold()
    if not value.startswith("\\\\?\\volume{") or not value.endswith("}\\"):
        return _result("VOLUME_IDENTITY_UNAVAILABLE", volume_id=None)
    return _result("FIXED_VOLUME_OBSERVED", volume_id=hashlib.sha256(value.encode()).hexdigest())
