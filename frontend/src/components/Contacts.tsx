import { type FormEvent, useId, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { formatInvite, parseInvite, shortCode } from "../invite";
import { displayName, useMyName } from "../storage";
import { Avatar, AvatarPicker } from "./Avatar";

interface Props {
  me: string | null;
  contacts: string[];
  selected: string | null;
  unread: ReadonlySet<string>;
  names: Record<string, string>;
  photos: Record<string, string>;
  onPhoto: (userId: string, dataUrl: string | null) => void;
  onSelect: (peer: string) => void;
  onAdded: (peer: string, nickname: string) => void;
}

export function Contacts(props: Props) {
  const { me, contacts, selected, unread, names, photos, onSelect } = props;
  return (
    <aside className="sidebar">
      <Profile me={me} photo={me ? photos[me] : undefined} onPhoto={props.onPhoto} />
      <nav aria-label="Chats" className="chats">
        <h2 className="section-title">Chats</h2>
        {contacts.length === 0 ? (
          <p className="empty">No chats yet.</p>
        ) : (
          <ul>
            {contacts.map((peer) => (
              <li key={peer}>
                <button
                  type="button"
                  className="contact"
                  aria-current={peer === selected ? "true" : undefined}
                  onClick={() => onSelect(peer)}
                >
                  <Avatar userId={peer} name={names[peer]} photo={photos[peer]} />
                  <span className="contact-text">
                    <span className="contact-name">{displayName(peer, names)}</span>
                    {!names[peer] && <span className="code-chip">{shortCode(peer)}</span>}
                  </span>
                  {unread.has(peer) && (
                    <span className="unread">
                      <span className="visually-hidden">new messages</span>
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </nav>
      <NewChat me={me} startOpen={contacts.length === 0} onAdded={props.onAdded} />
    </aside>
  );
}

/** You: your name and photo, and your invite, copied in one click. */
function Profile({
  me,
  photo,
  onPhoto,
}: {
  me: string | null;
  photo?: string;
  onPhoto: Props["onPhoto"];
}) {
  const nameId = useId();
  const [myName, setMyName] = useMyName();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");
  const [showCode, setShowCode] = useState(false);
  const idRef = useRef<HTMLElement>(null);
  const invite = me ? formatInvite(me, myName) : "";

  const copy = async () => {
    if (!me) return;
    try {
      await navigator.clipboard.writeText(invite);
      setNote("Copied! Send it to whoever wants to write to you.");
    } catch {
      // No clipboard outside a secure context: reveal the invite for manual copying.
      if (!showCode) {
        setShowCode(true);
        setNote("Invite shown. Select it and copy it manually.");
      } else {
        const range = document.createRange();
        if (idRef.current) range.selectNodeContents(idRef.current);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        setNote("Selected: copy it with Ctrl+C.");
      }
    }
    window.setTimeout(() => setNote(""), 3500);
  };

  const startEditing = () => {
    setDraft(myName);
    setEditing(true);
  };
  const saveName = (event: FormEvent) => {
    event.preventDefault();
    setMyName(draft);
    setEditing(false);
  };

  return (
    <section className="profile" aria-labelledby="profile-title">
      <div className="profile-row">
        {me ? (
          <AvatarPicker
            userId={me}
            name={myName || "You"}
            photo={photo}
            self
            whose="your photo"
            onPhoto={(p) => onPhoto(me, p)}
          />
        ) : (
          <span className="avatar avatar-md avatar-loading" aria-hidden="true" />
        )}
        <div className="profile-text">
          <h2 id="profile-title">{myName || "You"}</h2>
          {!editing && (
            <button type="button" className="link-button" onClick={startEditing}>
              {myName ? "Change your name" : "Set your name"}
            </button>
          )}
        </div>
      </div>
      {editing && (
        <form className="name-form" onSubmit={saveName}>
          <label htmlFor={nameId}>Your name</label>
          <input
            id={nameId}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={40}
            autoComplete="nickname"
            autoFocus
          />
          <div className="name-actions">
            <button type="submit" className="primary">
              Save
            </button>
            <button type="button" onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      <p className="muted small">
        {myName
          ? "Your invite carries your name, so people know who it is from."
          : "Share your invite so people can start a chat with you."}
      </p>
      {showCode && (
        <code className="user-id" ref={idRef}>
          {invite || "…"}
        </code>
      )}
      <div className="invite-actions">
        <button type="button" className="primary" onClick={copy} disabled={!me}>
          Copy invite
        </button>
        <button
          type="button"
          className="link-button"
          aria-expanded={showCode}
          onClick={() => setShowCode((visible) => !visible)}
          disabled={!me}
        >
          {showCode ? "Hide invite" : "Show invite"}
        </button>
      </div>
      <p className="note" role="status">
        {note}
      </p>
    </section>
  );
}

function NewChat({
  me,
  startOpen,
  onAdded,
}: {
  me: string | null;
  startOpen: boolean;
  onAdded: Props["onAdded"];
}) {
  const id = useId();
  const details = useRef<HTMLDetailsElement>(null);
  const [invite, setInvite] = useState("");
  const [nickname, setNickname] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  // The name taken from the last invite pasted, until the user types their own.
  const suggested = useRef("");

  const onInvite = (text: string) => {
    setInvite(text);
    const { name } = parseInvite(text);
    // Fill the name from the invite, but never over one the user typed.
    if (nickname === "" || nickname === suggested.current) setNickname(name);
    suggested.current = name;
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const { code } = parseInvite(invite);
    if (!code) {
      setError("That does not contain an invite code: 64 characters, 0 to 9 and a to f.");
      return;
    }
    if (code === me) {
      setError("That is your own invite.");
      return;
    }
    setBusy(true);
    try {
      await api.addContact(code);
      onAdded(code, nickname);
      setInvite("");
      setNickname("");
      suggested.current = "";
      setError("");
      if (details.current) details.current.open = false;
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 422
          ? "That invite code is not valid."
          : "Could not add it: your client is not answering.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="new-chat" ref={details} open={startOpen || undefined}>
      <summary>
        <span aria-hidden="true">＋</span> New chat
      </summary>
      <form onSubmit={submit} noValidate>
        <label htmlFor={`${id}-uid`}>Their invite</label>
        <p className="hint" id={`${id}-hint`}>
          Paste the invite they sent you (in person, by email…). If it carries their name,
          it fills the name below.
        </p>
        <input
          id={`${id}-uid`}
          className="mono"
          value={invite}
          onChange={(e) => onInvite(e.target.value)}
          aria-describedby={`${id}-hint ${id}-error`}
          aria-invalid={error ? "true" : undefined}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          required
        />
        <label htmlFor={`${id}-nick`}>Name (only for you)</label>
        <input
          id={`${id}-nick`}
          value={nickname}
          onChange={(e) => setNickname(e.target.value)}
          autoComplete="off"
        />
        <p className="error" id={`${id}-error`} aria-live="polite">
          {error}
        </p>
        <button type="submit" className="primary" disabled={busy}>
          Start chat
        </button>
      </form>
    </details>
  );
}
