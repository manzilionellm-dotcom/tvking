#!/usr/bin/env python3
"""Independently audit the arithmetic of exported synthetic Android evidence.

No CI implementation imports, network, Android commands or APK changes.
Missing measurements remain null/blank; discrepancies abort before any output.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

SCHEMA_COMMIT = "4bc5fb9aebb74a57ce700d3826fc2a08fe03259f"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "emotion-final-delivery/android-app/ci/emotion_live_benchmark/ci-config.json"
PROFILES, VERSIONS, SCENARIOS = ("phone", "tv"), ("before", "after"), ("cold", "warm")
STATUSES = {"success", "timeout", "setup_failed", "harness_error", "observation_failed"}
CSV_FIELDS = (
    "platform", "record_type", "case_id", "version_role", "version_name", "version_code",
    "apk_sha256", "app_commit", "device_model", "android_version", "android_sdk", "abi",
    "physical_device", "codec", "network_condition", "scenario", "repetition",
    "channel_id_anonymized", "status", "failure_code", "timed_selection_executed",
    "selected_after", "focused_after", "selection_verified_recomputed",
    "cold_preselection_stream_opens", "cold_eligible_recomputed", "latency_population_eligible",
    "ttff_observed_upper_ms", "motion_confirmed_ms", "last_no_frame_capture_start_ms",
    "observation_interval_width_ms", "timing_origin", "audio_first_ms", "input_command_ms",
    "capture_count", "capture_median_ms", "timeout_seconds", "stream_opens", "overlap_refusals",
    "declared_skip_reason", "source_relative_file", "source_line",
)


class VerificationError(Exception):
    pass


def require(condition, context, reason):
    if not condition:
        raise VerificationError(context + ": " + reason)


def number(value, context, optional=False, integer=False):
    if value is None and optional:
        return None
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
            context, "finite_nonnegative_number_required")
    if integer:
        require(type(value) is int, context, "integer_required")
    return value


def equal(actual, expected, context):
    if type(actual) in (int, float) and type(expected) in (int, float):
        okay = (math.isfinite(actual) and math.isfinite(expected)
                and abs(actual - expected) <= max(1e-6, abs(expected) * 1e-10))
    else:
        okay = type(actual) is type(expected) and actual == expected
    require(okay, context, "disagrees_with_independent_recalculation")


def median(values):
    if not values:
        return None
    ordered = sorted(Decimal(str(value)) for value in values)
    half, odd = divmod(len(ordered), 2)
    return float(ordered[half] if odd else (ordered[half - 1] + ordered[half]) / 2)


def p95(values):
    return sorted(values)[(95 * len(values) + 99) // 100 - 1] if values else None


def pick(value, keys):
    return {key: value.get(key) for key in keys} if isinstance(value, dict) else None


def video(value):
    return pick(value, ("status", "failure", "timing_origin", "ttff_observed_upper_ms",
                        "motion_confirmed_ms", "timeout_seconds", "audio_first_ms"))


class Evidence:
    def __init__(self, base, profile):
        self.root, self.profile = base / profile, profile
        self.sources, self.comparisons, self.warnings = {}, 0, []

    def read(self, relative, lines=False):
        path = self.root / relative
        require(not path.is_symlink(), self.profile + "/" + relative, "symlink_not_accepted")
        if not path.is_file():
            return None
        raw = path.read_bytes()
        self.sources[self.profile + "/" + relative] = {
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        try:
            text = raw.decode("utf-8-sig")
            return ([(n, json.loads(line)) for n, line in enumerate(text.splitlines(), 1)
                     if line.strip()] if lines else json.loads(text))
        except (UnicodeError, ValueError):
            raise VerificationError(self.profile + "/" + relative + ": invalid_or_truncated_json") from None

    def compare(self, actual, expected, context):
        equal(actual, expected, self.profile + "/" + context)
        self.comparisons += 1


def environment(e, config, raw_present):
    env = e.read("startup/environment.json")
    require(not raw_present or isinstance(env, dict), e.profile, "raw_rows_without_environment")
    if env is None:
        return None
    e.compare(env.get("profile"), e.profile, "environment/profile")
    e.compare(env.get("physicalDevice"), False, "environment/physicalDevice")
    versions = {x.get("id"): x for x in env.get("versions", [])}
    equal(set(versions), set(VERSIONS), e.profile + "/environment/versions")
    for role, configured in (("before", "baseline"), ("after", "candidate")):
        for field, key in (("version", "version_name"), ("code", "version_code"),
                           ("sha256", "apk_sha256"), ("app_commit", "app_commit")):
            e.compare(versions[role].get(field), config[configured][key], "environment/" + role + "/" + field)
    return env


def eligibility(row, profile, context):
    require(row.get("profile") == profile and row.get("version") in VERSIONS
            and row.get("scenario") in SCENARIOS and row.get("status") in STATUSES,
            context, "unknown_profile_case_group_or_status")
    number(row.get("repetition"), context + "/repetition", integer=True)
    require(row["repetition"] > 0, context, "positive_repetition_required")
    timed = row.get("timed_selection_executed")
    require(type(timed) is bool, context, "timed_flag_required")
    selection = row.get("selection_after_observation")
    verified = None
    if selection is not None:
        require(type(selection.get("selected")) is bool, context, "selected_flag_required")
        if profile == "tv":
            require(type(selection.get("focused")) is bool, context, "tv_focus_flag_required")
        verified = selection["selected"] and (profile != "tv" or selection["focused"])
        equal(selection.get("verified"), verified, context + "/nested_selection")
    equal(row.get("selection_verified"), verified, context + "/selection_verified")
    cold = None
    if row["scenario"] == "cold" and row.get("cold_preselection_stream_opens") is not None:
        opens = number(row["cold_preselection_stream_opens"], context + "/preselection_opens", integer=True)
        cold = opens == 0
    equal(row.get("cold_eligible"), cold, context + "/cold_eligible")
    eligible = verified is True and (row["scenario"] == "warm" or cold is True)
    if row["status"] in {"success", "timeout"}:
        require(timed and verified is True, context, "video_outcome_without_verified_timed_selection")
    if row["status"] == "success":
        first = number(row.get("ttff_observed_upper_ms"), context + "/ttff")
        motion = number(row.get("motion_confirmed_ms"), context + "/motion")
        require(motion >= first, context, "motion_precedes_picture")
        equal(row.get("timing_origin"), "selection_command", context + "/timing_origin")
    if row["status"] == "timeout":
        equal(row.get("ttff_observed_upper_ms"), None, context + "/timeout_ttff")
    if row["status"] == "setup_failed":
        equal(timed, False, context + "/setup_failed_timed")
    equal(row.get("audio_first_ms"), None, context + "/startup_audio")
    require(row.get("channel_id") == "witness_B" and row.get("codec") == "H264/AAC",
            context, "unexpected_non_synthetic_identity_or_codec")
    if row.get("failure") is not None:
        require(re.fullmatch(r"[A-Za-z0-9_]+", row["failure"]), context, "fixed_failure_code_required")
    return {"selection_verified": verified, "cold_eligible": cold, "eligible": eligible}


def csv_metadata(profile, config, env, role):
    version = config["baseline" if role == "before" else "candidate"]
    device = env.get("device", {}) if env else {}
    return {
        "platform": profile, "version_role": role, "version_name": version["version_name"],
        "version_code": version["version_code"], "apk_sha256": version["apk_sha256"],
        "app_commit": version["app_commit"], "device_model": device.get("model"),
        "android_version": device.get("android"), "android_sdk": device.get("sdk"), "abi": device.get("abi"),
        "physical_device": env.get("physicalDevice") if env else None,
        "network_condition": env.get("network") if env else None}


def startup(e, config):
    raw, ci = e.read("startup/raw-results.jsonl", lines=True), e.read("startup/summary.json")
    env = environment(e, config, raw is not None)
    if raw is None:
        require(ci is None, e.profile, "ci_summary_without_original_jsonl")
        return {"status": "not_available", "statistics": None, "collection_complete": None}, [], env
    planned, size = config["measurements"]["repetitions"], config["measurements"]["block_size"]
    total = config["measurements"]["extra_channels"] + 3
    imports = e.read("startup/imports.jsonl", lines=True)
    require(not raw or imports is not None, e.profile, "imports_missing_for_trials")
    import_map, import_order = {}, []
    for _, item in imports or []:
        key = item.get("version"), item.get("block")
        require(key not in import_map, e.profile, "duplicate_import_block")
        import_map[key] = item
        import_order.append(key)
    expected_order = [(role, block) for block in range((planned + size - 1) // size)
                      for role in (VERSIONS if block % 2 == 0 else tuple(reversed(VERSIONS)))]
    require(import_order == expected_order[:len(import_order)], e.profile, "import_order_not_AB_then_BA_prefix")
    rows, seen, exported = [], set(), []
    for line, row in raw:
        context = f"{e.profile}/raw_line_{line}"
        flags = eligibility(row, e.profile, context)
        key = row["version"], row["scenario"], row["repetition"]
        require(key not in seen and row["repetition"] <= planned, context, "duplicate_or_out_of_plan_case")
        seen.add(key)
        imported = import_map.get((row["version"], (row["repetition"] - 1) // size))
        require(imported is not None, context, "case_without_import_block")
        for field, expected in (("displayed_catalogue_count", total), ("expected_catalogue_count", total),
                                ("entire_catalogue_count_verified", True)):
            e.compare(imported.get(field), expected, context + "/import/" + field)
        rows.append((row, flags))
        entry = csv_metadata(e.profile, config, env, row["version"])
        entry.update(record_type="observed_trial", case_id="-".join(map(str, key)),
            channel_id_anonymized=row["channel_id"], scenario=row["scenario"], repetition=row["repetition"],
            status=row["status"], failure_code=row.get("failure"),
            selected_after=(row.get("selection_after_observation") or {}).get("selected"),
            focused_after=(row.get("selection_after_observation") or {}).get("focused"),
            selection_verified_recomputed=flags["selection_verified"], cold_eligible_recomputed=flags["cold_eligible"],
            latency_population_eligible=flags["eligible"],
            source_relative_file=e.profile + "/startup/raw-results.jsonl", source_line=line)
        for field in ("codec", "timed_selection_executed", "cold_preselection_stream_opens", "ttff_observed_upper_ms",
                      "motion_confirmed_ms", "last_no_frame_capture_start_ms", "observation_interval_width_ms",
                      "timing_origin", "audio_first_ms", "input_command_ms", "capture_count", "capture_median_ms",
                      "timeout_seconds", "stream_opens", "overlap_refusals"):
            entry[field] = row.get(field)
        exported.append(entry)
    skipped = ci.get("not_executed_blocks", []) if ci else None
    require(skipped is None or isinstance(skipped, list), e.profile, "skips_list_required")
    skip_counts = Counter()
    for item in skipped or []:
        role, scenario, repetition = item.get("version"), item.get("scenario"), item.get("repetition")
        key = role, scenario, repetition
        require(role in VERSIONS and scenario == "warm" and type(repetition) is int
                and 1 <= repetition <= planned and key not in seen, e.profile, "invalid_or_duplicate_declared_skip")
        seen.add(key)
        equal(item.get("count"), 1, e.profile + "/skip/count")
        equal(item.get("timed_selection_executed"), False, e.profile + "/skip/timed")
        equal(item.get("reason"), "warm_anchor_unavailable_in_this_version", e.profile + "/skip/reason")
        require(any(r["version"] == role and r["scenario"] == "warm" and r["repetition"] < repetition
                    and r.get("failure") == "warm_anchor_has_no_video" and r["status"] == "setup_failed"
                    for r, _ in rows), e.profile, "skip_without_prior_failed_warm_anchor")
        skip_counts[(role, scenario)] += 1
        entry = csv_metadata(e.profile, config, env, role)
        entry.update(record_type="declared_not_executed", case_id="-".join(map(str, key)), scenario=scenario,
            repetition=repetition, timed_selection_executed=False, declared_skip_reason=item["reason"],
            source_relative_file=e.profile + "/startup/summary.json")
        exported.append(entry)
    reported = {}
    if ci:
        e.compare(ci.get("profile"), e.profile, "summary/profile")
        for item in ci.get("summary", []):
            key = item.get("version"), item.get("scenario")
            require(key not in reported, e.profile, "duplicate_ci_summary_group")
            reported[key] = item
        equal(set(reported), {(v, s) for v in VERSIONS for s in SCENARIOS}, e.profile + "/summary/groups")
    summaries = []
    for role in VERSIONS:
        for scenario in SCENARIOS:
            subset = [(r, f) for r, f in rows if r["version"] == role and r["scenario"] == scenario]
            counts = Counter(r["status"] for r, _ in subset)
            eligible = [r for r, f in subset if f["eligible"]]
            values = [r["ttff_observed_upper_ms"] for r in eligible if r["status"] == "success"]
            summary = {
                "version": role, "scenario": scenario, "scheduled_cases": len(subset), "planned_cases": planned,
                "not_executed_cases": skip_counts[(role, scenario)] if skipped is not None else None,
                "timed_selection_attempts": sum(r["timed_selection_executed"] for r, _ in subset),
                "successful_starts": counts["success"],
                "eligible_timed_attempts": sum(r["timed_selection_executed"] for r in eligible),
                "eligible_successful_starts": len(values),
                "eligible_timeouts": sum(r["status"] == "timeout" for r in eligible),
                "cold_preheated_cases_excluded_from_latency": sum(f["cold_eligible"] is False for _, f in subset),
                "timeouts": counts["timeout"], "setup_failures": counts["setup_failed"],
                "harness_errors": counts["harness_error"] + counts["observation_failed"],
                "selection_verification_failures": sum(f["selection_verified"] is False for _, f in subset),
                "median_observed_upper_ms": median(values), "p95_nearest_rank_observed_upper_ms": p95(values),
                "latency_sample_n": len(values), "audio_first_ms": None}
            if ci:
                for field, value in summary.items():
                    require(field in reported[(role, scenario)], e.profile + "/summary/" + field, "ci_field_missing")
                    e.compare(reported[(role, scenario)][field], value, f"summary/{role}/{scenario}/{field}")
            accounted = len(subset) + skip_counts[(role, scenario)] if skipped is not None else None
            require(accounted is None or accounted <= planned, e.profile, "more_cases_than_planned")
            summary.update(recorded_case_count=len(subset), status_counts=dict(counts),
                planned_cases_without_observed_or_declared_record=planned-accounted if accounted is not None else None,
                collection_complete=accounted == planned if accounted is not None else None,
                success_sample_below_requested_repetitions=len(values) < planned,
                eligible_success_fraction=len(values)/summary["eligible_timed_attempts"] if summary["eligible_timed_attempts"] else None,
                fraction_denominator="eligible timed selections only; setup failures and skips separate")
            summaries.append(summary)
    return {"status": "verified_against_ci" if ci else "recomputed_without_ci_summary",
        "statistics": summaries, "original_jsonl_preserved": True,
        "imports_ABBA_prefix_verified": True, "import_blocks_observed": len(import_order),
        "collection_complete": all(r["collection_complete"] is True for r in summaries),
        "limit": "Successful eligible starts only; external screenshot bounds include ADB/capture overhead."}, exported, env


def soak(e, config):
    data = e.read("soak/soak-summary.json")
    if data is None:
        return None
    result = []
    for item in data:
        role = item.get("version")
        require(role in VERSIONS, e.profile, "unknown_soak_version")
        row = pick(item, ("version", "status", "requested_seconds", "playback_mode", "recovery_mode",
                         "observed_seconds", "dropped_frames", "audio_interruptions"))
        row["readiness"] = video(item.get("readiness"))
        row.update(pre_controlled_outage_window=None, controlled_source_outage=None)
        if item.get("status") != "completed":
            result.append(row)
            continue
        context = "soak/" + role
        e.compare(item.get("requested_seconds"), config["measurements"]["soak_seconds"], context + "/requested")
        e.compare(item.get("recovery_mode"), "automatic_no_user_action", context + "/mode")
        require(isinstance(item.get("interruptions"), list), e.profile + "/" + context,
                "completed_soak_without_reported_interruption_list")
        full = number(item.get("observed_seconds"), context + "/duration")
        outage = item.get("controlled_source_outage") or {}
        began = number(outage.get("start_seconds"), context + "/outage_start", optional=True)
        restored = number(outage.get("restored_seconds"), context + "/restore", optional=True)
        boundary = min(config["measurements"]["outage_at_seconds"], began if began is not None else full)
        clipped = []
        for interval in item.get("interruptions", []):
            start = number(interval.get("start_observed_seconds"), context + "/interval_start")
            end = number(interval.get("end_observed_seconds"), context + "/interval_end", optional=True)
            if end is not None:
                require(end >= start, context, "negative_interruption")
                e.compare(interval.get("observed_duration_seconds"), end-start, context + "/interval_duration")
            if start < boundary:
                clipped_end = min(end if end is not None else full, boundary)
                clipped.append({"start_observed_seconds": start, "end_observed_seconds_within_window": clipped_end,
                    "observed_duration_seconds_within_window": max(0, clipped_end-start),
                    "continues_beyond_window": end is None or end > boundary, "kind": interval.get("kind")})
        actual = item.get("pre_controlled_outage_window") or {}
        recomputed = {"start_seconds": 0, "end_seconds": boundary,
            "requested_seconds": config["measurements"]["outage_at_seconds"],
            "complete": boundary >= config["measurements"]["outage_at_seconds"],
            "deliberate_network_interruption": False,
            "observed_interruption_total_seconds": sum(x["observed_duration_seconds_within_window"] for x in clipped)}
        for field, value in recomputed.items():
            e.compare(actual.get(field), value, context + "/pre_window/" + field)
        e.compare(len(actual.get("observed_interruptions", [])), len(clipped), context + "/pre_window/interval_count")
        for index, interval in enumerate(clipped):
            for field, value in interval.items():
                e.compare(actual["observed_interruptions"][index].get(field), value, context + "/pre_window/interval/" + field)
        samples = e.read(f"soak/{role}-soak-observations.json")
        if samples is not None:
            e.compare(item.get("observation_count"), len(samples), context + "/sample_count")
            count = sum(x["t_seconds"] <= boundary for x in samples)
            e.compare(actual.get("observation_count"), count, context + "/pre_window/sample_count")
        else:
            count = None
            e.warnings.append(context + ": raw observation series unavailable")
        motion = number(outage.get("first_motion_after_restore_seconds"), context + "/motion_after_restore", optional=True)
        resume = None
        if motion is not None:
            require(restored is not None and motion >= restored and outage.get("interruption_still_open_at_restore") is True
                    and outage.get("preexisting_interruption_at_outage") is False,
                    context, "recovery_without_eligible_outage_interruption")
            resume = (motion-restored)*1000
        e.compare(outage.get("observed_resume_ms"), resume, context + "/resume_ms")
        row["pre_controlled_outage_window"] = {**recomputed, "observed_interruption_count": len(clipped),
                                               "observation_count": count, "intervals": clipped}
        row["controlled_source_outage"] = pick(outage, (
            "start_seconds", "restored_seconds", "visible_interruption_observed", "interruption_still_open_at_restore",
            "preexisting_interruption_at_outage", "recovery_timing_qualification", "first_picture_seen_after_restore_seconds",
            "first_motion_after_restore_seconds", "observed_resume_ms"))
        row["controlled_source_outage"]["observed_outage_duration_seconds"] = restored-began if restored is not None and began is not None else None
        row["scope"] = "Arithmetic of CI observation intervals; no independent image reclassification."
        result.append(row)
    return result


def ui(e, config):
    data = e.read("ui/ui-summary.json")
    if data is None:
        return None
    result = []
    for item in data:
        role, selections = item.get("version"), item.get("selections", [])
        require(role in VERSIONS, e.profile, "unknown_ui_version")
        values = []
        for selection in selections:
            value = selection.get("response_upper_ms")
            if value is not None:
                number(value, e.profile + "/ui/latency")
                require(selection.get("status") == "visual_change_observed" and selection.get("target_selected_after") is True,
                        e.profile + "/ui", "latency_without_visual_change_and_selection")
                values.append(value)
        computed = {"n": len(values), "attempts": config["measurements"]["ui_repetitions"],
                    "median_observed_response_upper_ms": median(values),
                    "p95_nearest_rank_observed_response_upper_ms": p95(values)}
        for field, value in computed.items():
            e.compare((item.get("selection_summary") or {}).get(field), value, "ui/" + role + "/" + field)
        require(len(selections) == computed["attempts"], e.profile + "/ui", "selection_count_not_reported_attempts")
        scroll = item.get("large_catalogue_scroll")
        result.append({
            "version": role, "selection_summary_recomputed": computed,
            "selection_status_counts": dict(Counter(x.get("status") for x in selections)),
            "tv_focus_not_confirmed_observations": (sum(x.get("target_focused_after") is not True for x in selections
                if x.get("response_upper_ms") is not None) if e.profile == "tv" else None),
            "source_form_and_import_observed_ms": item.get("source_form_and_import_observed_ms"),
            "import_timing_is_parser_time": False,
            "rapid_navigation": pick(item.get("rapid_navigation"), ("status", "failure", "commands", "elapsed_ms",
                "mean_command_interval_ms", "returned_to_expected_selected_channel", "expected_focus_retained", "overlap_refusals")),
            "large_catalogue_scroll": None if scroll is None else {
                **pick(scroll, ("status", "failure", "catalogue_count_verified")),
                "panels": [pick(x, ("panel", "commands", "elapsed_ms", "process_alive_after", "visible_focus_after"))
                           for x in scroll.get("panels", [])] if "panels" in scroll else None},
            "android_window_frame_stats": pick(item.get("android_window_frame_stats"), ("frame_count", "median_ms", "p95_ms",
                "p99_ms", "input_to_frame_completion_samples", "input_to_frame_completion_p95_ms")),
            "window_frame_stats_independently_recomputed": False, "video_dropped_frames": item.get("videoDroppedFrames")})
    return result


def audio(e):
    data = e.read("audio/audio-summary.json")
    if data is None:
        data = e.read("audio-summary.json")
    if data is None:
        return None
    calibration = e.read("audio-calibration/host-calibration.json")
    calibrated = bool(calibration and (calibration.get("tone") or {}).get("timing_qualified") is True
        and (calibration.get("tone") or {}).get("status") == "tone_detected"
        and (calibration.get("wrong_frequency_control") or {}).get("status") == "tone_not_detected")
    result = {"status": data.get("status"), "reason": data.get("reason"),
        "calibration_qualified": calibrated if calibration is not None else None,
        "physical_speaker_audio": False, "raw_pcm_independently_reanalyzed": False, "qualifications": None}
    if "qualifications" in data:
        result["qualifications"] = []
        for item in data["qualifications"]:
            pcm, qualified = item.get("fullscreen_pcm") or {}, item.get("status") == "captured_qualified"
            if qualified:
                require(calibrated and pcm.get("timing_qualified") is True and pcm.get("status") == "tone_detected",
                        e.profile + "/audio", "qualified_audio_without_calibration_and_tone")
                number(pcm.get("selection_to_first_tone_window_start_ms"), e.profile + "/audio/first_tone")
            result["qualifications"].append({
                **pick(item, ("version", "sample_n", "status", "reason", "preview_mute_qualified")),
                "fullscreen_video": video(item.get("fullscreen_video")),
                "first_tone_window_start_ms": pcm.get("selection_to_first_tone_window_start_ms") if qualified else None,
                "first_tone_window_end_ms": pcm.get("selection_to_first_tone_window_end_ms") if qualified else None,
                "pcm_status": pcm.get("status"), "timing_qualified": pcm.get("timing_qualified"),
                "origin": "Voluntary fullscreen command; preview muted", "scope": "Host PCM only"})
    return result


def functional(e):
    result = {}
    for role in ("baseline", "candidate"):
        data = e.read(role + "-qualification/qualification.json")
        result[role + "_qualification"] = None if data is None else {
            **pick(data, ("status", "stage", "failure", "qualification_attempts", "apk_sha256", "preview_selection_verified",
                         "fullscreen_startup_latency_measured", "return_startup_latency_measured")),
            "import_count": pick(data.get("import_count"), ("displayed_catalogue_count", "expected_catalogue_count", "entire_catalogue_count_verified")),
            "preview": video(data.get("preview")), "fullscreen": video(data.get("fullscreen")),
            "return_preview": video(data.get("return_preview")), "return": data.get("return")}
    reference = e.read("reference/reference-result.json")
    result["reference"] = None if reference is None else {
        **pick(reference, ("status", "stage", "failure", "qualified_mode", "source_opens", "overlap_refusals", "stream_released_after_reference")),
        "video": video(reference.get("video")),
        "attempts": [{"mode": x.get("mode"), "video": video(x.get("video"))} for x in reference.get("attempts", [])]}
    demo = e.read("demo/demo-proof.json")
    result["demo"] = None
    if demo is not None:
        if demo.get("verdict") == "pass":
            require(demo.get("sameChannelSelectedAfterBack") is True
                    and (e.profile != "tv" or demo.get("sameChannelFocusedAfterBack") is True)
                    and all((demo.get(k) or {}).get("status") == "success" for k in ("preview", "fullscreen", "returnPreview")),
                    e.profile + "/demo", "pass_without_moving_stages_and_selection")
        clip = e.root / "demo" / ("demo-" + e.profile + ".mp4")
        result["demo"] = {
            **pick(demo, ("verdict", "failure", "version", "sameChannelSelectedAfterBack", "sameChannelFocusedAfterBack", "audioRecorded")),
            "preview": video(demo.get("preview")), "fullscreen": video(demo.get("fullscreen")),
            "return_preview": video(demo.get("returnPreview")),
            "clip_relative_file": e.profile + "/demo/" + clip.name if clip.is_file() else None,
            "clip_bytes": clip.stat().st_size if clip.is_file() else None, "clip_content_reinspected": False}
    returns = e.read("fullscreen-return/fullscreen-return-summary.json")
    result["fullscreen_return"] = None if returns is None else [{
        **pick(x, ("version", "status", "reason", "attempts", "returned_to_current_A_selected", "returned_to_current_A_focused")),
        "fullscreen_B": video(x.get("fullscreen_B")), "fullscreen_A": video(x.get("fullscreen_A")),
        "returned_A_preview": video(x.get("returned_A_preview"))} for x in returns]
    variants = e.read("variants/variants-result.json")
    result["variants"] = pick(variants, ("status", "stage", "failure", "visible_variant_rows",
                                        "favorites_after_removing_first", "favorite_rows_remaining"))
    return result


def audit_profile(base, profile, config):
    e = Evidence(base, profile)
    if not e.root.is_dir():
        return {"status": "profile_not_available", "startup": None, "soak": None, "ui": None, "audio": None, "functional": None}, [], {}
    run = e.read("run-status.json")
    require(isinstance(run, dict), profile, "run_status_required")
    require(run.get("private_source_used") is False and run.get("physical_device") is False,
            profile, "only_public_synthetic_emulator_evidence_accepted")
    starts, rows, env = startup(e, config)
    long_play, interface, sound, checks = soak(e, config), ui(e, config), audio(e), functional(e)
    if run.get("candidate_regression_verdict") == "pass":
        require((checks.get("demo") or {}).get("verdict") == "pass", profile, "gate_pass_without_demo")
        require(any(x.get("version") == "after" and x.get("status") == "pass" for x in checks.get("fullscreen_return") or []),
                profile, "gate_pass_without_fullscreen_return")
        require((checks.get("variants") or {}).get("status") == "pass", profile, "gate_pass_without_variants")
    return {
        "status": "available_evidence_verified", "ci_status": run.get("status"), "ci_reason": run.get("reason"),
        "ci_application_checks": run.get("application_checks"), "ci_candidate_regression_verdict": run.get("candidate_regression_verdict"),
        "ci_independent_reference_verdict": run.get("independent_reference_verdict"),
        "runtime": pick(run.get("runtime"), ("cpu_backend", "renderer", "virtual_cpus", "ram_mib", "image",
                                            "tcp_proxy", "udp_isolation", "emulator_version")),
        "environment": None if env is None else {"device": env.get("device"), "versions": env.get("versions"),
                                                  "source": env.get("source"), "network": env.get("network")},
        "startup": starts, "soak": long_play, "ui": interface, "audio": sound, "functional": checks,
        "numeric_or_schema_comparisons": e.comparisons, "warnings": e.warnings}, rows, e.sources


def privacy(value):
    if isinstance(value, dict):
        for item in value.values():
            privacy(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            privacy(item)
    elif isinstance(value, str):
        require(not re.search(r"(?i)https?://|(?:username|password|access_token|authorization|bearer)\s*[=:]", value),
                "output", "unexpected_url_or_credential_shaped_text")


def self_check():
    equal(median([]), None, "unit/empty_median")
    equal(p95([]), None, "unit/empty_p95")
    equal(median([3, 1, 2, 4]), 2.5, "unit/even_median")
    equal(p95(list(range(1, 21))), 19, "unit/p95_nearest_rank")
    equal(p95([1, 2, 3]), 3, "unit/small_p95")
    try:
        equal(0, None, "unit/null_not_zero")
    except VerificationError:
        pass
    else:
        raise AssertionError("null accepted as zero")
    cold = {"profile": "tv", "version": "after", "scenario": "cold", "repetition": 1,
        "status": "success", "timed_selection_executed": True,
        "selection_after_observation": {"selected": True, "focused": True, "verified": True},
        "selection_verified": True, "cold_preselection_stream_opens": 0, "cold_eligible": True,
        "ttff_observed_upper_ms": 1000, "motion_confirmed_ms": 1200, "timing_origin": "selection_command",
        "audio_first_ms": None, "channel_id": "witness_B", "codec": "H264/AAC"}
    equal(eligibility(cold, "tv", "unit/cold")["eligible"], True, "unit/cold_population")
    hot = dict(cold, cold_preselection_stream_opens=1, cold_eligible=False)
    equal(eligibility(hot, "tv", "unit/preheated")["eligible"], False, "unit/exclude_preheated")
    timeout = dict(cold, status="timeout", ttff_observed_upper_ms=None, motion_confirmed_ms=None)
    equal(eligibility(timeout, "tv", "unit/timeout")["eligible"], True, "unit/timeout_denominator")
    try:
        eligibility(dict(hot, cold_eligible=True), "tv", "unit/disagreement")
    except VerificationError:
        pass
    else:
        raise AssertionError("cold guard contradiction accepted")
    print(json.dumps({"unit_checks_only": "pass", "benchmark_evidence_read": False, "outputs_created": False}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Export root containing phone/ and tv/")
    parser.add_argument("--out", type=Path, help="Separate output directory, never inside evidence")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--qa-run-id")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        self_check()
        return
    if args.input is None or args.out is None:
        parser.error("--input and --out are required")
    require(args.input.is_dir(), "input", "real_export_directory_not_available_no_output_created")
    base, out = args.input.resolve(), args.out.resolve()
    require(out != base and not out.is_relative_to(base), "output", "must_be_outside_original_evidence")
    config_bytes = args.config.read_bytes()
    config = json.loads(config_bytes)
    require(config.get("schema_version") == 1, "config", "unsupported_schema")
    profiles, all_rows, sources = {}, {}, {}
    for profile in PROFILES:
        profiles[profile], all_rows[profile], found = audit_profile(base, profile, config)
        sources.update(found)
    require(bool(sources), "input", "no_real_profile_evidence_no_output_created")
    report = {
        "schema_version": 1, "verification": "passed_for_available_evidence", "ci_schema_commit": SCHEMA_COMMIT,
        "qa_run_id": args.qa_run_id, "config_sha256": hashlib.sha256(config_bytes).hexdigest(),
        "recalculator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "profiles": profiles, "source_files": sources, "original_evidence_modified": False, "private_source_used": False,
        "csv_contract": {"encoding": "UTF-8 with BOM", "delimiter": ",", "missing_values": "empty cells",
            "channel_identity": "synthetic witness_B only; skipped cases have no selected channel",
            "row_types": ["observed_trial", "declared_not_executed"], "columns": list(CSV_FIELDS)},
        "limits": [
            "Arithmetic verification is not a new Android run or independent image/PCM analysis.",
            "Null metrics remain unknown, never zero. Zero event counts require observed records/windows.",
            "Latencies are screenshot bounds; no gain calculation or physical-device claim is produced.",
            "Missing CI summary/stage stays missing; no synthetic benchmark rows are generated."]}
    if not any((p.get("startup") or {}).get("status") == "verified_against_ci" for p in profiles.values()):
        report["verification"] = "no_startup_series_compared_available_auxiliary_evidence_only"
    privacy(report)
    privacy(all_rows)
    # All checks finish before output directory/file creation.
    out.mkdir(parents=True, exist_ok=True)
    staged = []
    target, temporary = out / "benchmark-recomputed.json", out / "benchmark-recomputed.json.tmp"
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    staged.append((temporary, target))
    for profile in PROFILES:
        target = out / (profile + "-trials-anonymized.csv")
        temporary = out / (profile + "-trials-anonymized.csv.tmp")
        with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS, extrasaction="raise")
            writer.writeheader()
            for row in all_rows[profile]:
                writer.writerow({k: "" if v is None else str(v).lower() if type(v) is bool else v for k, v in row.items()})
        staged.append((temporary, target))
    for temporary, target in staged:
        temporary.replace(target)
    print(json.dumps({"verification": report["verification"], "profiles": {
        p: {"record_rows": len(all_rows[p]), "comparison_count": profiles[p].get("numeric_or_schema_comparisons")}
        for p in PROFILES}, "files_written": [target.name for _, target in staged]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (VerificationError, OSError, ValueError, KeyError, TypeError) as error:
        reason = str(error) if isinstance(error, VerificationError) else "evidence_io_or_schema_" + type(error).__name__
        print(json.dumps({"verification": "failed", "reason": reason, "no_verified_result_claimed": True}), file=sys.stderr)
        raise SystemExit(2)
