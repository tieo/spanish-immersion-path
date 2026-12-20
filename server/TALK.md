# Talk

Serve server.call:app with Uvicorn and websockets on a private Unix socket.
The authenticated app proxy routes /api/voice/*, /static/talk.js,
/static/talk.css, /static/mouth.js, /static/capture.js and /talk-test/ to that socket.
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

For call review, the private transcript table holds both speakers in order.
The start time is UTC. A partial turn has complete = 0, including when
the connection ends before the final caption. The application stores text
only. Read the latest call on the worker with this query.

```sql
select started, language, speaker, text, complete from transcript
where call_id = (select call_id from transcript order by id desc limit 1)
order by id;
```

Use natural learner speech for pronunciation checks. The learner ruled
out eSpeak as a stand-in for their voice (“Obviously don't use one of those”).
Keep recordings out of the repository. The voice on the call comes from
the subscriber's voice setting.

The pronunciation_checks table records audio duration and outcome per turn.
A completed check records the model acknowledged by the analysis thread.
This identifies the separate listener. The live WebRTC session returns no
model identity. A practice suggestion is not evidence of a detected error.

For automatic diagrams, set SIP_IPA_EN and SIP_IPA_ES to local copies of
the en_US and es_ES tab-separated word lists from
[ipa-dict](https://github.com/open-dict-data/ipa-dict). The worker looks
up the word as it arrives in the transcript. The first dictionary reading
provides a reference pronunciation. An unsupported spelling or symbol
leaves the conversation running. The coach can request a chart or timed
demonstration by voice. The independent acoustic check updates history
without starting a second reply.

## Preview releases

Use one worker and set SIP_RELEASE_REV to the exact source commit. The deployer
reads GET /internal/talk/status directly through the service Unix socket. Keep
that path out of the public proxy. The uncached JSON response contains
source_sha (null when unset), asset_revision, active_websockets and draining.
The count covers every admitted WebSocket, including handshakes and cleanup.

Before replacement, atomically rename a root-owned regular file with mode
0644 onto SIP_STATE/drain.json. Its JSON object has one expires_at field in
Unix seconds. Keep the lease short and renew it with the same atomic operation
through start, readiness checks and any rollback. Every instance reads the
same lease. A live lease rejects new upgrades while admitted connections
finish. Wait for HTTP 200, draining true and active_websockets zero before
stopping the old worker. A malformed or unreadable lease blocks admission
and returns HTTP 503 with draining null. Verify both revisions on the new
worker, then unlink the lease. Expired leases reopen admission automatically.

The state directory is writable by the worker. The lease coordinates a
trusted worker and deployer. The deployer must use safe file creation and
replacement in that directory and avoid following worker-created links.

For a user namespace without a host root mapping, set SIP_ADMISSION_DIR to
a dedicated read-only bind mount of the root-managed lease directory.
The worker checks the open directory's mount flags before reading the lease.
With no override, the lease in SIP_STATE must belong to UID 0.
