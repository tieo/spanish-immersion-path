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
the browser and the voice service. Each turn sends at most
20 seconds of microphone PCM to the private worker for separate Astra
analysis. Subscription setup begins at speech onset. Both checks use the same
worker with separate ephemeral threads running concurrently. Each receives
only the current recording and practice language. Both must identify the
same word occurrence, syllable and pair of IPA sounds before a correction
can be spoken. Only one listener generates the coaching cue.
The comparison uses brackets for an estimated phonetic form and slashes for
the phonemic target. The highlighted change is the agreed contrast. Other
sounds provide context, not a detailed acoustic measurement. Historical
respellings stay in their original notation. The app persists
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
Keep recordings out of the repository. The voice on the call is selected
per practice language at negotiation (`VOICES` in coach.py, the first voice
listed for that accent in the account voice settings), not from the
subscriber's own voice setting.

The pronunciation_checks table records audio duration and outcome per turn.
A completed check records the model acknowledged by the analysis thread.
The primary_outcome and verifier_outcome fields record each listener's
decision. The reason field records why the pair passed or stopped, including
the first disagreement or an IPA validation failure. Older checks without
these fields have an unknown cause. On disagreement, candidates stores the proposed word, location and sound
pair for each listener who reported a supported contrast. These tentative
observations explain the result to the voice and its follow-ups. They never
supply practice entries, advice or a displayed comparison. A missing candidate
cannot be reconstructed from a transcript or another recording.
For a confirmed contrast, finding holds the original IPA, changed range and
cue. It commits with the practice count, once per call and turn. The rendered
timestamp records the browser's acknowledgment of a laid out comparison.
A missing timestamp means display is unverified, including on older tabs.
This identifies the separate listener. The live WebRTC session returns no
model identity. A practice suggestion is not evidence of a detected error.

## Spoken feedback

The voice delegates new pronunciation attempts. Questions about the previous
result or how the check works use the conversation instead. If a delegated
recording is classified as discussion, the coach receives the previous feedback
from this call and the selected pronunciation reference. A recording without
a detected contrast supplies no individual word rating.

The browser
matches the delegation to the active WebRTC turn ID and submits one sample
at the delegation offset. Waiting for turn.done can deadlock because the
voice may keep the user turn open until it starts speaking. For older tabs
that submit only at turn completion, a spoken acknowledgment releases
the recording. The server matches the delegation to the completed user
transcript and turn number instead of waiting for a browser request. Other turns
submit on completion. Overlapping recordings without a known boundary,
truncated samples and checks still pending after 15 seconds cannot support
a spoken verdict. A new onset, mute or retry cancels the pending reply.
The active turn joins the request and finding in either order. The first
outcome closes the spoken decision. A late check still enters history.
A completed check without a confirmed difference leaves correctness unknown.
The coach explains the reason briefly and leaves the next attempt to the learner.
Direct speech still depends on the voice following the delegation instruction.

## Live illustrations

Speech travels directly over WebRTC. A second ephemeral Astra thread prepares during
speech and gets the completed question, recent dialogue and current scene.
Its output is a stream of data commands. The server validates each complete
object before sending it. The browser builds SVG nodes and animates each
object on its own clock. Editing one object preserves the other timelines.
The illustration and voice can overlap. They have no shared word timestamps.

Each onset invalidates pending drawing work. The ordered browser socket
carries transcript fragments with their turn number so delayed server
transcripts cannot start a picture for the next turn. The current drawing
stays until replaced or cleared. Mute, retry and hangup cancel pending work.
The session can draw, edit, point, zoom, pause, seek, resume, replay or
clear a scene. Slow down replays the motion at reduced speed and requests
slower speech. Reduced motion uses the final pose.

The SDP offer advertises canvas support. Tabs that only send onset and
audio can still render dictionary diagrams. Match server transcript turns
to those onsets by ordinal. The first ordered text message switches an
unversioned canvas client to the browser stream for the rest of the call.
Spoken captions stay under Transcript even while a drawing is pending.

For automatic speech references set SIP_IPA_EN and SIP_IPA_ES to local
copies of the en_US and es_ES tab-separated word lists from
[ipa-dict](https://github.com/open-dict-data/ipa-dict). A named word can
appear before the learner finishes speaking. Its first dictionary reading
is a reference. A requested comparison uses the confirmed IPA range for
speech, highlighting and the target pose. A bare repeat needs no drawing
request. Without a delegation, only an explicitly selected exercise or a
matching subject introduced this turn can show a comparison. Retaining
a drawing across turns never carries that permission forward. A quick
retry leaves the active check running and replaces any queued sample.
Late results go to history only.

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
