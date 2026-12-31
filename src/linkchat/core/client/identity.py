"""The identity of this client, kept in its history.

It is created once, on first start, and never rotated in phase 1.
"""

from __future__ import annotations

from linkchat.core.client.history import History, IdentityConflict
from linkchat.core.crypto.identity import user_id_of
from linkchat.core.crypto.suite import LinkChatX3DH, new_x3dh_state, restore_x3dh_state


def load_or_create_identity(history: History) -> LinkChatX3DH:
    """The client's X3DH state: created and saved on first start, reloaded after.

    Called once when the client starts, before any conversation is opened.
    """
    loaded = history.load_identity()
    if loaded is None:
        state = new_x3dh_state()
        history.save_identity(user_id_of(state.bundle.identity_key), dict(state.json))
        return state

    stored_id, serialized = loaded
    state, _needs_publish = restore_x3dh_state(serialized)
    # The client republishes its bundle on every start anyway, so the
    # pre-stable "needs publishing" flag adds nothing here.
    if user_id_of(state.bundle.identity_key) != stored_id:
        raise IdentityConflict("the stored UserId does not match the stored key")
    return state
