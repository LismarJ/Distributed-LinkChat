<!-- Generated: 2026-12-30 (a1b1959) | Files scanned: 15 | Token estimate: ~500 -->

# Frontend

React 18 + TypeScript + Vite, one page, no router, no state library.
Build output is committed to `src/linkchat/client_app/static/` (ADR-0017).

## Tree (`frontend/src/`)

```
main.tsx -> App.tsx
  Header          link status, relay panel toggle
  Contacts        profile, contact list, new chat (invite)
    Avatar / AvatarPicker
  Conversation    message list, state icons, rename
    Composer      send
  Welcome         when no chat is open
  RelayPanel      polls /api/relays every 2 s (skips while tab hidden)
```

## State

```
App useState: me, contacts, selected, conversation, unread, relaysOpen
storage.ts localStorage: linkchat.{selected,relays,nicknames,photos,myname}
```

Nicknames and photos never leave the browser. Own name leaves only inside
the invite text the user copies.

## Data flow

```
useLiveEvents (WS /api/ws, backoff 0.5-10 s)
  event -> App.onEvent -> api.conversation(peer) | mark unread
  (re)open -> loadAll()   (events sent while down are lost)
```

The server is the source of truth and of the order: never reorder messages here.

## Modules

```
api.ts            typed fetch wrapper, ApiError, DTOs (mirror api.py)
invite.ts         "Name: <64 hex>" format/parse, short code
storage.ts        local conveniences, photo shrink (128 px JPEG)
useLiveEvents.ts  reconnecting WebSocket
styles.css        all styles
```

## Commands

```
cd frontend
npm run dev        :5173, proxies /api to :8000 (LINKCHAT_API_PORT)
npm run build      tsc + vite build -> static/  (commit the result)
npm run typecheck
# from the repo root
python scripts/dev_ui.py   clients on fake relays, no Docker
```

CI does not build or typecheck the frontend.
