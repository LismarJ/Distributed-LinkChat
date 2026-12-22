import { type ChangeEvent, useId, useState } from "react";
import { shrinkPhoto } from "../storage";

/**
 * Eight tones of one lightness and saturation, so they sit together, with hues
 * far enough apart to tell people apart. White initials reach 4.5:1 on each.
 * Chosen from the code, so a person keeps their colour everywhere.
 */
const AVATAR_COLOURS = [
  "#0f766e", // teal
  "#0369a1", // sky
  "#047857", // emerald
  "#b45309", // amber
  "#be123c", // rose
  "#6d28d9", // violet
  "#a21caf", // fuchsia
  "#4338ca", // indigo
] as const;

function colourOf(userId: string): string {
  const byte = parseInt(userId.slice(4, 6), 16) || 0;
  return AVATAR_COLOURS[byte % AVATAR_COLOURS.length];
}

function initials(name?: string): string {
  if (name) {
    const words = name.trim().split(/\s+/).filter(Boolean);
    const letters = words.slice(0, 2).map((w) => [...w][0] ?? "");
    if (letters.join("")) return letters.join("").toUpperCase();
  }
  return "?";
}

interface AvatarProps {
  userId: string;
  name?: string;
  photo?: string;
  size?: "sm" | "md" | "lg";
  /** This user's own avatar: the brand gradient instead of a contact colour. */
  self?: boolean;
}

/** Decorative: the name is always written next to it. */
export function Avatar({ userId, name, photo, size = "md", self = false }: AvatarProps) {
  return (
    <span
      className={`avatar avatar-${size}${self ? " avatar-self" : ""}`}
      aria-hidden="true"
      style={photo || self ? undefined : { backgroundColor: colourOf(userId) }}
    >
      {photo ? <img src={photo} alt="" /> : initials(name)}
    </span>
  );
}

interface PickerProps extends AvatarProps {
  /** What the photo is of, for the accessible label: "your photo", "Bob's photo". */
  whose: string;
  onPhoto: (dataUrl: string | null) => void;
}

/** The avatar as a control: pick a local photo, or remove it. */
export function AvatarPicker({ whose, onPhoto, ...avatar }: PickerProps) {
  const id = useId();
  const [error, setError] = useState("");

  const pick = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      onPhoto(await shrinkPhoto(file));
      setError("");
    } catch {
      setError("That image could not be read.");
    }
  };

  return (
    <div className="avatar-picker">
      <label htmlFor={id} className="avatar-label" title={`Change ${whose}`}>
        <Avatar {...avatar} />
        <span className="avatar-edit" aria-hidden="true">
          ✎
        </span>
      </label>
      <input
        id={id}
        type="file"
        accept="image/*"
        className="visually-hidden"
        aria-label={`Change ${whose} (kept in this browser only)`}
        onChange={pick}
      />
      {avatar.photo && (
        <button type="button" className="link-button small" onClick={() => onPhoto(null)}>
          Remove photo
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
