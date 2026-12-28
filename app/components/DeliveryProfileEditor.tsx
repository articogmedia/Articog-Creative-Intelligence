"use client";

import { useEffect, useState } from "react";
import {
  archiveDeliveryQCProfile,
  createDeliveryQCProfile,
  getDeliveryQCProfiles,
  updateDeliveryQCProfile,
  type AuthUserResponse,
  type DeliveryQCProfileResponse,
} from "../lib/api";

function emptyProfile(): DeliveryQCProfileResponse {
  return {
    profile_id: "",
    buyer: "",
    name: "",
    version: null,
    profile_version: null,
    workspace_managed: true,
    example_only: false,
    notice: null,
    video: {
      container: null,
      codec: null,
      frame_rate_fps: null,
      width_px: null,
      height_px: null,
      aspect_ratio: null,
      color_space: null,
      color_primaries: null,
      color_transfer: null,
      hdr_metadata: null,
    },
    audio: {
      codec: null,
      channels: null,
      integrated_loudness_lkfs: null,
      loudness_tolerance_lu: null,
      true_peak_max_db_tp: null,
    },
    subtitles: { format: null, sync_tolerance_ms: null },
    captions: { format: null, sync_tolerance_ms: null },
    tests: {
      black_frames: {
        maximum_interval_seconds: null,
        pixel_threshold: null,
        picture_threshold: null,
      },
      freeze_frames: {
        maximum_interval_seconds: null,
        minimum_detection_seconds: null,
        noise_db: null,
      },
      flashing_image_test_required: null,
      photosensitivity_certification_required: null,
    },
    delivery: {
      credits_required: null,
      localized_versions: null,
      required_reports: null,
      specialist_inspection_required: null,
    },
  };
}

type EditableSection = "video" | "audio" | "subtitles" | "captions";

function toList(value: string): string[] | null {
  const items = value.split(",").map((item) => item.trim()).filter(Boolean);
  return items.length > 0 ? items : null;
}

function displayNumber(value: number | null): string {
  return value === null ? "" : String(value);
}

export default function DeliveryProfileEditor({
  currentUser,
  demoMode,
}: {
  currentUser: AuthUserResponse | null;
  demoMode: boolean;
}) {
  const [profiles, setProfiles] = useState<DeliveryQCProfileResponse[]>([]);
  const [profile, setProfile] = useState<DeliveryQCProfileResponse | null>(null);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const canManage = ["admin", "qc_lead"].includes(currentUser?.role ?? "");

  async function loadProfiles() {
    setLoading(true);
    setError("");
    try {
      const loaded = await getDeliveryQCProfiles();
      setProfiles(loaded);
      setProfile(null);
      setCreating(false);
    } catch {
      setError("Delivery profiles could not be loaded. Select Reload profiles to try again.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (!demoMode && canManage) void loadProfiles();
    else setLoading(false);
  }, [demoMode, canManage]);

  function updateSection<K extends EditableSection>(
    section: K,
    field: keyof DeliveryQCProfileResponse[K],
    value: string | number | null,
  ) {
    setProfile((current) => current && ({
      ...current,
      [section]: { ...current[section], [field]: value },
    }));
    setMessage("");
  }

  function updateProfile<K extends "profile_id" | "buyer" | "name" | "notice">(
    field: K,
    value: DeliveryQCProfileResponse[K],
  ) {
    setProfile((current) => current && ({ ...current, [field]: value }));
    setMessage("");
  }

  async function saveProfile() {
    if (!profile || !profile.profile_id.trim() || !profile.buyer.trim() || !profile.name.trim()) {
      setError("Profile ID, buyer, and name are required.");
      return;
    }
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const saved = creating
        ? await createDeliveryQCProfile(profile)
        : await updateDeliveryQCProfile(profile.profile_id, profile);
      setProfiles((current) => [
        ...current.filter((item) => item.profile_id !== saved.profile_id),
        saved,
      ]);
      setProfile(null);
      setCreating(false);
      setMessage(`Saved profile version ${saved.profile_version ?? saved.version ?? "1"}. Existing jobs retain their pinned profile.`);
    } catch {
      setError("The delivery profile could not be saved. Check the required fields and try again.");
    } finally {
      setSaving(false);
    }
  }

  async function archiveProfile(profileId: string) {
    setError("");
    setMessage("");
    try {
      await archiveDeliveryQCProfile(profileId);
      setProfiles((current) => current.filter((item) => item.profile_id !== profileId));
      setProfile(null);
      setMessage("The workspace profile was archived. Existing job snapshots are unchanged.");
    } catch {
      setError("The delivery profile could not be archived. Try again or keep the current profile.");
    }
  }

  if (demoMode || !canManage) {
    return (
      <section className="card" aria-label="Delivery profile access">
        <h2 className="section-title">Delivery profile management unavailable</h2>
        <p className="small muted">
          Ask a workspace admin or QC lead to manage buyer delivery profiles.
        </p>
      </section>
    );
  }

  if (loading) return <p className="small muted" role="status">Loading delivery profiles. Please wait.</p>;

  const field = (
    label: string,
    value: string | number | null,
    onChange: (value: string) => void,
    numeric = false,
    disabled = false,
  ) => (
    <label className="field">
      <span>{label}</span>
      <input
        className="input"
        type={numeric ? "number" : "text"}
        step={numeric ? "any" : undefined}
        value={value === null ? "" : String(value)}
        placeholder="Not specified"
        disabled={disabled}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
    </label>
  );

  return (
    <section className="projects-section" aria-label="Delivery profile management">
      <div className="projects-toolbar">
        <p className="small muted">
          Unknown requirements stay unspecified, and built-in example profiles are read-only.
        </p>
        <button
          type="button"
          className="btn ghost"
          onClick={() => void loadProfiles()}
          disabled={loading || saving}
        >
          Reload profiles
        </button>
        <button
          type="button"
          className="btn primary"
          onClick={() => {
            setProfile(emptyProfile());
            setCreating(true);
            setError("");
            setMessage("");
          }}
        >
          Create profile
        </button>
      </div>
      {error && <p className="error-message" role="alert">{error}</p>}
      {message && <p className="success-message" role="status">{message}</p>}
      <div className="table-scroll" role="region" aria-label="Buyer delivery profiles" tabIndex={0}>
        <table className="table">
          <thead>
            <tr><th>Buyer</th><th>Profile</th><th>Version</th><th>Management</th><th>Actions</th></tr>
          </thead>
          <tbody>
            {profiles.length === 0 ? (
              <tr>
                <td colSpan={5}>
                  {error
                    ? "The profile list is unavailable. Select Reload profiles to try again."
                    : "No profiles yet. Select Create profile to add buyer requirements."}
                </td>
              </tr>
            ) : profiles.map((item) => (
              <tr key={item.profile_id}>
                <td>{item.buyer}</td>
                <td>{item.name}</td>
                <td>{item.profile_version ?? item.version ?? "Not specified"}</td>
                <td>{item.workspace_managed ? "Workspace profile" : "Built-in example (read-only)"}</td>
                <td>
                  {item.workspace_managed ? (
                    <>
                      <button type="button" className="btn ghost" onClick={() => {
                        setProfile(item);
                        setCreating(false);
                        setError("");
                      }}>Edit</button>{" "}
                      <button type="button" className="btn ghost" onClick={() => void archiveProfile(item.profile_id)}>Archive</button>
                    </>
                  ) : <span className="small muted">Read only</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {profile && (
        <form
          className="card delivery-profile-form"
          aria-label={creating ? "Create delivery profile" : "Edit delivery profile"}
          onSubmit={(event) => {
            event.preventDefault();
            void saveProfile();
          }}
        >
          <h2 className="section-title">{creating ? "New buyer profile" : `Edit ${profile.name}`}</h2>
          <div className="form-grid">
            {field("Profile ID", profile.profile_id, (value) => updateProfile("profile_id", value), false, !creating)}
            {field("Buyer", profile.buyer, (value) => updateProfile("buyer", value))}
            {field("Profile name", profile.name, (value) => updateProfile("name", value))}
            {field("Container", profile.video.container, (value) => updateSection("video", "container", value || null))}
            {field("Video codec", profile.video.codec, (value) => updateSection("video", "codec", value || null))}
            {field("Frame rate (fps)", displayNumber(profile.video.frame_rate_fps), (value) => updateSection("video", "frame_rate_fps", value === "" ? null : Number(value)), true)}
            {field("Width (px)", displayNumber(profile.video.width_px), (value) => updateSection("video", "width_px", value === "" ? null : Number(value)), true)}
            {field("Height (px)", displayNumber(profile.video.height_px), (value) => updateSection("video", "height_px", value === "" ? null : Number(value)), true)}
            {field("Aspect ratio", profile.video.aspect_ratio, (value) => updateSection("video", "aspect_ratio", value || null))}
            {field("Colour space", profile.video.color_space, (value) => updateSection("video", "color_space", value || null))}
            {field("Colour primaries", profile.video.color_primaries, (value) => updateSection("video", "color_primaries", value || null))}
            {field("Colour transfer", profile.video.color_transfer, (value) => updateSection("video", "color_transfer", value || null))}
            {field("HDR metadata", profile.video.hdr_metadata, (value) => updateSection("video", "hdr_metadata", value || null))}
            {field("Audio codec", profile.audio.codec, (value) => updateSection("audio", "codec", value || null))}
            {field("Audio channels", displayNumber(profile.audio.channels), (value) => updateSection("audio", "channels", value === "" ? null : Number(value)), true)}
            {field("Integrated loudness (LKFS)", displayNumber(profile.audio.integrated_loudness_lkfs), (value) => updateSection("audio", "integrated_loudness_lkfs", value === "" ? null : Number(value)), true)}
            {field("Loudness tolerance (LU)", displayNumber(profile.audio.loudness_tolerance_lu), (value) => updateSection("audio", "loudness_tolerance_lu", value === "" ? null : Number(value)), true)}
            {field("True peak max (dBTP)", displayNumber(profile.audio.true_peak_max_db_tp), (value) => updateSection("audio", "true_peak_max_db_tp", value === "" ? null : Number(value)), true)}
            {field("Subtitle format", profile.subtitles.format, (value) => updateSection("subtitles", "format", value || null))}
            {field("Subtitle sync tolerance (ms)", displayNumber(profile.subtitles.sync_tolerance_ms), (value) => updateSection("subtitles", "sync_tolerance_ms", value === "" ? null : Number(value)), true)}
            {field("Caption format", profile.captions.format, (value) => updateSection("captions", "format", value || null))}
            {field("Caption sync tolerance (ms)", displayNumber(profile.captions.sync_tolerance_ms), (value) => updateSection("captions", "sync_tolerance_ms", value === "" ? null : Number(value)), true)}
            {field("Localized versions (comma-separated)", profile.delivery.localized_versions?.join(", ") ?? "", (value) => setProfile((current) => current && ({ ...current, delivery: { ...current.delivery, localized_versions: toList(value) } })))}
            {field("Required reports (comma-separated)", profile.delivery.required_reports?.join(", ") ?? "", (value) => setProfile((current) => current && ({ ...current, delivery: { ...current.delivery, required_reports: toList(value) } })))}
          </div>
          <div className="delivery-profile-flags">
            {([
              ["Credits required", "credits_required"],
              ["Specialist inspection required", "specialist_inspection_required"],
            ] as const).map(([label, key]) => (
              <label key={key} className="field">
                <span>{label}</span>
                <select
                  className="select"
                  value={profile.delivery[key] === null ? "" : String(profile.delivery[key])}
                  onChange={(event) => setProfile((current) => current && ({
                    ...current,
                    delivery: { ...current.delivery, [key]: event.currentTarget.value === "" ? null : event.currentTarget.value === "true" },
                  }))}
                >
                  <option value="">Not specified</option>
                  <option value="true">Required</option>
                  <option value="false">Not required</option>
                </select>
              </label>
            ))}
          </div>
          <p className="small muted">Flash detection is informational and is not a photosensitivity certification.</p>
          <div className="projects-toolbar">
            <button type="submit" className="btn primary" disabled={saving}>{saving ? "Saving…" : creating ? "Create profile" : "Save new version"}</button>
            <button type="button" className="btn ghost" onClick={() => { setProfile(null); setCreating(false); }}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  );
}
