# Talk

Serve server.call:app with Uvicorn and websockets on a private Unix socket.
The authenticated app proxy routes /api/voice/*, /static/talk.js,
/static/talk.css, /static/capture.js and /talk-test/ to that socket.
Keep the original Host and forward the scheme. Use one worker to enforce
one live call per learner. Set SIP_STATE to a private writable directory,
SIP_ENVIRONMENT to the deployment name, and CODEX_HOME to an existing
ChatGPT subscription profile. The main app keeps its own database and
needs no Codex credentials.

The negotiated WebRTC connection carries live speech directly between
the browser and the voice service. Each completed turn sends at most
20 seconds of microphone PCM to the private worker for separate Astra
analysis. Pronunciation checks use ephemeral threads. The app persists
example words, a short phrase, a cue, count and focus in speech.db.
Disconnecting closes the media tracks and cancels pending checks.

The model for a voice session is requested at negotiation. The server
does not identify the model that ultimately speaks in its session event.
Slow down asks that voice to repeat slowly. It does not impose a fixed
playback ratio. Spanish R corrections are withheld because a synthesized
trill in connected speech was classified as a tap in two listening passes.
