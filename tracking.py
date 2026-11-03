from dataclasses import dataclass, field

@dataclass
class Track:
    track_id: int
    box: list
    last_seen: float
    last_sequence: int
    epoch: int = 0
    last_requested: float = float("-inf")
    verified_source: float = float("-inf")
    verification: dict = field(default_factory=dict)
    positive_count: int = 0
    first_positive: float = 0.0
    positive_label: str = ""
    alerted: bool = False


def intersection_over_union(first_box, second_box):
    overlap_width = max(0, min(first_box[2], second_box[2]) - max(first_box[0], second_box[0]))
    overlap_height = max(0, min(first_box[3], second_box[3]) - max(first_box[1], second_box[1]))
    intersection = overlap_width * overlap_height
    first_area = (first_box[2] - first_box[0]) * (first_box[3] - first_box[1])
    second_area = (second_box[2] - second_box[0]) * (second_box[3] - second_box[1])
    union = first_area + second_area - intersection
    return intersection / union if union > 0 else 0.0


class TrackManager:
    def __init__(self, settings):
        self.settings = settings
        self.tracks = {}
        self.next_track_id = 1

    def update(self, frame, detections):
        current_time = frame.captured_at
        self.tracks = {
            track_id: track for track_id, track in self.tracks.items()
            if current_time - track.last_seen <= self.settings["track_expiry_seconds"]
        }
        possible_matches = []
        for track_id, track in self.tracks.items():
            for detection_index, detection in enumerate(detections):
                overlap = intersection_over_union(track.box, detection["box"])
                possible_matches.append((overlap, track_id, detection_index))
        possible_matches.sort(reverse=True)
        assigned_tracks = set()
        assigned_detections = {}
        for overlap, track_id, detection_index in possible_matches:
            if overlap < self.settings["track_iou"]:
                break
            if track_id not in assigned_tracks and detection_index not in assigned_detections:
                assigned_tracks.add(track_id)
                assigned_detections[detection_index] = track_id
        tracked_detections = []
        for detection_index, detection in enumerate(detections):
            track_id = assigned_detections.get(detection_index)
            if track_id is None:
                track_id = self.next_track_id
                self.next_track_id += 1
                self.tracks[track_id] = Track(
                    track_id, detection["box"], current_time, frame.sequence
                )
            track = self.tracks[track_id]
            track.box = detection["box"]
            track.last_seen = current_time
            track.last_sequence = frame.sequence
            tracked_detections.append({
                **detection,
                "track_id": track_id,
                "track_epoch": track.epoch
            })
        visible_track_ids = {detection["track_id"] for detection in tracked_detections}
        for track_id, track in self.tracks.items():
            if track_id not in visible_track_ids:
                track.positive_count = 0
                track.positive_label = ""
                track.verification = {}
                track.epoch += 1
        while len(self.tracks) > self.settings["max_tracks"]:
            removable = [
                track_id for track_id in self.tracks
                if track_id not in visible_track_ids
            ]
            if not removable:
                break
            oldest_track_id = min(removable, key=lambda track_id: self.tracks[track_id].last_seen)
            del self.tracks[oldest_track_id]
        return tracked_detections

    def select_candidate(self, result, current_time):
        if result is None or current_time - result.frame.captured_at > self.settings["max_result_age"]:
            return None
        candidates = []
        for detection in result.detections:
            track = self.tracks.get(detection["track_id"])
            if track is None:
                continue
            if result.frame.captured_at <= track.verified_source:
                continue
            if current_time - track.last_requested < self.settings["verification_interval"]:
                continue
            candidates.append(detection)
        if not candidates:
            return None
        candidate = min(
            candidates,
            key=lambda detection: (
                self.tracks[detection["track_id"]].last_requested,
                -detection["score"]
            )
        ).copy()
        self.tracks[candidate["track_id"]].last_requested = current_time
        return candidate

    def complete_verification(self, candidate, frame, verification, current_time, latest_sequence):
        track = self.tracks.get(candidate["track_id"])
        if track is None:
            return None
        if track.last_sequence != latest_sequence or candidate["track_epoch"] != track.epoch:
            return None
        allowed_age = min(self.settings["max_result_age"], self.settings["verification_ttl"])
        if current_time - frame.captured_at > allowed_age:
            return None
        if frame.captured_at <= track.verified_source:
            return None
        previous_source = track.verified_source
        track.verification = verification.copy()
        track.verified_source = frame.captured_at
        label = verification["label"]
        if verification["decision"] != "accepted":
            track.positive_count = 0
            track.positive_label = ""
            return None
        if label != track.positive_label or frame.captured_at - previous_source > self.settings["verification_ttl"]:
            track.first_positive = frame.captured_at
            track.positive_count = 0
        track.positive_label = label
        track.positive_count += 1
        confirmed = (
            track.positive_count >= self.settings["confirmation_frames"]
            and frame.captured_at - track.first_positive >= self.settings["confirmation_seconds"]
        )
        if confirmed and not track.alerted and label in self.settings["alert_labels"]:
            return {
                **candidate,
                "label": label,
                "state": "accepted",
                "verification": verification.copy()
            }
        return None

    def mark_alerted(self, track_id):
        if track_id in self.tracks:
            self.tracks[track_id].alerted = True

    def display_detections(self, detections, current_time):
        displayed = []
        for detection in detections:
            item = {**detection, "detector_label": detection["label"], "state": "pending"}
            track = self.tracks.get(detection["track_id"])
            if track and track.verification:
                if current_time - track.verified_source <= self.settings["verification_ttl"]:
                    item["verification"] = track.verification.copy()
                    item["state"] = track.verification["decision"]
                    if item["state"] == "accepted":
                        item["label"] = track.verification["label"]
            displayed.append(item)
        return displayed


